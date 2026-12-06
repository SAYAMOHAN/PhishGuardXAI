"""
PhishGuard AI: registrable-domain grouped LightGBM evaluation.
Put this script in dataset/ beside train_model.py and phishing_site_urls.csv.
This is an experimental in-memory model; it never overwrites your active model.
"""
import importlib.util, json, time
from pathlib import Path
from urllib.parse import urlsplit
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import accuracy_score, precision_score, recall_score, f1_score, roc_auc_score, confusion_matrix

HERE = Path(__file__).resolve().parent
DATA_PATH = HERE / "phishing_site_urls.csv"
TRAINER_PATH = HERE / "train_model.py"
RESULT_PATH = HERE / "registrable_domain_grouped_results.json"

try:
    import tldextract
except ImportError:
    raise SystemExit("Install tldextract in your venv: pip install tldextract")

extractor = tldextract.TLDExtract(suffix_list_urls=())  # bundled PSL; no network fetch

def registrable_domain(url):
    try:
        s = str(url).strip()
        if "://" not in s: s = "//" + s
        host = (urlsplit(s).hostname or "").lower().rstrip(".")
        if not host: return ""
        ext = extractor(host)
        return ext.top_domain_under_public_suffix or host
    except (ValueError, TypeError):
        return ""

def main():
    spec = importlib.util.spec_from_file_location("train_model_experiment", TRAINER_PATH)
    trainer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(trainer)

    print(f"Loading: {DATA_PATH}")
    df = pd.read_csv(DATA_PATH, encoding="latin-1")
    df.columns = ["URL", "Label"]
    df = df.dropna(subset=["URL", "Label"]).copy()
    df["URL"] = df["URL"].astype(str).str.strip()
    df = df[df["URL"] != ""].copy()
    df = df.drop_duplicates(subset=["URL", "Label"])
    conflicts = df.groupby("URL")["Label"].nunique()
    df = df[~df["URL"].isin(conflicts[conflicts > 1].index)].copy()
    df = df.drop_duplicates(subset=["URL"]).reset_index(drop=True)
    df["Label"] = df["Label"].astype(str).str.strip().str.lower().map({"good": 0, "bad": 1})
    df = df.dropna(subset=["Label"]).copy()
    df["Label"] = df["Label"].astype(int)
    df["domain_group"] = df["URL"].apply(registrable_domain)
    df = df[df["domain_group"] != ""].reset_index(drop=True)

    splitter = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
    train_i, test_i = next(splitter.split(df, df["Label"], groups=df["domain_group"]))
    train_df, test_df = df.iloc[train_i].copy(), df.iloc[test_i].copy()
    overlap = set(train_df["domain_group"]) & set(test_df["domain_group"])
    if overlap: raise RuntimeError(f"Domain overlap detected: {len(overlap)}")

    print(f"Cleaned rows: {len(df):,}")
    print(f"Unique registrable domains: {df['domain_group'].nunique():,}")
    print(f"Train/test rows: {len(train_df):,}/{len(test_df):,}")
    print(f"Train label counts: {train_df['Label'].value_counts().to_dict()}")
    print(f"Test label counts: {test_df['Label'].value_counts().to_dict()}")
    print(f"Registrable-domain overlap: {len(overlap)}")

    print("Extracting the same features as train_model.py...")
    X_train = trainer.extract_improved_features_dataframe(train_df)
    X_test = trainer.extract_improved_features_dataframe(test_df)
    y_train, y_test = train_df["Label"].to_numpy(), test_df["Label"].to_numpy()

    from lightgbm import LGBMClassifier
    model = LGBMClassifier(random_state=42, n_estimators=200, learning_rate=0.05,
                           num_leaves=31, verbose=-1, min_child_samples=2)
    start = time.time()
    model.fit(X_train, y_train)
    print(f"Experimental training time: {time.time()-start:.2f}s")

    probs = model.predict_proba(X_test)[:, 1]
    pred = (probs >= 0.50).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_test, pred, labels=[0, 1]).ravel()
    metrics = {
        "split": "GroupShuffleSplit by registrable domain, test_size=0.20, random_state=42",
        "threshold": 0.50,
        "cleaned_rows": int(len(df)),
        "unique_registrable_domains": int(df["domain_group"].nunique()),
        "train_rows": int(len(train_df)), "test_rows": int(len(test_df)),
        "train_label_counts": {str(k): int(v) for k,v in train_df["Label"].value_counts().to_dict().items()},
        "test_label_counts": {str(k): int(v) for k,v in test_df["Label"].value_counts().to_dict().items()},
        "domain_overlap": int(len(overlap)),
        "accuracy": float(accuracy_score(y_test, pred)),
        "precision": float(precision_score(y_test, pred, zero_division=0)),
        "recall": float(recall_score(y_test, pred, zero_division=0)),
        "f1": float(f1_score(y_test, pred, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_test, probs)),
        "confusion_matrix_tn_fp_fn_tp": [int(tn), int(fp), int(fn), int(tp)]
    }
    RESULT_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    print("\nREGISTRABLE-DOMAIN GROUPED RESULTS (threshold 0.50)")
    for k in ["accuracy", "precision", "recall", "f1", "roc_auc"]: print(f"{k}: {metrics[k]:.4f}")
    print(f"Confusion matrix [TN, FP, FN, TP]: {[int(tn), int(fp), int(fn), int(tp)]}")
    print(f"Saved metrics: {RESULT_PATH}")
    print("Active model was not overwritten.")

if __name__ == "__main__":
    main()
