"""
=============================================================================
PhishGuard AI - Python Flask Backend API Server
Title: AI-Based Real-Time Phishing Website Detection Using Ensemble Learning
=============================================================================
This backend server handles:
1. URL Lexical & Structural Feature Extraction (30+ metrics)
2. Machine Learning / Deep Learning Inference Pipeline:
   - LightGBM (Tabular Feature Booster)
   - BERT (Semantic NLP Representation)
   - Graph Neural Network - GNN (URL lexical features)
   - Ensemble Voting Classifier
3. Explainable AI (SHAP XAI) feature importance computation
4. SQLite Database Persistence (scan_history.db)
=============================================================================
"""

import os
import hmac
from pyexpat import features
import re
import math
import time
import json
import pickle
import sqlite3
import datetime
import warnings
import numpy as np
import pandas as pd
from urllib.parse import urlparse, urlsplit, urlunsplit
from flask import Flask, request, jsonify, render_template, send_from_directory, abort

from backend.feature_extractor import FEATURE_NAMES_26, extract_features_26
from models.bert.predict import predict_bert_details
from models.gnn.predict import predict_gnn, GNN_DECISION_THRESHOLD
warnings.filterwarnings('ignore')
try:
    from backend.services.risk_engine import risk_engine
except ImportError:
    from services.risk_engine import risk_engine

from backend.services.threat_intelligence_service import check_threat_intelligence
try:
    from xai.shap_explainer import explain_prediction
    EXPLAINABILITY_STATUS = "available"
except Exception as shap_import_error:
    # SHAP is an optional explanation layer. A blocked or unavailable SHAP
    # dependency must not prevent the core phishing scan service from starting.
    explain_prediction = None
    EXPLAINABILITY_STATUS = "unavailable"
    print(
        "[Optional SHAP] Explanations disabled; scan models remain available: "
        f"{shap_import_error}"
    )
# Determine base directory paths
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "scan_history.db")

# Optional protection for clearing scan history. If PHISHGUARD_ADMIN_KEY is not set,
# behaviour is exactly as before (open). Set it as a host secret on a public deployment.
ADMIN_KEY = os.environ.get("PHISHGUARD_ADMIN_KEY", "").strip()


def _admin_authorized():
    """True when no admin key is configured, or the request supplies the right one."""
    if not ADMIN_KEY:
        return True
    supplied = request.headers.get("X-Admin-Key", "")
    return hmac.compare_digest(supplied.encode("utf-8"), ADMIN_KEY.encode("utf-8"))

# Initialize Flask application serving root directory static files
app = Flask(__name__, static_folder=None)
SAFE_STATIC_SUFFIXES = {".html", ".css", ".js", ".png", ".jpg", ".jpeg", ".webp", ".svg", ".ico", ".woff", ".woff2", ".ttf", ".otf"}
BLOCKED_STATIC_DIRS = {".git", "backend", "dataset", "models", "venv", "venv312", "__pycache__"}

@app.after_request
def add_cors_headers(response):
    response.headers['Access-Control-Allow-Origin'] = '*'
    response.headers['Access-Control-Allow-Headers'] = 'Content-Type,Authorization,X-Admin-Key'
    response.headers['Access-Control-Allow-Methods'] = 'GET,POST,DELETE,OPTIONS'
    return response


# =============================================================================
# 1. DATABASE INITIALIZATION (SQLite)
# =============================================================================
def init_db():
    """Initializes the SQLite database and creates the scan_history table if not exists."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS scan_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            url TEXT NOT NULL,
            domain TEXT NOT NULL,
            verdict TEXT NOT NULL,
            risk_score REAL NOT NULL,
            confidence REAL NOT NULL,
            source TEXT DEFAULT 'Web Dashboard',
            scanned_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            features_json TEXT,
            shap_json TEXT
        )
    """)
    conn.commit()
    conn.close()

# Initialize DB on server startup
init_db()


# =============================================================================
# 2. FEATURE EXTRACTION ENGINE (27 Model 2 Notebook Features)
# =============================================================================
SUSPICIOUS_KEYWORDS = [
    "login", "signin", "verify", "verification", "secure",
    "account", "update", "confirm", "banking", "password",
    "credential", "wallet", "paypal", "free", "bonus",
    "recover", "authentication", "authorize"
]

