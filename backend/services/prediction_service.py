import os
from pyexpat import features
import sys
import joblib
import pandas as pd


# --------------------------------------------------
# Allow access to project root and backend files
# --------------------------------------------------

BASE_DIR = os.path.dirname(
    os.path.dirname(
        os.path.abspath(__file__)
    )
)

PROJECT_DIR = os.path.dirname(BASE_DIR)

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

if PROJECT_DIR not in sys.path:
    sys.path.insert(0, PROJECT_DIR)


# --------------------------------------------------
# Imports
# --------------------------------------------------

from feature_extractor import (
    extract_features_26,
    FEATURE_NAMES_26,
)

from xai.shap_explainer import (
    explain_prediction,
    calculate_shap_evidence
)

from services.risk_engine import risk_engine
from models.bert.predict import predict_bert
from models.gnn.predict import predict_gnn


# --------------------------------------------------
# Load LightGBM model
# --------------------------------------------------


MODEL_PATH = os.path.abspath(
    os.path.join(
        BASE_DIR,
        "..",
        "models",
        "lightgbm",
        "lightgbm_model_26_parity_candidate.pkl",
    )
)

model = joblib.load(MODEL_PATH)

if model.n_features_in_ != len(FEATURE_NAMES_26):
    raise ValueError(
        f"Model expects {model.n_features_in_} features, "
        f"but the extractor defines {len(FEATURE_NAMES_26)}."
    )

print("Prediction service: 26-feature LightGBM model loaded successfully!")
print("Model feature count:", model.n_features_in_)


# --------------------------------------------------
# Predict URL
# --------------------------------------------------

def predict_url(url):

    # ----------------------------------------------
    # 1. Extract features
    # ----------------------------------------------

    features = extract_features_26(url)

    feature_values = [features[name] for name in FEATURE_NAMES_26]

    X = pd.DataFrame(
        [feature_values],
        columns=FEATURE_NAMES_26
    )


    # ----------------------------------------------
    # 2. LightGBM prediction
    # ----------------------------------------------

    probabilities = model.predict_proba(X)[0]

    phishing_probability = float(
        probabilities[1]
    )

    prediction_value = int(
        model.predict(X)[0]
    )


    # ----------------------------------------------
    # 3. Prediction label
    # ----------------------------------------------

    if prediction_value == 1:
        prediction = "PHISHING"
    else:
        prediction = "SAFE"


    # ----------------------------------------------
    # 4. Confidence
    # ----------------------------------------------

    confidence = (
        phishing_probability * 100
        if prediction == "PHISHING"
        else (1 - phishing_probability) * 100
    )

    # Convert confidence to 0-1 scale
    confidence_normalized = confidence / 100


    # ----------------------------------------------
    # 5. Original LightGBM risk score
    # ----------------------------------------------

    lightgbm_risk_score = round(
        phishing_probability * 100
    )


    # ----------------------------------------------
    # 6. Original LightGBM risk level
    # ----------------------------------------------

    if lightgbm_risk_score >= 75:

        risk_level = "CRITICAL"

    elif lightgbm_risk_score >= 50:

        risk_level = "HIGH"

    elif lightgbm_risk_score >= 25:

        risk_level = "MEDIUM"

    else:

        risk_level = "LOW"


    # ----------------------------------------------
    # 7. SHAP explanation
    # ----------------------------------------------

    explanation = explain_prediction(
        features
    )


    # ----------------------------------------------
    # 8. SHAP evidence
    # ----------------------------------------------

    shap_evidence = calculate_shap_evidence(
        features
    )


    # ----------------------------------------------
    # 9. Adaptive Risk Engine
    # ----------------------------------------------

    
    # Use actual independent model predictions.
    bert_probability = float(predict_bert(url))
    gnn_probability = float(predict_gnn(url))



    # ----------------------------------------------
    # 9A. Model disagreement
    # ----------------------------------------------

    model_disagreement = risk_engine.calculate_mdi(
        bert_probability,
        phishing_probability,
        gnn_probability
    )


    # ----------------------------------------------
    # 9B. Adaptive Risk Score
    # ----------------------------------------------

    
    risk_result = risk_engine.evaluate_risk(
        p_bert=bert_probability,
        p_lgbm=phishing_probability,
        p_gnn=gnn_probability,
        features=features
    )

    adaptive_risk_score = risk_result["risk_score"]



    # ----------------------------------------------
    # 9C. Adaptive Risk Level
    # ----------------------------------------------

    adaptive_risk_level = risk_result["decision"]


    # ----------------------------------------------
    # 10. Prepare result
    # ----------------------------------------------

    return {

        "url": url,

        "prediction": prediction,

        "probability": phishing_probability,

        "lightgbm_probability": phishing_probability,
        
        "bert_probability": bert_probability,
        
        "gnn_probability": gnn_probability,

        "confidence": confidence,

        "confidence_normalized": confidence_normalized,

        "risk_score": round(
            adaptive_risk_score,
            2
        ),

        "risk_level": adaptive_risk_level,

        "shap_evidence": shap_evidence,

        "model_disagreement": model_disagreement,

        "explanation": explanation

    }
