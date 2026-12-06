import os
import time
import pickle
import pandas as pd
import numpy as np

from urllib.parse import urlparse
from sklearn.model_selection import GroupShuffleSplit
from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix
)

from dataset.train_model import (
    FEATURE_NAMES,
    extract_improved_features_single,
    HAS_LIGHTGBM
)

if HAS_LIGHTGBM:
    from lightgbm import LGBMClassifier
else:
    from sklearn.ensemble import HistGradientBoostingClassifier


# ============================================================
# PATHS
# ============================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATASET_PATH = os.path.join(
    BASE_DIR,
    "dataset",
    "phishing_site_urls.csv"
)

MODEL_DIR = os.path.join(
    BASE_DIR,
    "models",
    "lightgbm"
)

# IMPORTANT: This is a separate candidate model.
# It does NOT overwrite the current production model.
MODEL_PATH = os.path.join(
    MODEL_DIR,
    "lightgbm_model_26_domain_candidate.pkl"
)


# ============================================================
# HOSTNAME EXTRACTION
# ============================================================

def extract_hostname(url):
    """
    Extract hostname for grouping.
    URLs sharing the same hostname will be placed in
    the same train or test group.
    """
    url = str(url).strip()

    try:
        parsed = urlparse(
            url if "://" in url else "http://" + url
        )

        hostname = parsed.hostname

        if hostname:
            return hostname.lower()

    except Exception:
        pass

    # Fallback for malformed URLs
    return url.lower()


# ============================================================
# DATASET LOADING AND CLEANING
# ============================================================

def load_and_clean_dataset():

    print("=" * 70)
    print("PHISHGUARD AI - DOMAIN-SPLIT LIGHTGBM TRAINING")
    print("=" * 70)

    if not os.path.exists(DATASET_PATH):
        raise FileNotFoundError(
            f"Dataset not found: {DATASET_PATH}"
        )

    print("\nLoading dataset...")

    df = pd.read_csv(
        DATASET_PATH,
        encoding="latin-1"
    )

    # Dataset contains URL and Label columns
    df.columns = ["URL", "Label"]

    df = df.dropna(
        subset=["URL", "Label"]
    ).copy()

    df["URL"] = df["URL"].astype(str).str.strip()

    df = df[df["URL"] != ""].copy()

    # Remove duplicate URL-label combinations
    df = df.drop_duplicates(
        subset=["URL", "Label"]
    )

    # Remove URLs having conflicting labels
    conflicting_urls = (
        df.groupby("URL")["Label"]
        .nunique()
    )

    conflicting_urls = conflicting_urls[
        conflicting_urls > 1
    ].index

    print(
        f"Conflicting URLs removed: "
        f"{len(conflicting_urls):,}"
    )

    df = df[
        ~df["URL"].isin(conflicting_urls)
    ].copy()

    df = df.drop_duplicates(
        subset=["URL"]
    ).reset_index(drop=True)

    # Label mapping
    df["Label"] = (
        df["Label"]
        .astype(str)
        .str.strip()
        .str.lower()
        .map({
            "good": 0,
            "bad": 1
        })
    )

    df = df.dropna(
        subset=["Label"]
    ).copy()

    df["Label"] = df["Label"].astype(int)

    # Hostname groups
    df["Hostname_Group"] = df["URL"].apply(
        extract_hostname
    )

    print(
        f"\nCleaned dataset size: {len(df):,}"
    )

    print("\nClass distribution:")

    print(
        df["Label"]
        .value_counts()
        .rename(index={
            0: "Legitimate",
            1: "Phishing"
        })
    )

    print(
        f"\nUnique hostnames: "
        f"{df['Hostname_Group'].nunique():,}"
    )

    return df


# ============================================================
# FEATURE EXTRACTION
# ============================================================

# ============================================================
# FEATURE EXTRACTION
# ============================================================

def extract_features(df):

    print("\nExtracting 26 URL features...")

    start_time = time.time()

    feature_rows = df["URL"].apply(
        extract_improved_features_single
    ).tolist()

    X = pd.DataFrame(
        feature_rows,
        columns=FEATURE_NAMES
    )

    print(
        f"Feature extraction completed in "
        f"{time.time() - start_time:.2f} seconds."
    )

    return X


