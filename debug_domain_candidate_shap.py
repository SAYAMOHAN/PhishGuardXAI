
import os
import pickle
import numpy as np
import pandas as pd
import shap

from dataset.train_model import (
    FEATURE_NAMES,
    extract_improved_features_single
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

MODEL_PATH = os.path.join(
    BASE_DIR,
    "models",
    "lightgbm",
    "lightgbm_model_26_domain_candidate.pkl"
)

TEST_URLS = [
    "https://www.google.com",
    "https://www.wikipedia.org",
    "https://www.amazon.com",
    "https://www.microsoft.com",
    "https://hindustanuniv.ac.in",
    "https://paypal.com.security-check.example/login"
]


def get_class1_shap_values(shap_values):

    # Some SHAP versions return a list per class
    if isinstance(shap_values, list):
        if len(shap_values) > 1:
            return shap_values[1]
        return shap_values[0]

    # Some versions return samples x features x classes
    if isinstance(shap_values, np.ndarray):
        if shap_values.ndim == 3:
            return shap_values[:, :, 1]

    return shap_values


def main():

    print("=" * 70)
    print("SHAP ANALYSIS - DOMAIN CANDIDATE MODEL")
    print("=" * 70)

    with open(MODEL_PATH, "rb") as file:
        model = pickle.load(file)

    print("\nCandidate model loaded.")

    feature_rows = [
        extract_improved_features_single(url)
        for url in TEST_URLS
    ]

    X = pd.DataFrame(
        feature_rows,
        columns=FEATURE_NAMES
    )

    probabilities = model.predict_proba(X)[:, 1]

    print("\nCalculating SHAP values...")

    explainer = shap.TreeExplainer(model)

    raw_shap_values = explainer.shap_values(X)

    shap_values = get_class1_shap_values(
        raw_shap_values
    )

    expected_value = explainer.expected_value

    if isinstance(expected_value, (list, np.ndarray)):
        expected_value = np.asarray(expected_value).flatten()

        if len(expected_value) > 1:
            expected_value = expected_value[1]
        else:
            expected_value = expected_value[0]

    for i, url in enumerate(TEST_URLS):

        print("\n" + "=" * 70)
        print("URL:", url)

        print(
            f"Phishing probability: "
            f"{probabilities[i] * 100:.2f}%"
        )

        print(
            f"SHAP base value (raw model output): "
            f"{float(expected_value):.4f}"
        )

        row_values = shap_values[i]

        feature_contributions = pd.DataFrame({
            "Feature": FEATURE_NAMES,
            "Feature_Value": X.iloc[i].values,
            "SHAP_Value": row_values
        })

        # Highest contributions pushing toward phishing
        positive = feature_contributions[
            feature_contributions["SHAP_Value"] > 0
        ].sort_values(
            by="SHAP_Value",
            ascending=False
        )

        # Highest contributions pushing away from phishing
        negative = feature_contributions[
            feature_contributions["SHAP_Value"] < 0
        ].sort_values(
            by="SHAP_Value",
            ascending=True
        )

        print("\nTOP 10 FEATURES PUSHING TOWARD PHISHING:")

        if positive.empty:
            print("No positive contributions.")
        else:
            print(
                positive.head(10).to_string(
                    index=False,
                    float_format=lambda x: f"{x:.4f}"
                )
            )

        print("\nTOP 10 FEATURES PUSHING AWAY FROM PHISHING:")

        if negative.empty:
            print("No negative contributions.")
        else:
            print(
                negative.head(10).to_string(
                    index=False,
                    float_format=lambda x: f"{x:.4f}"
                )
            )

    print("\n" + "=" * 70)
    print("SHAP ANALYSIS COMPLETED")
    print("=" * 70)


if __name__ == "__main__":
    main()
