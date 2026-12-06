
from pathlib import Path
import json
import os
import random

import numpy as np
import pandas as pd
import torch
from sklearn.model_selection import train_test_split, GroupShuffleSplit
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    roc_auc_score,
    confusion_matrix,
)
from transformers import (
    AutoTokenizer,
    AutoModelForSequenceClassification,
    set_seed,
)

SEED = 42
MODEL_NAME = "google-bert/bert-base-uncased"
ROOT = Path(__file__).resolve().parents[2]
DATA_PATH = ROOT / "dataset" / "phishing_site_urls.csv"
ACTIVE_MODEL_DIR = Path(__file__).resolve().parent / "saved_model"
OUTPUT_DIR = Path(__file__).resolve().parent / "candidate_model"
METRICS_PATH = Path(__file__).resolve().parent / "candidate_evaluation_metrics.json"
MANIFEST_PATH = Path(__file__).resolve().parent / "training_manifest.json"
HARD_NEGATIVE_PATH = ROOT / "dataset" / "bert_safe_hard_negative_seed_2026-11-11.csv"

# Runtime overrides allow smaller candidate-only experiments without touching the active model.
MAX_ROWS = int(os.environ.get("PHISHGUARD_BERT_MAX_ROWS", "8000"))
MAX_LENGTH = int(os.environ.get("PHISHGUARD_BERT_MAX_LENGTH", "96"))
EPOCHS = int(os.environ.get("PHISHGUARD_BERT_EPOCHS", "2"))
HARD_NEGATIVE_WEIGHT = float(os.environ.get("PHISHGUARD_BERT_HARD_NEGATIVE_WEIGHT", "20"))
OUTPUT_DIR = Path(os.environ.get("PHISHGUARD_BERT_OUTPUT_DIR", str(OUTPUT_DIR)))
METRICS_PATH = Path(os.environ.get("PHISHGUARD_BERT_METRICS_PATH", str(METRICS_PATH)))

set_seed(SEED)
random.seed(SEED)
np.random.seed(SEED)
torch.manual_seed(SEED)

if not DATA_PATH.exists():
    raise FileNotFoundError(f"Dataset not found: {DATA_PATH.resolve()}")

# Load and clean without modifying the original CSV.
df = pd.read_csv(DATA_PATH, encoding="latin-1")
df = df.dropna(subset=["URL", "Label"]).copy()
df["URL"] = df["URL"].astype(str).str.strip()
df["Label"] = df["Label"].astype(str).str.strip().str.lower()
df = df[df["Label"].isin(["good", "bad"])].copy()
df = df[df["URL"] != ""]

# Remove URLs whose labels conflict.
label_counts = df.groupby("URL")["Label"].nunique()
conflicting_urls = label_counts[label_counts > 1].index
df = df[~df["URL"].isin(conflicting_urls)].copy()

# Deduplicate URLs before splitting to prevent URL leakage.
df = df.drop_duplicates(subset=["URL"], keep="first")
df["target"] = df["Label"].map({"good": 0, "bad": 1}).astype(int)

if df["target"].nunique() != 2:
    raise ValueError("Expected both legitimate and phishing labels.")

# Exclude domains used to train or select the active checkpoint. For the
# original checkpoint, reconstruct its known training hosts from the original
# deterministic 4,000-row sampling and 70/15/15 split.
from urllib.parse import urlparse

def hostname(value):
    candidate = value if "://" in value else "http://" + value
    try:
        return (urlparse(candidate).hostname or "").lower().rstrip(".")
    except ValueError:
        return ""

def registrable_domain(host):
    parts = (host or "").lower().split(".")
    if len(parts) < 2:
        return host or ""
    multi_label_suffixes = {"ac.in", "co.in", "gov.in", "org.in", "net.in",
                            "com.au", "co.uk", "org.uk", "com.br", "co.jp"}
    suffix2 = ".".join(parts[-2:])
    return ".".join(parts[-3:]) if suffix2 in multi_label_suffixes and len(parts) >= 3 else suffix2

if MANIFEST_PATH.exists():
    previously_seen_hosts = set(
        json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))["known_hosts"]
    )
else:
    old_subset, _ = train_test_split(
        df, train_size=4000, random_state=SEED, stratify=df["target"]
    )
    old_train, _ = train_test_split(
        old_subset, test_size=0.30, random_state=SEED,
        stratify=old_subset["target"],
    )
    previously_seen_hosts = set(old_train["URL"].map(hostname))
