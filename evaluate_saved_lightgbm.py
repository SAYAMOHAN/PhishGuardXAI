
import importlib.util
import pickle
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.model_selection import train_test_split
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report,
)

ROOT = Path(__file__).resolve().parent
DATA_PATH = ROOT / "dataset" / "phishing_site_urls.csv"
MODEL_PATH = (
    ROOT / "models" / "lightgbm" / "lightgbm_model_26_parity_candidate.pkl"
)
TRAINER_PATH = ROOT / "dataset" / "train_model.py"

# Load the feature extractor without starting model training.
spec = importlib.util.spec_from_file_location(
    "train_model_26", TRAINER_PATH
)
trainer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trainer)

print("Loading original dataset...")
df = pd.read_csv(DATA_PATH, encoding="latin-1")

df = df.dropna(subset=["URL", "Label"]).copy()
df["URL"] = df["URL"].astype(str).str.strip()
df["Label"] = df["Label"].astype(str).str.strip().str.lower()
df = df[(df["URL"] != "") & (df["Label"] != "")].copy()

df["Label"] = df["Label"].map({"good": 0, "bad": 1})
df = df.dropna(subset=["Label"]).copy()
df["Label"] = df["Label"].astype(int)

# Match the training script's duplicate/conflict handling.
df = df.drop_duplicates(subset=["URL", "Label"])
conflicts = df.groupby("URL")["Label"].nunique()
conflicting_urls = conflicts[conflicts > 1].index
df = df[~df["URL"].isin(conflicting_urls)].copy()
df = df.drop_duplicates(subset=["URL"]).reset_index(drop=True)

print("Cleaned rows:", len(df))
print("Extracting 26 features...")
X = trainer.extract_improved_features_dataframe(df)
y = df["Label"].to_numpy()

if X.shape[1] != 26 or len(trainer.FEATURE_NAMES) != 26:
    raise ValueError(
        f"Expected 26 features, got matrix={X.shape}, "
        f"names={len(trainer.FEATURE_NAMES)}"
    )

X_train, X_test, y_train, y_test = train_test_split(
    X,
    y,
    test_size=0.20,
    random_state=42,
    stratify=y,
)

print("Test rows:", len(y_test))
print("Loading saved 26-feature candidate...")
with open(MODEL_PATH, "rb") as f:
    model = pickle.load(f)

if getattr(model, "n_features_in_", None) != 26:
    raise ValueError("Saved candidate does not have 26 input features.")

probabilities = model.predict_proba(X_test)[:, 1]

for threshold in [0.30, 0.40, 0.50, 0.60]:
    predictions = (probabilities >= threshold).astype(int)

    tn, fp, fn, tp = confusion_matrix(
        y_test, predictions, labels=[0, 1]
    ).ravel()

    accuracy = accuracy_score(y_test, predictions)
    precision = precision_score(y_test, predictions, zero_division=0)
    recall = recall_score(y_test, predictions, zero_division=0)
    f1 = f1_score(y_test, predictions, zero_division=0)

    fpr = fp / (fp + tn) if (fp + tn) else 0
    specificity = tn / (tn + fp) if (tn + fp) else 0

    print(f"\nThreshold: {threshold:.2f}")
    print(f"Accuracy: {accuracy:.4f}")
    print(f"Precision: {precision:.4f}")
    print(f"Recall: {recall:.4f}")
    print(f"F1-score: {f1:.4f}")
    print(f"False Positive Rate: {fpr:.4%}")
    print(f"Specificity: {specificity:.4%}")
    print(f"TN={tn}, FP={fp}, FN={fn}, TP={tp}")

print("\nClassification report at threshold 0.30:")
print(
    classification_report(
        y_test,
        predictions,
        labels=[0, 1],
        target_names=["Legitimate", "Phishing"],
        zero_division=0,
    )
)

from sklearn.metrics import confusion_matrix

# Evaluate false positives at threshold 0.50
threshold = 0.40

predictions = (probabilities >= threshold).astype(int)

cm = confusion_matrix(y_test, predictions)

tn, fp, fn, tp = cm.ravel()

fpr = fp / (fp + tn)
specificity = tn / (tn + fp)

print("\n===== FALSE POSITIVE ANALYSIS =====")
print(f"True Negatives: {tn}")
print(f"False Positives: {fp}")
print(f"False Negatives: {fn}")
print(f"True Positives: {tp}")
print(f"False Positive Rate: {fpr:.4%}")
print(f"Specificity: {specificity:.4%}")