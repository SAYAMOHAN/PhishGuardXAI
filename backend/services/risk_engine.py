"""
=============================================================================
PhishGuard AI - Adaptive Risk Assessment Engine
File Path: backend/services/risk_engine.py
=============================================================================
This module computes:
1. Model Disagreement Index (MDI = Std(P_BERT, P_GNN, P_LightGBM))
2. Weighted Phishing Risk Score (PRS) Adaptive Assessment Formula:
   PRS = 0.15 * P_BERT + 0.25 * P_LightGBM + 0.60 * P_GNN + 0.05 * MDI
3. 4-Tier Security Decision Mapping (SAFE, SUSPICIOUS, HIGH_RISK, PHISHING)
4. Model Disagreement & Consensus Evaluation
=============================================================================
"""

import numpy as np


class AdaptiveRiskEngine:
    """
    Adaptive Risk Assessment Engine integrating Multi-Model Ensemble predictions,
    Model Disagreement Index (MDI), OSINT Threat Signals, and Explainable AI.
    """

    def __init__(self, w_bert=0.15, w_lgbm=0.25, w_gnn=0.60):
        self.w_bert = w_bert
        self.w_lgbm = w_lgbm
        self.w_gnn = w_gnn

    def calculate_mdi(self, p_bert, p_lgbm, p_gnn):
        """
        Calculates Model Disagreement Index (MDI) as standard deviation across model predictions.
        MDI = sqrt( 1/3 * sum( (P_i - mean(P))^2 ) )
        """
        probs = [p_bert, p_lgbm, p_gnn]
        return float(np.std(probs))

    def evaluate_risk(self, p_bert, p_lgbm, p_gnn, features=None):
        """
        Computes the Adaptive Phishing Risk Score (PRS) and 4-tier security verdict.
        """
        # Calculate MDI
        mdi = self.calculate_mdi(p_bert, p_lgbm, p_gnn)

        # Conceptual PRS Base Formula
        prs_base = (self.w_bert * p_bert) + (self.w_lgbm * p_lgbm) + (self.w_gnn * p_gnn)
        
        # Apply MDI variance penalty adjustment
        prs_adjusted = np.clip(prs_base + (mdi * 0.05), 0.0, 1.0)
        risk_score = round(float(prs_adjusted * 100), 1)

        # 4-Tier Security Mapping
        if risk_score >= 80:
            verdict = "Phishing"
        elif risk_score >= 55:
            verdict = "High Risk"
        elif risk_score >= 30:
            verdict = "Suspicious"
        else:
            verdict = "Safe"

        # Model Agreement Index (not statistical confidence)
        confidence = round((1.0 - mdi) * 100, 1)
        return {
            "risk_score": risk_score,
            "prs": round(float(prs_adjusted), 4),
            "decision": verdict,
            "verdict": verdict,
            "mdi": round(mdi, 4),
            "confidence": confidence,
            "explanation": "Risk assessment based on model predictions and model disagreement.",
            "weights": {
                "w_bert": self.w_bert,
                "w_lgbm": self.w_lgbm,
                "w_gnn": self.w_gnn
            }
        }


# Singleton instance for backend import
risk_engine = AdaptiveRiskEngine()