df["hostname"] = df["URL"].map(hostname)
df["registrable_domain"] = df["hostname"].map(registrable_domain)
if not HARD_NEGATIVE_PATH.exists():
    raise FileNotFoundError(f"Safe hard-negative seed not found: {HARD_NEGATIVE_PATH.resolve()}")
hard_df = pd.read_csv(HARD_NEGATIVE_PATH).dropna(subset=["URL", "Label"]).copy()
hard_df["URL"] = hard_df["URL"].astype(str).str.strip()
hard_df["Label"] = hard_df["Label"].astype(str).str.strip().str.lower()
hard_df = hard_df[hard_df["Label"].isin(["good", "bad"])].copy()
hard_df["target"] = hard_df["Label"].map({"good": 0, "bad": 1}).astype(int)
hard_df["hostname"] = hard_df["URL"].map(hostname)
hard_df["registrable_domain"] = hard_df["hostname"].map(registrable_domain)
if hard_df.empty or (hard_df["target"] != 0).any():
    raise ValueError("Hard-negative seed must contain only valid good=0 URL examples.")
source_labels = df.set_index("URL")["target"].to_dict()
conflicts = [url for url, label in zip(hard_df["URL"], hard_df["target"])
             if url in source_labels and source_labels[url] != label]
if conflicts:
    raise ValueError(f"Safe seed conflicts with source labels: {conflicts[:3]}")
hard_df = hard_df.drop_duplicates(subset=["URL"]).copy()
hard_roots = set(hard_df["registrable_domain"])
hard_holdout_roots = {"github.com", "paypal.com"}
hard_train_df = hard_df[~hard_df["registrable_domain"].isin(hard_holdout_roots)].copy()
hard_holdout_df = hard_df[hard_df["registrable_domain"].isin(hard_holdout_roots)].copy()
if hard_train_df.empty or hard_holdout_df.empty:
    raise ValueError("Expected safe seed rows for training and separate GitHub/PayPal holdout.")
# Keep all seed organizations out of the general benchmark split to prevent domain leakage.
df = df[~df["registrable_domain"].isin(hard_roots)].copy()
df = df[~df["hostname"].isin(previously_seen_hosts)].copy()

# A stratified CPU-sized subset from domains not seen by the active model.
if len(df) > MAX_ROWS:
    df, _ = train_test_split(
        df,
        train_size=MAX_ROWS,
        random_state=SEED,
        stratify=df["target"],
    )

df = df[df["hostname"] != ""].copy()
outer = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=SEED)
trainval_idx, test_idx = next(outer.split(df, df["target"], groups=df["hostname"]))
inner = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=SEED + 1)
train_rel, val_rel = next(inner.split(
    df.iloc[trainval_idx], df.iloc[trainval_idx]["target"],
    groups=df.iloc[trainval_idx]["hostname"],
))
train_df = df.iloc[trainval_idx[train_rel]].copy()
val_df = df.iloc[trainval_idx[val_rel]].copy()
test_df = df.iloc[test_idx].copy()

print("Dataset rows:", len(df))
print("Train/validation/test:", len(train_df), len(val_df), len(test_df))
print("Train/test hostname overlap:", len(set(train_df.hostname) & set(test_df.hostname)))
print("Label convention: good=0, bad=1")
print(f"Hard-negative safe rows used for training: {len(hard_train_df)};")
print(f"held out by registrable domain: {len(hard_holdout_df)}")
print(f"Hard-negative loss weight: {HARD_NEGATIVE_WEIGHT:g}")
print(f"Training epochs: {EPOCHS}; row cap: {MAX_ROWS}")
print("Device: CPU")

train_df["sample_weight"] = 1.0
hard_train_rows = hard_train_df[["URL", "target", "hostname", "registrable_domain"]].copy()
hard_train_rows["sample_weight"] = HARD_NEGATIVE_WEIGHT
train_df = pd.concat([train_df, hard_train_rows], ignore_index=True)

tokenizer = AutoTokenizer.from_pretrained(str(ACTIVE_MODEL_DIR))

