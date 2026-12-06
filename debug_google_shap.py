import joblib
import pandas as pd

from backend.feature_extractor import (
    extract_features_26,
    FEATURE_NAMES_26
)
from dataset.train_model import extract_improved_features_single

model = joblib.load(
    "models/lightgbm/lightgbm_model_26_parity_candidate.pkl"
)

urls = [
    "https://google.com/",
    "https://www.google.com/",
    "https://hindustanuniv.ac.in/",
    "https://www.hindustanuniv.ac.in/"
]

for url in urls:
    features = extract_improved_features_single(url)

    X = pd.DataFrame(
        [features],
        columns=FEATURE_NAMES_26
    )

    probability = model.predict_proba(X)[0][1]

    contributions = model.booster_.predict(
        X,
        pred_contrib=True
    )[0]

    feature_contributions = list(
        zip(FEATURE_NAMES_26, contributions[:-1])
    )

    feature_contributions.sort(
        key=lambda item: abs(item[1]),
        reverse=True
    )

    print("\nURL:", url)
    print("Phishing probability:", round(probability * 100, 2), "%")
    print("Top SHAP contributions:")

    for name, value in feature_contributions[:10]:
        print(f"{name}: {value:.4f}")