SHORTENING_SERVICES = [
    "bit.ly", "tinyurl.com", "goo.gl", "t.co",
    "ow.ly", "is.gd", "buff.ly", "adf.ly",
    "bit.do", "cutt.ly", "shorturl.at"
]

def extract_url_features(url):
    """
    Extract the shared 26 features used by the LightGBM model.
    """
    features = extract_features_26(url)

    parsed_url = urlparse(
        url if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url)
        else "http://" + url
    )

    hostname = parsed_url.hostname or ""

    return features, hostname


import joblib

# =============================================================================
# 3. MACHINE LEARNING & ENSEMBLE PREDICTION ENGINE
# =============================================================================

LIGHTGBM_MODEL_PATH = os.path.join(
    BASE_DIR,
    "models",
    "lightgbm",
    "lightgbm_model_26_parity_candidate.pkl",
)

PICKLE_MODEL_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)),
    "models",
    "phishing_model.pkl",
)

trained_model = None
model_feature_format = "notebook_26"

if os.path.exists(LIGHTGBM_MODEL_PATH):
    try:
        trained_model = joblib.load(LIGHTGBM_MODEL_PATH)

        if trained_model.n_features_in_ != len(FEATURE_NAMES_26):
            raise ValueError(
                f"Expected {len(FEATURE_NAMES_26)} features, "
                f"but model expects {trained_model.n_features_in_}."
            )

        model_feature_format = "notebook_26"
        print(
            "[ML Engine] Loaded 26-feature LightGBM model: "
            f"{LIGHTGBM_MODEL_PATH}"
        )

    except Exception as e:
        trained_model = None
        print(f"[ML Engine Warning] Could not load 26-feature model: {e}")

if trained_model is None:
    raise RuntimeError(
        "The selected 26-feature LightGBM model could not be loaded. "
        "Check the model path and feature count."
    )