class URLDataset(torch.utils.data.Dataset):
    def __init__(self, frame):
        self.urls = frame["URL"].tolist()
        self.labels = frame["target"].tolist()
        self.weights = frame.get("sample_weight", pd.Series(1.0, index=frame.index)).tolist()

    def __len__(self):
        return len(self.urls)

    def __getitem__(self, index):
        encoded = tokenizer(
            self.urls[index],
            truncation=True,
            padding="max_length",
            max_length=MAX_LENGTH,
            return_tensors="pt",
        )
        item = {key: value.squeeze(0) for key, value in encoded.items()}
        item["labels"] = torch.tensor(self.labels[index], dtype=torch.long)
        item["sample_weight"] = torch.tensor(self.weights[index], dtype=torch.float32)
        return item

train_dataset = URLDataset(train_df)
val_dataset = URLDataset(val_df)
test_dataset = URLDataset(test_df)

model = AutoModelForSequenceClassification.from_pretrained(
    str(ACTIVE_MODEL_DIR),
)

def compute_metrics(eval_pred):
    logits, labels = eval_pred
    probabilities = torch.softmax(torch.tensor(logits), dim=1).numpy()[:, 1]
    predictions = (probabilities >= 0.5).astype(int)

    return {
        "accuracy": accuracy_score(labels, predictions),
        "precision": precision_score(labels, predictions, zero_division=0),
        "recall": recall_score(labels, predictions, zero_division=0),
        "f1": f1_score(labels, predictions, zero_division=0),
        "roc_auc": roc_auc_score(labels, probabilities),
    }

def evaluate_logits(eval_model, loader):
    logits_all, labels_all = [], []
    with torch.inference_mode():
        for batch in loader:
            labels_all.extend(batch.pop("labels").numpy().tolist())
            batch.pop("sample_weight", None)
            logits_all.append(eval_model(**batch).logits.cpu().numpy())
    return np.concatenate(logits_all), np.asarray(labels_all)

def evaluate_existing_checkpoint(checkpoint_dir, frame):
    """Score the current BERT on exactly the candidate's held-out domains."""
    eval_model = AutoModelForSequenceClassification.from_pretrained(
        str(checkpoint_dir)
    ).to("cpu")
    eval_model.eval()
    loader = torch.utils.data.DataLoader(
        URLDataset(frame), batch_size=16, shuffle=False, num_workers=0
    )
    logits, labels = evaluate_logits(eval_model, loader)
    del eval_model
    return compute_metrics((logits, labels))

def evaluate_safe_seed(checkpoint_dir, frame):
    eval_model = AutoModelForSequenceClassification.from_pretrained(
        str(checkpoint_dir)
    ).to("cpu")
    eval_model.eval()
    loader = torch.utils.data.DataLoader(
        URLDataset(frame), batch_size=16, shuffle=False, num_workers=0
    )
    logits, _ = evaluate_logits(eval_model, loader)
    probs = torch.softmax(torch.tensor(logits), dim=1).numpy()[:, 1]
    result = {
        "rows": int(len(frame)),
        "mean_phishing_probability": float(np.mean(probs)),
        "false_positive_rate_at_0_5": float(np.mean(probs >= 0.5)),
        "predictions": [
            {"url": url, "phishing_probability": float(prob),
             "predicted_label": "bad" if prob >= 0.5 else "good"}
            for url, prob in zip(frame["URL"].tolist(), probs)
        ],
    }
    del eval_model
    return result

ACTIVE_CHECKPOINT = Path(__file__).resolve().parent / "saved_model"
BASELINE_METRICS = evaluate_existing_checkpoint(ACTIVE_CHECKPOINT, test_df)
BASELINE_HARD_HOLDOUT = evaluate_safe_seed(ACTIVE_CHECKPOINT, hard_holdout_df)
BASELINE_HARD_TRAIN = evaluate_safe_seed(ACTIVE_CHECKPOINT, hard_train_df)
print("Current-model metrics on candidate's domain-heldout test:")
print(json.dumps(BASELINE_METRICS, indent=2))

OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
train_loader = torch.utils.data.DataLoader(
    train_dataset, batch_size=8, shuffle=True, num_workers=0
)
val_loader = torch.utils.data.DataLoader(
    val_dataset, batch_size=16, shuffle=False, num_workers=0
)
test_loader = torch.utils.data.DataLoader(
    test_dataset, batch_size=16, shuffle=False, num_workers=0
)
optimizer = torch.optim.AdamW(model.parameters(), lr=2e-5, weight_decay=0.01)
criterion = torch.nn.CrossEntropyLoss(reduction="none")
best_val_f1 = -1.0
best_state = None

