import joblib
import pandas as pd
from pathlib import Path

from backend.feature_extractor import FEATURE_NAMES_26, extract_features_26

MODEL_DIR = Path("models/lightgbm")

test_urls = [
    "https://google.com",
    "https://wikipedia.org",
    "https://hindustanuniv.ac.in",
    "https://paypal.com",
    "http://paypal-login-verify.example.com",
]

for model_path in sorted(MODEL_DIR.glob("*.pkl")):
    try:
        model = joblib.load(model_path)

        # Only compare models trained with the same 26 features
        if model.n_features_in_ != 26:
            continue

        print(f"\n{'=' * 60}")
        print(f"MODEL: {model_path.name}")

        for url in test_urls:
            features = extract_features_26(url)

            X = pd.DataFrame(
                [[features[name] for name in FEATURE_NAMES_26]],
                columns=FEATURE_NAMES_26,
            )

            probabilities = model.predict_proba(X)[0]
            phishing_index = list(model.classes_).index(1)
            phishing_probability = probabilities[phishing_index] * 100

            print(f"{url:45} {phishing_probability:7.2f}%")

    except Exception as e:
        print(f"\nERROR: {model_path.name}: {e}")