def predict_phishing(url, features):
    """
    Multi-Layer Intelligent Phishing Detection Pipeline with Adaptive Risk Assessment.
    Integrates LightGBM, BERT URL-text analysis, URL-feature GNN, MDI & SHAP/XAI.
    """
    url_lower = url.lower()
    parsed_domain = urlparse(url if url.startswith(('http://', 'https://')) else 'http://' + url).netloc.lower()

    # 11 Feature vector for GitHub repository LightGBM model
    github_11_features = [
        features["URL_Length"],
        features["No_of_Dots"],
        features["No_of_Hyphens"],
        features["No_of_Digits"],
        features["Has_HTTPS"],
        features["No_of_Slashes"],
        features["No_of_Underscores"],
        features["No_of_QuestionMarks"],
        features["No_of_EqualSigns"],
        features["No_of_At"],
        features["Has_IP"]
    ]

    
    # 26-feature vector matching the selected LightGBM model
    lightgbm_26_features = [
        features[name] for name in FEATURE_NAMES_26
    ]

    
    if len(lightgbm_26_features) != trained_model.n_features_in_:
        raise ValueError(
            f"LightGBM expects {trained_model.n_features_in_} features, "
            f"but received {len(lightgbm_26_features)}."
        )


    try:
        df_input = pd.DataFrame(
            [lightgbm_26_features],
            columns=FEATURE_NAMES_26,
        )
        probabilities = trained_model.predict_proba(df_input)[0]
        # Class 1 represents phishing (bad=1, good=0).
        p_lgb = float(probabilities[1])
        bert_scores = predict_bert_details(url)
        p_bert = float(bert_scores["calibrated_probability"])
        raw_p_bert = float(bert_scores["raw_probability"])
        p_gnn = float(predict_gnn(url))
        confidence = round(float(max(probabilities) * 100), 1)
    except Exception as err:
        raise RuntimeError(
            f"Phishing model inference failed for URL: {url}"
        ) from err

    # Preserve each model's output exactly as produced by its loaded artifact.
    raw_p_lgb = p_lgb
    lightgbm_policy = "model"

    # 2. Evaluate Adaptive Risk Assessment Engine (backend/services/risk_engine.py)
    risk_eval = risk_engine.evaluate_risk(p_bert, p_lgb, p_gnn, features=features)
    
    mdi_val = risk_eval["mdi"]
    risk_score = risk_eval["risk_score"]
    decision = risk_eval["decision"]
    verdict = risk_eval["verdict"]
    confidence = risk_eval["confidence"]

   
    # Threat Intelligence Signals
    # External WHOIS, DNS, SSL and blacklist checks are not
    # implemented in this function, so do not fabricate results.
    threat_intelligence = {
        "domain_age": "Not checked",
        "domain_age_days": None,
        "ssl_status": "Not checked",
        "whois_status": "Not checked",
        "dns_status": "Not checked",
        "reputation": "Not checked",
        "blacklist_status": "Not checked",
    }


    # SHAP Explainable AI (XAI) Feature Attribution Weights
    shap_input = {
        name: features[name]
        for name in FEATURE_NAMES_26
    }

    print("SHAP input feature count:", len(shap_input))

    shap_features = []
    explainability_status = EXPLAINABILITY_STATUS
    if explain_prediction is not None:
        try:
            shap_result = explain_prediction(shap_input)
            shap_features = [
                {
                    "feature": item["feature"],
                    "contribution": item["shap_value"],
                    "impact": (
                        "danger"
                        if item["shap_value"] > 0
                        else "success"
                    ),
                }
                for item in shap_result["top_features"]
            ]
        except Exception as err:
            explainability_status = "unavailable"
            print(f"[Optional SHAP] Could not explain {url}: {err}")

    has_keyword = features['Suspicious_Keyword_Count'] > 0
    reasons = []
    if has_keyword:
        reasons.append({"type": "danger", "title": "Typosquatting & Brand Impersonation", "desc": "URL contains sensitive financial or authentication lure keywords."})
    if features["Has_HTTPS"] == 0:
        reasons.append({"type": "danger", "title": "Missing SSL Certificate", "desc": "Domain transmits unencrypted traffic over standard HTTP."})
    if features["No_of_Hyphens"] >= 2:
        reasons.append({"type": "warning", "title": "Excessive Hyphenation", "desc": "Domain contains multiple hyphens often used to mimic trusted hosts."})
    if not reasons:
        reasons.append({"type": "success", "title": "No strong URL-level risk indicators", "desc": "The URL has no lexical warning signals; this model result alone does not verify that the site is safe."})

    return {
        "url": url,
        "domain": parsed_domain,
        "verdict": verdict,
        "decision": decision,
        "model_decision": decision,
        "decision_source": risk_eval.get("decision_source", "ensemble"),
        "risk_score": risk_score,
        "confidence": confidence,
        "bert_probability": round(p_bert, 3),
        "raw_bert_probability": round(raw_p_bert, 3),
        "bert_probability_calibrated": bert_scores["calibrated"],
        "bert_probability_method": bert_scores["method"],
        "gnn_probability": round(p_gnn, 3),
        "gnn_threshold": GNN_DECISION_THRESHOLD,
        "lightgbm_probability": round(p_lgb, 3),
        "raw_lightgbm_probability": round(raw_p_lgb, 3),
        "lightgbm_policy": lightgbm_policy,
        "model_disagreement": round(mdi_val, 4),
        "threat_intelligence": threat_intelligence,
        "shap_features": shap_features,
        "shap_explanations": shap_features,
        "explainability_status": explainability_status,
        "reasons": reasons,
        "adaptive_risk_assessment": {
            "prs_conceptual": risk_eval["prs"],
            "risk_level_explanation": risk_eval["explanation"],
            "weights": risk_eval.get("weights", {"w_bert": 0.15, "w_lgbm": 0.25, "w_gnn": 0.60}),
            "formula": "Model ensemble risk = 0.15(P_BERT_calibrated) + 0.25(P_LightGBM) + 0.60(P_GNN) + 0.05(MDI)",
            "weights_status": "Adaptive Risk Assessment Engine (backend/services/risk_engine.py)"
        }
    }


def normalize_root_url(url):
    """Give host-only URLs their browser-equivalent root path for consistent features."""
    parts = urlsplit(url)
    if parts.netloc and not parts.path:
        parts = parts._replace(path="/")
    return urlunsplit(parts)


# =============================================================================
# 4. REST API ENDPOINTS
# =============================================================================

