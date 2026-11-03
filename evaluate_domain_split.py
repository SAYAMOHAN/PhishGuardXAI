
import importlib.util
import pickle
import joblib
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
from sklearn.model_selection import GroupShuffleSplit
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


def get_hostname(url):
    """Return a normalized hostname, or an empty string if invalid."""
    try:
        value = str(url).strip()
        if "://" not in value:
            value = "//" + value
        return (urlsplit(value).hostname or "").lower().rstrip(".")
    except (ValueError, TypeError):
        return ""


print("Loading feature extractor...")
spec = importlib.util.spec_from_file_location("train_model_26", TRAINER_PATH)
trainer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trainer)

print("Loading dataset...")
df = pd.read_csv(DATA_PATH, encoding="latin-1")
df = df.dropna(subset=["URL", "Label"]).copy()
df["URL"] = df["URL"].astype(str).str.strip()
df["Label"] = df["Label"].astype(str).str.strip().str.lower()
df = df[(df["URL"] != "") & (df["Label"] != "")].copy()

df["Label"] = df["Label"].map({"good": 0, "bad": 1})
df = df.dropna(subset=["Label"]).copy()
df["Label"] = df["Label"].astype(int)

# Match training's duplicate and conflicting-label cleanup.
df = df.drop_duplicates(subset=["URL", "Label"])
conflicts = df.groupby("URL")["Label"].nunique()
conflicting_urls = conflicts[conflicts > 1].index
df = df[~df["URL"].isin(conflicting_urls)].copy()
df = df.drop_duplicates(subset=["URL"]).reset_index(drop=True)

df["hostname"] = df["URL"].apply(get_hostname)
df = df[df["hostname"] != ""].reset_index(drop=True)

print("Rows with usable hostnames:", len(df))
print("Unique hostnames:", df["hostname"].nunique())
print("Label counts:", df["Label"].value_counts().to_dict())

# Split by hostname so a hostname cannot appear in both sets.
splitter = GroupShuffleSplit(n_splits=1, test_size=0.20, random_state=42)
train_idx, test_idx = next(
    splitter.split(df, df["Label"], groups=df["hostname"])
)

train_df = df.iloc[train_idx].copy()
test_df = df.iloc[test_idx].copy()

train_hosts = set(train_df["hostname"])
test_hosts = set(test_df["hostname"])
overlap = train_hosts & test_hosts

print("Training rows:", len(train_df))
print("Test rows:", len(test_df))
print("Training hostnames:", len(train_hosts))
print("Test hostnames:", len(test_hosts))
print("Hostname overlap:", len(overlap))

if overlap:
    raise RuntimeError("Hostname leakage detected between train and test.")


print("Extracting 26 features...")
X_train_26 = trainer.extract_improved_features_dataframe(train_df)
X_test_26 = trainer.extract_improved_features_dataframe(test_df)

print("Extracting 11 features...")
from backend.feature_extractor import (
    extract_features,
    FEATURE_NAMES,
)

X_train_11 = pd.DataFrame(
    [extract_features(url) for url in train_df["URL"]],
    columns=FEATURE_NAMES,
)
X_test_11 = pd.DataFrame(
    [extract_features(url) for url in test_df["URL"]],
    columns=FEATURE_NAMES,
)

y_train = train_df["Label"].to_numpy()
y_test = test_df["Label"].to_numpy()

MODEL_PATH_11 = (
    ROOT / "models" / "lightgbm" / "lightgbm_model.pkl"
)

MODEL_PATH_26 = (
    ROOT / "models" / "lightgbm" / "lightgbm_model_26_parity_candidate.pkl"
)


def evaluate_model(model_path, X_test, y_test, model_name):
    print(f"\nLoading {model_name}...")

    if not model_path.exists():
        raise FileNotFoundError(f"Model not found: {model_path}")

    model = joblib.load(model_path)

    if model.n_features_in_ != X_test.shape[1]:
        raise ValueError(
            f"{model_name} expects {model.n_features_in_} features, "
            f"but test data has {X_test.shape[1]}."
        )

    print("Model loaded successfully.")
    print("Feature count:", model.n_features_in_)

    probabilities = model.predict_proba(X_test)[:, 1]

    for threshold in [0.30, 0.40, 0.50, 0.60]:
        predictions = (probabilities >= threshold).astype(int)

        print(f"\n{model_name} | Threshold: {threshold:.2f}")
        print(f"Accuracy:  {accuracy_score(y_test, predictions):.4f}")
        print(
            f"Precision: "
            f"{precision_score(y_test, predictions, zero_division=0):.4f}"
        )
        print(
            f"Recall:    "
            f"{recall_score(y_test, predictions, zero_division=0):.4f}"
        )
        print(
            f"F1-score:  "
            f"{f1_score(y_test, predictions, zero_division=0):.4f}"
        )

    predictions = (probabilities >= 0.30).astype(int)

    print(f"\n{model_name} | Confusion matrix at threshold 0.30:")
    print(confusion_matrix(y_test, predictions, labels=[0, 1]))


evaluate_model(
    MODEL_PATH_11,
    X_test_11,
    y_test,
    "11-feature active model",
)

evaluate_model(
    MODEL_PATH_26,
    X_test_26,
    y_test,
    "26-feature parity candidate",
)
