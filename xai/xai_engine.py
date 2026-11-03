
import os
import joblib
import pandas as pd
import shap

from backend.feature_extractor import (
    extract_features,
    extract_features_26,
    FEATURE_NAMES as FEATURE_NAMES_11,
    FEATURE_NAMES_26,
)

# --------------------------------------------------
# 1. Project paths
# --------------------------------------------------

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


MODEL_PATH_11 = os.path.join(
    BASE_DIR,
    "models",
    "lightgbm",
    "lightgbm_model.pkl",
)

MODEL_PATH_26 = os.path.join(
    BASE_DIR,
    "models",
    "lightgbm",
    "lightgbm_model_26_parity_candidate.pkl",
)


def load_model_for_feature_count(feature_count):
    """Load the model matching the requested feature count."""
    if feature_count == 11:
        model_path = MODEL_PATH_11
        expected_names = FEATURE_NAMES_11
    elif feature_count == 26:
        model_path = MODEL_PATH_26
        expected_names = FEATURE_NAMES_26
    else:
        raise ValueError(
            f"Unsupported feature count: {feature_count}. "
            "Expected 11 or 26."
        )

    loaded_model = joblib.load(model_path)

    if loaded_model.n_features_in_ != len(expected_names):
        raise ValueError(
            f"Model at {model_path} expects "
            f"{loaded_model.n_features_in_} features, "
            f"but {len(expected_names)} were configured."
        )

    return loaded_model, expected_names


# Keep the original model active by default.
model, FEATURE_NAMES = load_model_for_feature_count(11)
explainer = shap.TreeExplainer(model)

print("XAI Engine loaded successfully")
print("Active model:", MODEL_PATH_11)
print("Model features:", model.n_features_in_)


# --------------------------------------------------
# 5. Create SHAP explainer
# --------------------------------------------------

explainer = shap.TreeExplainer(model)


print("XAI Engine loaded successfully")
print("Model features:", model.n_features_in_)
print("Feature names:", len(FEATURE_NAMES))
# --------------------------------------------------
# 6. Analyze a feature vector
# --------------------------------------------------


def analyze_lightgbm(features, feature_count=None):
    """Analyze a URL or feature vector using the matching LightGBM model."""

    # Determine which feature extractor and model to use.
    if isinstance(features, str):
        selected_count = feature_count or 11

        if selected_count == 11:
            features = extract_features(features)
        elif selected_count == 26:
            features = extract_features_26(features)
        else:
            raise ValueError(
                f"Unsupported feature count: {selected_count}"
            )

    elif isinstance(features, dict):
        selected_count = feature_count or len(features)

    else:
        selected_count = feature_count or len(features)

    # Load the model and feature names matching this input.
    selected_model, selected_names = load_model_for_feature_count(
        selected_count
    )

    # Ensure the supplied features match the selected model.
    if isinstance(features, dict):
        missing = [name for name in selected_names if name not in features]
        if missing:
            raise ValueError(f"Missing required features: {missing}")

        feature_values = [features[name] for name in selected_names]

    else:
        feature_values = list(features)

    if len(feature_values) != len(selected_names):
        raise ValueError(
            f"Expected {len(selected_names)} features, "
            f"received {len(feature_values)}."
        )

    X = pd.DataFrame([feature_values], columns=selected_names)

    # Predict using the selected model.
    probabilities = selected_model.predict_proba(X)[0]
    phishing_probability = float(probabilities[1])
    legitimate_probability = float(probabilities[0])

    prediction_value = int(selected_model.predict(X)[0])
    prediction = "Phishing" if prediction_value == 1 else "Legitimate"

    # Calculate SHAP explanations for this model.
    selected_explainer = shap.TreeExplainer(selected_model)
    shap_values = selected_explainer(X)
    values = shap_values.values

    if values.ndim == 3:
        values = values[0, :, 1]
    elif values.ndim == 2:
        values = values[0]

    values = [float(value) for value in values]

    # Rank features by absolute SHAP contribution.
    contributions = sorted(
        zip(selected_names, values),
        key=lambda item: abs(item[1]),
        reverse=True,
    )

    top_features = [
        {
            "feature": name,
            "shap_value": value,
            "impact": "increases phishing risk"
            if value > 0
            else "decreases phishing risk",
        }
        for name, value in contributions[:5]
    ]

    total_abs = sum(abs(value) for value in values)
    
    top_abs = sum(abs(value) for _, value in contributions[:5])
    shap_evidence = top_abs / total_abs if total_abs else 0.0

    if phishing_probability >= 0.75:
        risk = "High"
    elif phishing_probability >= 0.40:
        risk = "Medium"
    else:
        risk = "Low"

    return {
        "prediction": prediction,
        "prediction_value": prediction_value,
        "phishing_probability": phishing_probability,
        "legitimate_probability": legitimate_probability,
        "confidence": max(
            phishing_probability,
            legitimate_probability,
        ),
        "risk": risk,
        "shap_evidence": float(shap_evidence),
        "shap_top_features": top_features,
    }