def domain_based_split(X, y, groups):

    print("\nPerforming hostname-based split...")

    splitter = GroupShuffleSplit(
        n_splits=1,
        test_size=0.20,
        random_state=42
    )

    train_indices, test_indices = next(
        splitter.split(
            X,
            y,
            groups=groups
        )
    )

    X_train = X.iloc[train_indices]
    X_test = X.iloc[test_indices]

    y_train = y[train_indices]
    y_test = y[test_indices]

    train_groups = set(groups[train_indices])
    test_groups = set(groups[test_indices])

    overlap = train_groups.intersection(test_groups)

    print("\nSplit information:")
    print(f"Training URLs: {len(X_train):,}")
    print(f"Testing URLs: {len(X_test):,}")
    print(f"Training hostnames: {len(train_groups):,}")
    print(f"Testing hostnames: {len(test_groups):,}")
    print(f"Hostname overlap: {len(overlap)}")

    if len(overlap) > 0:
        raise RuntimeError("Hostname leakage detected!")

    print("Hostname leakage check: PASSED")

    print("\nClass distribution in train:")
    print(pd.Series(y_train).value_counts())

    print("\nClass distribution in test:")
    print(pd.Series(y_test).value_counts())

    return X_train, X_test, y_train, y_test



# ============================================================
# MODEL TRAINING
# ============================================================

def train_model(X_train, y_train):

    print("\nTraining LightGBM domain-split candidate...")

    if HAS_LIGHTGBM:
        model = LGBMClassifier(
            random_state=42,
            n_estimators=200,
            learning_rate=0.05,
            num_leaves=31,
            verbose=-1,
            min_child_samples=2,
            class_weight={0: 1.0, 1: 0.7}
        )

    else:

        model = HistGradientBoostingClassifier(
            random_state=42,
            max_iter=200,
            learning_rate=0.05
        )

    start_time = time.time()
    print("Training data shape:", X_train.shape)
    print("Expected feature count:", len(FEATURE_NAMES))

    model.fit(
        X_train,
        y_train
    )
    print("Model feature count:", model.n_features_in_)

    print(
        f"\nTraining completed in "
        f"{time.time() - start_time:.2f} seconds."
    )

    return model


# ============================================================
# EVALUATION
# ============================================================

def evaluate_model(model, X_test, y_test):

    print("\n" + "=" * 70)
    print("DOMAIN-SPLIT MODEL EVALUATION")
    print("=" * 70)

    probabilities = model.predict_proba(
        X_test
    )[:, 1]

    for threshold in [0.30, 0.40, 0.50, 0.60]:

        predictions = (
            probabilities >= threshold
        ).astype(int)

        tn, fp, fn, tp = confusion_matrix(
            y_test,
            predictions,
            labels=[0, 1]
        ).ravel()

        accuracy = accuracy_score(
            y_test,
            predictions
        )

        precision = precision_score(
            y_test,
            predictions,
            zero_division=0
        )

        recall = recall_score(
            y_test,
            predictions,
            zero_division=0
        )

        f1 = f1_score(
            y_test,
            predictions,
            zero_division=0
        )

        false_positive_rate = (
            fp / (fp + tn)
            if (fp + tn) > 0
            else 0
        )

        print("\n" + "-" * 50)

        print(
            f"Threshold: {threshold:.2f}"
        )

        print(
            f"Accuracy: {accuracy * 100:.2f}%"
        )

        print(
            f"Precision: {precision * 100:.2f}%"
        )

        print(
            f"Recall: {recall * 100:.2f}%"
        )

        print(
            f"F1-Score: {f1 * 100:.2f}%"
        )

        print(
            f"False Positive Rate: "
            f"{false_positive_rate * 100:.2f}%"
        )

        print("\nConfusion Matrix:")

        print(
            f"TN: {tn:,} | FP: {fp:,}"
        )

        print(
            f"FN: {fn:,} | TP: {tp:,}"
        )


# ============================================================
# SAVE CANDIDATE MODEL
# ============================================================

def save_model(model):

    os.makedirs(
        MODEL_DIR,
        exist_ok=True
    )

    with open(
        MODEL_PATH,
        "wb"
    ) as file:

        pickle.dump(
            model,
            file
        )

    print("\n" + "=" * 70)

    print(
        "DOMAIN-SPLIT CANDIDATE MODEL SAVED"
    )

    print(
        f"\nModel path:\n{MODEL_PATH}"
    )

    print(
        "\nThe original live model was NOT overwritten."
    )

    print("=" * 70)


# ============================================================
# MAIN
# ============================================================

def main():

    df = load_and_clean_dataset()

    X = extract_features(df)
    print("Extracted feature columns:")
    print(X.columns.tolist())

    print("Feature names expected:")
    print(FEATURE_NAMES)

    print("Missing features:")
    print(set(FEATURE_NAMES) - set(X.columns))

    print("Extra features:")
    print(set(X.columns) - set(FEATURE_NAMES))

    y = df["Label"].values

    groups = df["Hostname_Group"].values

    X_train, X_test, y_train, y_test = (
        domain_based_split(
            X,
            y,
            groups
        )
    )

    model = train_model(
        X_train,
        y_train
    )

    evaluate_model(
        model,
        X_test,
        y_test
    )

    save_model(model)


if __name__ == "__main__":
    main()