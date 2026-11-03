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

PROJECT_ROOT = os.path.dirname(BASE_DIR)

if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


# --------------------------------------------------
# Import the inference bridge
# --------------------------------------------------

from model_inference_bridge import predict_with_bert_gnn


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

    if not isinstance(url, str) or not url.strip():
        raise ValueError("URL must be a non-empty string")

    url = url.strip()

    # ----------------------------------------------
    # 1. Extract features
    # ----------------------------------------------

    features = extract_features_26(url)

<<<<<<< HEAD
    feature_values = [features[name] for name in FEATURE_NAMES_26]
=======
    feature_values = [
        features[name]
        for name in FEATURE_NAMES
    ]
>>>>>>> 428dd072eb99bb7095daacdccaf30e48f581076e

    X = pd.DataFrame(
        [feature_values],
        columns=FEATURE_NAMES_26
    )


    # ----------------------------------------------
    # 2. LightGBM prediction
    # ----------------------------------------------

    probabilities = model.predict_proba(X)[0]

    phishing_probability = float(probabilities[1])

    prediction_value = int(model.predict(X)[0])

    prediction = (
        "PHISHING" if prediction_value == 1 else "SAFE"
    )


    # ----------------------------------------------
    # 3. Confidence
    # ----------------------------------------------

    confidence = (
        phishing_probability * 100
        if prediction == "PHISHING"
        else (1 - phishing_probability) * 100
    )

    confidence_normalized = confidence / 100


    # ----------------------------------------------
    # 4. SHAP explanation and evidence
    # ----------------------------------------------

    explanation = explain_prediction(features)

    shap_evidence = calculate_shap_evidence(features)


    # ----------------------------------------------
    # 5. Real BERT and GNN inference
    # ----------------------------------------------

    # Raises an error if either model fails.
    # Do not silently substitute LightGBM probabilities.

    model_outputs = predict_with_bert_gnn(url)

    bert_probability = float(
        model_outputs["bert_probability"]
    )

    gnn_probability = float(
        model_outputs["gnn_probability"]
    )

    for name, probability in (
        ("BERT", bert_probability),
        ("GNN", gnn_probability),
        ("LightGBM", phishing_probability),
    ):
        if not 0.0 <= probability <= 1.0:
            raise ValueError(
                f"{name} returned an invalid probability"
            )


    # ----------------------------------------------
<<<<<<< HEAD
    # 9. Adaptive Risk Engine
    # ----------------------------------------------

    
    # Use actual independent model predictions.
    bert_probability = float(predict_bert(url))
    gnn_probability = float(predict_gnn(url))



    # ----------------------------------------------
    # 9A. Model disagreement
=======
    # 6. Model disagreement
>>>>>>> 428dd072eb99bb7095daacdccaf30e48f581076e
    # ----------------------------------------------

    model_disagreement = risk_engine.calculate_mdi(
        bert_probability,
        phishing_probability,
        gnn_probability
    )


    # ----------------------------------------------
    # 7. Adaptive risk score
    # ----------------------------------------------

    
    risk_result = risk_engine.evaluate_risk(
        p_bert=bert_probability,
        p_lgbm=phishing_probability,
        p_gnn=gnn_probability,
        features=features
    )

    adaptive_risk_score = risk_result["risk_score"]



    # ----------------------------------------------
    # 8. Adaptive risk level
    # ----------------------------------------------

    adaptive_risk_level = risk_result["decision"]


    # ----------------------------------------------
    # 9. Prepare result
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
        "risk_score": round(adaptive_risk_score, 2),
        "risk_level": adaptive_risk_level,
        "shap_evidence": shap_evidence,
        "model_disagreement": model_disagreement,
        "explanation": explanation
    }