@app.route('/api/scan', methods=['POST', 'GET'])
def scan_url_api():
    """
    Primary API Endpoint: Accepts URL via POST JSON body or GET query parameter.
    Performs multi-layer feature extraction, BERT/GNN/LightGBM inference, MDI, Threat Intel & Adaptive Risk.
    """
    if request.method == 'POST':
        data = request.get_json(silent=True) or {}
        url = data.get('url') or request.form.get('url')
        source = data.get('source', 'Web Dashboard')
    else:
        url = request.args.get('url')
        source = request.args.get('source', 'Web Dashboard')

    if not url:
        return jsonify({"error": "Missing 'url' parameter"}), 400

    # Auto-fix scheme
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    # Browsers represent a host-only homepage with a trailing slash. Normalize
    # dashboard inputs the same way so URL Length/path features do not flip scores.
    url = normalize_root_url(url)

    # Execute the local ML pipeline, then query available reputation sources.
    features, domain = extract_url_features(url)
    prediction = predict_phishing(url, features)
    intelligence = check_threat_intelligence(url)
    intelligence_available = bool(intelligence.get("available_sources"))

    vt_report = intelligence.get("virustotal", {}) or {}
    domain_report = vt_report.get("domain_report", {}) or {}
    if not domain_report and vt_report.get("scope") == "domain":
        domain_report = vt_report
    has_domain_report = bool(domain_report.get("available"))
    if has_domain_report:
        missing_domain_data = "Not present in VirusTotal domain report"
    elif vt_report.get("scope") == "URL":
        missing_domain_data = "Not included in exact-URL report"
    else:
        missing_domain_data = "No domain report available"

    registration_data = intelligence.get("registration", {}) or {}
    rdap_age = registration_data.get("domain_age_days")
    vt_age = domain_report.get("domain_age_days") if has_domain_report else None
    domain_age_days = rdap_age if rdap_age is not None else vt_age
    if domain_age_days is not None:
        registration_source = "RDAP" if rdap_age is not None else "VirusTotal WHOIS record"
        domain_age_display = f"{int(domain_age_days):,} days ({registration_source})"
    else:
        domain_age_display = missing_domain_data

    if intelligence.get("is_malicious"):
        blacklist_display = "Confirmed match: " + ", ".join(intelligence.get("sources", []))
    elif intelligence.get("is_suspicious"):
        blacklist_display = (
            f"Suspicious detections (VT malicious={int(vt_report.get('malicious', 0) or 0)}, "
            f"suspicious={int(vt_report.get('suspicious', 0) or 0)})"
        )
    elif intelligence.get("is_benign"):
        blacklist_display = (
            f"VirusTotal: {int(vt_report.get('harmless', 0) or 0)} harmless; "
            "no malicious/suspicious detections"
        )
    elif intelligence.get("is_domain_benign"):
        blacklist_display = (
            f"VirusTotal hostname: {int(domain_report.get('harmless', 0) or 0)} harmless; "
            "no malicious/suspicious detections"
        )
    elif intelligence_available:
        checked_names = [
            {"virustotal": "VirusTotal", "phishtank": "PhishTank", "openphish": "OpenPhish"}.get(name, name)
            for name in intelligence.get("available_sources", [])
        ]
        unavailable_names = [
            {"virustotal": "VirusTotal", "phishtank": "PhishTank", "openphish": "OpenPhish"}.get(name, name)
            for name, report in (
                ("virustotal", intelligence.get("virustotal", {})),
                ("phishtank", intelligence.get("phishtank", {})),
                ("openphish", intelligence.get("openphish", {})),
            )
            if not report.get("available")
        ]
        blacklist_display = (
            "No match in " + ", ".join(checked_names)
            if checked_names else "No confirmed threat match"
        )
        if unavailable_names:
            blacklist_display += "; unavailable: " + ", ".join(unavailable_names)
    else:
        blacklist_display = "Lookup unavailable"

    live_network = intelligence.get("network", {}) or {}
    live_dns = live_network.get("dns", {}) or {}
    live_tls = live_network.get("tls", {}) or {}
    prediction["threat_intelligence"] = {
        "domain_age": domain_age_display,
        "domain_age_days": domain_age_days,
        "ssl_status": (
            live_tls.get("summary")
            or domain_report.get("ssl_summary")
            or missing_domain_data
        ),
        "whois_status": (
            registration_data.get("summary")
            if registration_data.get("data_available")
            else domain_report.get("whois_summary")
            or registration_data.get("summary")
            or missing_domain_data
        ),
        "dns_status": (
            live_dns.get("summary")
            or domain_report.get("dns_summary")
            or missing_domain_data
        ),
        "reputation": (
            "Confirmed phishing" if intelligence.get("is_malicious") else
            "Suspicious reputation signal" if intelligence.get("is_suspicious") else
            "Clean URL reputation consensus" if intelligence.get("is_benign") else
            "Clean hostname consensus; exact URL unreported" if intelligence.get("is_domain_benign") else
            "No confirmed phishing match" if intelligence_available else
            "Lookup unavailable"
        ),
        "blacklist_status": blacklist_display,
        "is_malicious": bool(intelligence.get("is_malicious")),
        "is_suspicious": bool(intelligence.get("is_suspicious")),
        "is_benign": bool(intelligence.get("is_benign")),
        "is_domain_benign": bool(intelligence.get("is_domain_benign")),
        "sources": intelligence.get("sources", []),
        "available_sources": intelligence.get("available_sources", []),
        "provider_details": {
            "phishtank": intelligence.get("phishtank", {}),
            "virustotal": vt_report,
            "openphish": intelligence.get("openphish", {}),
            "live_network": live_network,
            "registration": registration_data,
        },
        "message": intelligence.get("message", "No reputation result"),
    }

    model_probabilities = (
        float(prediction["bert_probability"]),
        float(prediction["gnn_probability"]),
        float(prediction["lightgbm_probability"]),
    )
    strong_model_signal = any(value >= 0.80 for value in model_probabilities)

    if intelligence.get("is_malicious"):
        prediction["decision"] = "Phishing"
        prediction["verdict"] = "Phishing"
        prediction["decision_source"] = "threat_intelligence"
        threat_explanation = (
            "A verified phishing feed reported this URL: "
            + ", ".join(intelligence.get("sources", []))
            + ". The three model scores and model ensemble risk score remain unchanged."
        )
        prediction.setdefault("reasons", []).insert(0, {
            "type": "danger",
            "title": "Confirmed phishing reputation match",
            "desc": threat_explanation,
        })
        risk_assessment = prediction.get("adaptive_risk_assessment")
        if isinstance(risk_assessment, dict):
            risk_assessment["risk_level_explanation"] = threat_explanation
    elif (
        intelligence.get("is_benign")
        and not strong_model_signal
        and float(prediction.get("risk_score", 100.0)) < 55
    ):
        # A clean reputation can resolve low-risk cases, but cannot erase model warnings.
        prediction["decision"] = "Safe"
        prediction["verdict"] = "Safe"
        prediction["decision_source"] = "reputation_consensus"
        benign_explanation = (
            "VirusTotal reports at least 10 harmless engines and no malicious or suspicious detections for this exact URL. "
            "The three model scores and model ensemble risk score remain unchanged."
        )
        prediction["reasons"] = [{
            "type": "success",
            "title": "Independent benign reputation consensus",
            "desc": benign_explanation,
        }]
        risk_assessment = prediction.get("adaptive_risk_assessment")
        if isinstance(risk_assessment, dict):
            risk_assessment["risk_level_explanation"] = benign_explanation
        prediction["shap_features"] = []
        prediction["shap_explanations"] = []
    elif (
        intelligence.get("is_domain_benign")
        and not intelligence.get("is_malicious")
        and not intelligence.get("is_suspicious")
        and not strong_model_signal
        and float(prediction.get("risk_score", 100.0)) < 55
        and float(prediction.get("gnn_probability", 1.0)) < 0.8
        and float(prediction.get("lightgbm_probability", 1.0)) < 0.8
    ):
        # A clean hostname report can resolve a lone model false alarm. It is not a change to any model score.
        vt_report = intelligence.get("virustotal", {})
        domain_report = vt_report.get("domain_report", {})
        host = vt_report.get("host") or domain_report.get("host") or "this hostname"
        harmless = int(domain_report.get("harmless", vt_report.get("harmless", 0)) or 0)
        prediction["decision"] = "Safe"
        prediction["verdict"] = "Safe"
        prediction["decision_source"] = "domain_reputation_consensus"
        description = (
            f"VirusTotal reports {harmless} harmless engines and no malicious or suspicious detections for {host}. "
            "The exact URL has no report; model probabilities and model ensemble risk remain unchanged."
        )
        prediction["reasons"] = [{
            "type": "success",
            "title": "Clean hostname reputation; exact URL unreported",
            "desc": description,
        }]
        prediction["recommendation"] = "The hostname has a clean reputation report. Still verify the full address before entering sensitive information."
        risk_assessment = prediction.get("adaptive_risk_assessment")
        if isinstance(risk_assessment, dict):
            risk_assessment["risk_level_explanation"] = description
    elif (
        intelligence.get("is_suspicious")
        or strong_model_signal
        or float(prediction.get("risk_score", 0.0)) >= 55
    ):
        model_risk = float(prediction["risk_score"])
        clean_report = bool(
            intelligence.get("is_benign") or intelligence.get("is_domain_benign")
        )
        high_model_count = sum(value >= 0.80 for value in model_probabilities)
        low_model_count = sum(value <= 0.50 for value in model_probabilities)
        disagreement = float(prediction.get("model_disagreement", 0.0) or 0.0)
        mixed_clean_case = (
            clean_report
            and not intelligence.get("is_malicious")
            and not intelligence.get("is_suspicious")
            and model_risk < 80
            and high_model_count == 1
            and low_model_count >= 2
            and disagreement >= 0.25
        )

        if mixed_clean_case:
            # One model's warning is retained, but conflicting models plus clean reputation
            # should produce a review warning instead of a repeated red high-risk alert.
            prediction["decision"] = "Suspicious"
            prediction["decision_source"] = "model_reputation_conflict"
            review_title = "Mixed model and reputation signals"
            review_explanation = (
                "VirusTotal found no known malicious detections, but one model raised a warning "
                "while the other two scored low. The models disagree, so this is uncertain rather "
                "than a confirmed phishing result. Avoid entering sensitive information until you "
                "verify the address. All model scores and the ensemble risk score are unchanged."
            )
            prediction["threat_intelligence"]["reputation"] = (
                "Clean report; models disagree"
            )
        else:
            prediction["decision"] = (
                "Phishing" if model_risk >= 80 else
                "High Risk" if model_risk >= 55 else
                "Suspicious"
            )
            prediction["decision_source"] = (
                "threat_intelligence_suspicious" if intelligence.get("is_suspicious")
                else "ensemble_model_alert"
            )
            if clean_report:
                review_title = "Model warning conflicts with clean reputation"
                review_explanation = (
                    "VirusTotal returned a clean reputation report, but the model risk is elevated. "
                    "No detections do not prove that this address exists or is safe. Treat this URL as risky. "
                    "The three model probabilities and ensemble risk score are unchanged."
                )
                prediction["threat_intelligence"]["reputation"] = (
                    "Clean report conflicts with model warning"
                )
            else:
                review_title = "Needs review: strong model or reputation signal"
                review_explanation = (
                    "A model or reputation source raised a strong warning. The displayed probabilities "
                    "and model ensemble risk score are unchanged."
                )

        prediction["verdict"] = prediction["decision"]
        if not any(r.get("title") in {
            "Needs review: strong model or reputation signal",
            "Model warning conflicts with clean reputation",
            "Mixed model and reputation signals",
        } for r in prediction.get("reasons", [])):
            prediction.setdefault("reasons", []).insert(0, {
                "type": "warning",
                "title": review_title,
                "desc": review_explanation,
            })
        risk_assessment = prediction.get("adaptive_risk_assessment")
        if isinstance(risk_assessment, dict):
            risk_assessment["risk_level_explanation"] = review_explanation

    # Persist Scan Log in SQLite DB
    try:
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO scan_history (url, domain, verdict, risk_score, confidence, source, features_json, shap_json)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            url,
            domain,
            prediction['decision'],
            prediction['risk_score'],
            prediction['confidence'],
            source,
            json.dumps(features),
            json.dumps(prediction['shap_features'])
        ))
        conn.commit()
        conn.close()
    except Exception as e:
        print(f"[DB Warning] Unable to save log to SQLite: {e}")

    # Return JSON Response matching standard multi-layer payload
    return jsonify({
        "status": "success",
        "url": url,
        "domain": domain,
        "verdict": prediction['verdict'],
        "decision": prediction['decision'],
        "model_decision": prediction["model_decision"],
        "risk_score": prediction['risk_score'],
        "confidence": prediction['confidence'],
        "bert_probability": prediction['bert_probability'],
        "raw_bert_probability": prediction['raw_bert_probability'],
        "bert_probability_calibrated": prediction['bert_probability_calibrated'],
        "bert_probability_method": prediction['bert_probability_method'],
        "gnn_probability": prediction['gnn_probability'],
        "gnn_threshold": prediction['gnn_threshold'],
        "lightgbm_probability": prediction['lightgbm_probability'],
        "raw_lightgbm_probability": prediction['raw_lightgbm_probability'],
        "lightgbm_policy": prediction['lightgbm_policy'],
        "model_disagreement": prediction['model_disagreement'],
        "threat_intelligence": prediction['threat_intelligence'],
        "decision_source": prediction.get("decision_source", "ensemble"),
        "shap_features": prediction['shap_features'],
        "shap_explanations": prediction['shap_explanations'],
        "explainability_status": prediction['explainability_status'],
        "reasons": prediction['reasons'],
        "adaptive_risk_assessment": prediction['adaptive_risk_assessment'],
        "features": features,
        "scanned_at": datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    })


