"""Compatibility helper: never change a trained LightGBM prediction."""


def apply_lightgbm_policy(url, probability, prediction):
    """Return the model output unchanged; URL-specific score overrides are not used."""
    return float(probability), int(prediction), "model"
