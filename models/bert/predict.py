from pathlib import Path
import hashlib
import json
import math

import torch
from transformers import AutoTokenizer, AutoModelForSequenceClassification

MODEL_DIR = Path(__file__).resolve().parent / "saved_model"
CALIBRATION_PATH = Path(__file__).resolve().parent / "temperature_calibration.json"

tokenizer = AutoTokenizer.from_pretrained(str(MODEL_DIR))
model = AutoModelForSequenceClassification.from_pretrained(str(MODEL_DIR))
model.eval()


def _weights_sha256():
    """Fingerprint the active checkpoint so stale calibration is never applied."""
    for filename in ("model.safetensors", "pytorch_model.bin"):
        weights_path = MODEL_DIR / filename
        if weights_path.is_file():
            digest = hashlib.sha256()
            with weights_path.open("rb") as weights_file:
                for chunk in iter(lambda: weights_file.read(1024 * 1024), b""):
                    digest.update(chunk)
            return digest.hexdigest()
    return None


def _load_calibration():
    try:
        profile = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
        temperature = float(profile["temperature"])
        expected_hash = str(profile["checkpoint_sha256"]).lower()
        actual_hash = _weights_sha256()
        if not math.isfinite(temperature) or temperature <= 0:
            raise ValueError("temperature must be a positive finite number")
        if not actual_hash or actual_hash != expected_hash:
            print("[BERT] Calibration profile ignored: checkpoint hash does not match.")
            return None
        print(f"[BERT] Validation temperature calibration loaded (T={temperature:.5f}).")
        return {"temperature": temperature, "profile": profile}
    except FileNotFoundError:
        return None
    except Exception as err:
        print(f"[BERT] Calibration profile ignored: {err}")
        return None


_CALIBRATION = _load_calibration()


def predict_bert_details(url: str) -> dict:
    """Return raw and, when a matching profile exists, calibrated phishing scores."""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("url must be a non-empty string")

    inputs = tokenizer(
        url.strip(),
        return_tensors="pt",
        truncation=True,
        max_length=96,
    )

    with torch.inference_mode():
        logits = model(**inputs).logits
        raw_probability = torch.softmax(logits, dim=1)[0, 1].item()
        temperature = _CALIBRATION["temperature"] if _CALIBRATION else 1.0
        calibrated_probability = torch.softmax(logits / temperature, dim=1)[0, 1].item()

    return {
        "raw_probability": float(raw_probability),
        "calibrated_probability": float(calibrated_probability),
        "calibrated": _CALIBRATION is not None,
        "temperature": float(temperature),
        "method": "temperature_scaling_validation" if _CALIBRATION else "raw_model_output",
    }


def predict_bert(url: str) -> float:
    """Return the original uncalibrated model probability for legacy callers."""
    return predict_bert_details(url)["raw_probability"]


if __name__ == "__main__":
    examples = [
        "https://www.wikipedia.org/",
        "http://paypal.com.security-check.example/login",
    ]

    for url in examples:
        scores = predict_bert_details(url)
        print(f"URL: {url}")
        print(f"Raw phishing probability: {scores['raw_probability']:.4f}")
        print(f"Displayed probability: {scores['calibrated_probability']:.4f}")
        print(f"Calibration applied: {scores['calibrated']}")
        print()