@app.route('/api/history', methods=['GET', 'DELETE'])
def scan_history_api():
    """Returns or clears historical scan logs from SQLite database."""
    if request.method == 'DELETE':
        if not _admin_authorized():
            return jsonify({"status": "error", "message": "Admin key required to clear scan history."}), 401
        conn = sqlite3.connect(DB_PATH)
        cursor = conn.cursor()
        cursor.execute("DELETE FROM scan_history")
        conn.commit()
        conn.close()
        return jsonify({"status": "success", "message": "Scan history cleared successfully."})

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM scan_history ORDER BY id DESC LIMIT 50")
    rows = cursor.fetchall()
    conn.close()

    history_list = []
    for row in rows:
        history_list.append({
            "id": row["id"],
            "url": row["url"],
            "domain": row["domain"],
            "verdict": row["verdict"],
            "risk_score": row["risk_score"],
            "confidence": row["confidence"],
            "source": row["source"],
            "scanned_at": row["scanned_at"]
        })

    return jsonify({"status": "success", "total": len(history_list), "history": history_list})


# =============================================================================
# 5. FRONTEND STATIC FILE ROUTING
# =============================================================================
@app.route('/')
def serve_index():
    return send_from_directory(BASE_DIR, 'index.html')

@app.route('/<path:path>')
def serve_static_file(path):
    normalized = os.path.normpath(path).replace("\\", "/")
    parts = normalized.split("/")
    if (
        normalized.startswith("/")
        or normalized == ".."
        or any(part in ("", ".", "..") or part.startswith(".") for part in parts)
        or any(part.lower() in BLOCKED_STATIC_DIRS for part in parts)
    ):
        abort(404)

    full_path = os.path.join(BASE_DIR, *parts)
    if os.path.isfile(full_path):
        if os.path.splitext(full_path)[1].lower() not in SAFE_STATIC_SUFFIXES:
            abort(404)
        return send_from_directory(BASE_DIR, normalized)

    # Keep extensionless frontend routes working; never turn a file-like path
    # such as /.env or /backend/app.py into a successful application response.
    if os.path.splitext(normalized)[1]:
        abort(404)
    return send_from_directory(BASE_DIR, 'index.html')


# =============================================================================
# 6. SERVER APPLICATION ENTRY POINT
# =============================================================================
if __name__ == '__main__':
    print("=" * 70)
    print(" [PhishGuard AI] Flask Machine Learning Backend Server")
    print(" [Server] Running at: http://127.0.0.1:5000")
    print(" [Database] SQLite DB Path: " + DB_PATH)
    print("=" * 70)
    app.run(host='127.0.0.1', port=5000, debug=False, use_reloader=False)
