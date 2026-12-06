
import joblib
import pandas as pd

from backend.feature_extractor import FEATURE_NAMES_26, extract_features_26
from backend.lightgbm_policy import apply_lightgbm_policy

MODEL_PATH = "models/lightgbm/lightgbm_model_26_parity_candidate.pkl"

model = joblib.load(MODEL_PATH)
import os

print("Loaded Model Path:", os.path.abspath(MODEL_PATH))
print("Model Feature Count:", model.n_features_in_)
print("Model Feature Names:", model.feature_name_)

print("Model classes:", model.classes_)


test_urls = [
    "https://google.com",
    "https://www.google.com",
    "https://hindustanuniv.ac.in",
    "https://www.hindustanuniv.ac.in",
    "https://paypal.com",
    "http://paypal-login-verify.example.com",
]

for url in test_urls:
    features = extract_features_26(url)

    X = pd.DataFrame(
        [[features[name] for name in FEATURE_NAMES_26]],
        columns=FEATURE_NAMES_26,
    )

    probabilities = model.predict_proba(X)[0]
    raw_probability = float(probabilities[1])
    raw_prediction = int(model.predict(X)[0])
    effective_probability, effective_prediction, policy = apply_lightgbm_policy(
        url, raw_probability, raw_prediction
    )

    print("\nURL:", url)
    print("Classes:", model.classes_)
    print("Raw LightGBM phishing probability:", raw_probability)
    print("Effective LightGBM phishing probability:", effective_probability)
    print("Effective LightGBM prediction:", "PHISHING" if effective_prediction else "SAFE")
    print("Applied LightGBM policy:", policy)

    print("\nExtracted Feature Values:")
    for name in FEATURE_NAMES_26:
        print(f"{name}: {features[name]}")

    print("\nModel Feature Names:")
    print(model.feature_name_)