for epoch in range(1, EPOCHS + 1):
    model.train()
    total_loss = 0.0
    for step, batch in enumerate(train_loader, start=1):
        labels = batch.pop("labels")
        sample_weights = batch.pop("sample_weight")
        optimizer.zero_grad(set_to_none=True)
        logits = model(**batch).logits
        loss = (criterion(logits, labels) * sample_weights).mean()
        loss.backward()
        torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
        optimizer.step()
        total_loss += float(loss.item())
        if step % 100 == 0:
            print(f"Epoch {epoch}/{EPOCHS} step {step}/{len(train_loader)} loss={loss.item():.4f}", flush=True)

    model.eval()
    val_logits, val_labels = evaluate_logits(model, val_loader)
    val_metrics = compute_metrics((val_logits, val_labels))
    print(
        f"Epoch {epoch}/{EPOCHS} mean_loss={total_loss / max(1, len(train_loader)):.4f} "
        f"val_f1={val_metrics['f1']:.4f}", flush=True
    )
    if val_metrics["f1"] > best_val_f1:
        best_val_f1 = val_metrics["f1"]
        best_state = {
            name: value.detach().cpu().clone()
            for name, value in model.state_dict().items()
        }

if best_state is None:
    raise RuntimeError("BERT candidate training did not produce a checkpoint.")
model.load_state_dict(best_state)
model.eval()
test_logits, test_labels = evaluate_logits(model, test_loader)
test_metrics = compute_metrics((test_logits, test_labels))
test_predictions = (
    torch.softmax(torch.tensor(test_logits), dim=1).numpy()[:, 1] >= 0.5
).astype(int)
test_metrics["confusion_matrix"] = confusion_matrix(
    test_labels, test_predictions
).tolist()
test_metrics["best_validation_f1"] = float(best_val_f1)

# Save the isolated candidate before scoring seed examples with it.
model.save_pretrained(str(OUTPUT_DIR), safe_serialization=True)
tokenizer.save_pretrained(str(OUTPUT_DIR))

test_metrics["test_rows"] = len(test_df)
test_metrics["training_rows"] = len(train_df)
test_metrics["validation_rows"] = len(val_df)
test_metrics["seed"] = SEED
test_metrics["max_length"] = MAX_LENGTH
test_metrics["epochs"] = EPOCHS
test_metrics["hard_negative_training_rows"] = int(len(hard_train_df))
test_metrics["hard_negative_loss_weight"] = HARD_NEGATIVE_WEIGHT
test_metrics["hard_negative_holdout_domains"] = sorted(hard_holdout_roots)
test_metrics["safe_seed_holdout_baseline"] = BASELINE_HARD_HOLDOUT
test_metrics["safe_seed_holdout_candidate"] = evaluate_safe_seed(OUTPUT_DIR, hard_holdout_df)
test_metrics["safe_seed_training_examples_before"] = BASELINE_HARD_TRAIN
test_metrics["safe_seed_training_examples_after"] = evaluate_safe_seed(OUTPUT_DIR, hard_train_df)
test_metrics["note"] = (
    "CPU-sized candidate; hostname-grouped general holdout plus separate GitHub/PayPal safe-URL holdout. Not full-dataset results."
)
test_metrics["baseline_same_test_split"] = BASELINE_METRICS

METRICS_PATH.write_text(
    json.dumps(test_metrics, indent=2),
    encoding="utf-8",
)
candidate_manifest = {
    "known_hosts": sorted(
        previously_seen_hosts
        | set(train_df["hostname"])
        | set(val_df["hostname"])
        | set(hard_train_df["hostname"])
    ),
    "note": "Domains used for model training or validation-based checkpoint selection.",
}
(OUTPUT_DIR / "training_manifest.json").write_text(
    json.dumps(candidate_manifest, indent=2), encoding="utf-8"
)

print("\nHeld-out test metrics:")
print(json.dumps(test_metrics, indent=2))
print(f"\nCandidate model saved to: {OUTPUT_DIR.resolve()}")
print(f"Metrics saved to: {METRICS_PATH.resolve()}")
