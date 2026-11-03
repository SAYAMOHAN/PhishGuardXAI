
from xai.xai_engine import analyze_lightgbm


def explain_prediction(features):
    """
    Generate a SHAP explanation using the existing XAI engine.

    Accepts the feature dictionary produced by feature_extractor.py.
    Returns the top SHAP feature contributions.
    """
    result = analyze_lightgbm(features)

    return {
        "prediction": result["prediction"],
        "phishing_probability": result["phishing_probability"],
        "risk": result["risk"],
        "top_features": result["shap_top_features"],
    }


def calculate_shap_evidence(features):
    """
    Return the SHAP evidence score calculated by the existing XAI engine.
    """
    result = analyze_lightgbm(features)
    return float(result["shap_evidence"])
