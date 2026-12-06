"""
PhishGuard AI: Domain-grouped LightGBM evaluation experiment.
Place this file beside train_model.py and phishing_site_urls.csv in the dataset/ folder.
This script retrains an experimental model in memory only; it DOES NOT overwrite the saved production model.
"""
import importlib.util
from pathlib import Path
from urllib.parse import urlsplit
import json
import time

import numpy as np
import pandas as pd
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import (
    accuracy_score, precision_score, recall_score, f1_score,
    roc_auc_score, confusion_matrix,
)

HERE = Path(__file__).resolve().parent
DATA_PATH = HERE / "phishing_site_urls.csv"
TRAINER_PATH = HERE / "train_model.py"
RESULT_PATH = HERE / "domain_grouped_evaluation_results.json"

def get_hostname(url):
    try:
        value = str(url).strip()
        if "://" not in value:
            value = "//" + value
        return (urlsplit(value).hostname or "").lower().rstrip(".")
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

    # Match the trainer's cleanup.
    df = df.drop_duplicates(subset=["URL", "Label"])
    conflicts = df.groupby("URL")["Label"].nunique()
    conflicting_urls = conflicts[conflicts > 1].index
    df = df[~df["URL"].isin(conflicting_urls)].copy()
    df = df.drop_duplicates(subset=["URL"]).reset_index(drop=True)

    df["Label"] = (
        df["Label"].astype(str).str.strip().str.lower().map({"good": 0, "bad": 1})
    )
    df = df.dropna(subset=["Label"]).copy()
    df["Label"] = df["Label"].astype(int)

    df["hostname"] = df["URL"].apply(get_hostname)
    df = df[df["hostname"] != ""].reset_index(drop=True)

    splitter = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
    train_idx, test_idx = next(
        splitter.split(df, df["Label"], groups=df["hostname"])
    )
    train_df, test_df = df.iloc[train_idx].copy(), df.iloc[test_idx].copy()

    overlap = set(train_df["hostname"]) & set(test_df["hostname"])
    if overlap:
        raise RuntimeError(f"Hostname overlap detected: {len(overlap)}")

    print(f"Cleaned rows: {len(df):,}")
    print(f"Unique hostnames: {df['hostname'].nunique():,}")
    print(f"Train rows: {len(train_df):,}; test rows: {len(test_df):,}")
    print(f"Train label counts: {train_df['Label'].value_counts().to_dict()}")
    print(f"Test label counts: {test_df['Label'].value_counts().to_dict()}")
    print(f"Hostname overlap: {len(overlap)}")

    print("Extracting the same 26 features used by train_model.py...")
    X_train = trainer.extract_improved_features_dataframe(train_df)
    X_test = trainer.extract_improved_features_dataframe(test_df)
    y_train = train_df["Label"].to_numpy()
    y_test = test_df["Label"].to_numpy()

    from lightgbm import LGBMClassifier
    model = LGBMClassifier(
        random_state=42,
        n_estimators=200,
        learning_rate=0.05,
        num_leaves=31,
        verbose=-1,
        min_child_samples=2,
    )
    start = time.time()
    model.fit(X_train, y_train)
    print(f"Experimental training time: {time.time() - start:.2f}s")

    probabilities = model.predict_proba(X_test)[:, 1]
    predictions = (probabilities >= 0.50).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_test, predictions, labels=[0, 1]).ravel()

    results = {
        "split": "GroupShuffleSplit by normalized hostname; test_size=0.20; random_state=42",
        "threshold": 0.50,
        "cleaned_rows": int(len(df)),
        "unique_hostnames": int(df["hostname"].nunique()),
        "train_rows": int(len(train_df)),
        "test_rows": int(len(test_df)),
        "train_label_counts": {str(k): int(v) for k, v in train_df["Label"].value_counts().to_dict().items()},
        "test_label_counts": {str(k): int(v) for k, v in test_df["Label"].value_counts().to_dict().items()},
        "hostname_overlap": int(len(overlap)),
        "accuracy": float(accuracy_score(y_test, predictions)),
        "precision": float(precision_score(y_test, predictions, zero_division=0)),
        "recall": float(recall_score(y_test, predictions, zero_division=0)),
        "f1": float(f1_score(y_test, predictions, zero_division=0)),
        "roc_auc": float(roc_auc_score(y_test, probabilities)),
        "confusion_matrix_tn_fp_fn_tp": [int(tn), int(fp), int(fn), int(tp)],
    }
    RESULT_PATH.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print("\nDOMAIN-GROUPED HOLDOUT RESULTS (threshold 0.50)")
    for key in ["accuracy", "precision", "recall", "f1", "roc_auc"]:
        print(f"{key}: {results[key]:.4f}")
    print(f"Confusion matrix [TN, FP, FN, TP]: {[tn, fp, fn, tp]}")
    print(f"Saved metrics to: {RESULT_PATH}")
    print("No active/saved model was overwritten.")

if __name__ == "__main__":
    main()
