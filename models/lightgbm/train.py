
import re
from pathlib import Path

import joblib
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import (
    accuracy_score,
    classification_report,
    confusion_matrix,
    precision_score,
    recall_score,
)
from sklearn.model_selection import train_test_split

ROOT = Path(__file__).resolve().parents[2]
DATASET_PATH = ROOT / "dataset" / "phishing_site_urls.csv"
CANDIDATE_MODEL_PATH = (
    ROOT / "models" / "lightgbm" / "lightgbm_model_candidate.pkl"
)

FEATURES = [
    "URL_Length",
    "No_of_Dots",
    "No_of_Hyphens",
    "No_of_Digits",
    "Has_HTTPS",
    "No_of_Slashes",
    "No_of_Underscores",
    "No_of_QuestionMarks",
    "No_of_EqualSigns",
    "No_of_At",
    "Has_IP",
]


def has_ip(url):
    pattern = r"(\d{1,3}\.){3}\d{1,3}"
    return int(bool(re.search(pattern, str(url))))


def main():
    if not DATASET_PATH.exists():
        raise FileNotFoundError(
            f"Original dataset not found: {DATASET_PATH}"
        )

    df = pd.read_csv(DATASET_PATH, encoding="latin-1")

    required = {"URL", "Label"}
    if not required.issubset(df.columns):
        raise ValueError(
            f"Expected columns {required}; found {list(df.columns)}"
        )

    df = df.dropna(subset=["URL", "Label"]).copy()
    df["URL"] = df["URL"].astype(str).str.strip()
    df["Label"] = df["Label"].astype(str).str.strip().str.lower()
    df = df[(df["URL"] != "") & (df["Label"] != "")]

    # Explicit mapping: legitimate=0, phishing=1.
    df["Label"] = df["Label"].map({"good": 0, "bad": 1})
    df = df.dropna(subset=["Label"]).copy()
    df["Label"] = df["Label"].astype(int)

    # Remove exact URL-label duplicates only.
    df = df.drop_duplicates(subset=["URL", "Label"]).copy()

    # Check whether the same URL has conflicting labels.
    conflicts = df.groupby("URL")["Label"].nunique()
    conflicting_urls = conflicts[conflicts > 1].index
    if len(conflicting_urls):
        print(
            "Removing URLs with conflicting labels:",
            len(conflicting_urls),
        )
        df = df[~df["URL"].isin(conflicting_urls)].copy()

    if df["Label"].nunique() != 2:
        raise ValueError("Both legitimate and phishing classes are required.")

    urls = df["URL"]

    df["URL_Length"] = urls.str.len()
    df["No_of_Dots"] = urls.str.count(r"\.")
    df["No_of_Hyphens"] = urls.str.count("-")
    df["No_of_Digits"] = urls.str.count(r"\d")
    df["Has_HTTPS"] = urls.str.lower().str.startswith("https://").astype(int)
    df["No_of_Slashes"] = urls.str.count("/")
    df["No_of_Underscores"] = urls.str.count("_")
    df["No_of_QuestionMarks"] = urls.str.count(r"\?")
    df["No_of_EqualSigns"] = urls.str.count("=")
    df["No_of_At"] = urls.str.count("@")
    df["Has_IP"] = urls.apply(has_ip)

    X = df[FEATURES]
    y = df["Label"]

    print("Dataset:", DATASET_PATH.relative_to(ROOT))
    print("Rows used:", len(df))
    print("Label counts (0=legitimate, 1=phishing):")
    print(y.value_counts().sort_index().to_string())
    print("Features:", len(FEATURES))

    X_train, X_test, y_train, y_test = train_test_split(
        X,
        y,
        test_size=0.2,
        random_state=42,
        stratify=y,
    )

    model = LGBMClassifier(random_state=42, n_jobs=-1)
    model.fit(X_train, y_train)

    predictions = model.predict(X_test)
    probabilities = model.predict_proba(X_test)[:, 1]

    print("\nTest accuracy:", round(accuracy_score(y_test, predictions), 4))
    print("\nClassification report:")
    print(
        classification_report(
            y_test,
            predictions,
            labels=[0, 1],
            target_names=["Legitimate", "Phishing"],
            zero_division=0,
        )
    )
    print("\nConfusion matrix (actual rows, predicted columns):")
    print(confusion_matrix(y_test, predictions, labels=[0, 1]))

    print("\nThreshold evaluation:")
    for threshold in [0.30, 0.40, 0.50, 0.60]:
        threshold_predictions = (probabilities >= threshold).astype(int)
        precision = precision_score(
            y_test, threshold_predictions, zero_division=0
        )
        recall = recall_score(
            y_test, threshold_predictions, zero_division=0
        )
        tn, fp, fn, tp = confusion_matrix(
            y_test, threshold_predictions, labels=[0, 1]
        ).ravel()
        fpr = fp / (fp + tn) if (fp + tn) else 0

        print(
            f"Threshold={threshold:.2f} | "
            f"Precision={precision:.3f} | "
            f"Recall={recall:.3f} | "
            f"FPR={fpr:.3f} | "
            f"False negatives={fn}"
        )

    CANDIDATE_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, CANDIDATE_MODEL_PATH)
    print("\nCandidate model saved:", CANDIDATE_MODEL_PATH)


if __name__ == "__main__":
    main()
