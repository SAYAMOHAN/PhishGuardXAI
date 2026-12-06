
from pathlib import Path
import sys

import numpy as np
import torch
from torch import nn
from torch_geometric.nn import GCNConv


ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from backend.feature_extractor import FEATURE_NAMES_26, extract_features_26
CHECKPOINT_PATH = ROOT / "models" / "gnn" / "saved_model" / "url_gcn.pt"


class URLGCN(nn.Module):
    def __init__(self, input_channels, hidden_channels=16):
        super().__init__()
        self.conv1 = GCNConv(input_channels, hidden_channels)
        self.conv2 = GCNConv(hidden_channels, hidden_channels)
        self.dropout = nn.Dropout(0.3)
        self.classifier = nn.Linear(hidden_channels, 2)

    def forward(self, x, edge_index):
        x = self.conv1(x, edge_index).relu()
        x = self.dropout(x)
        x = self.conv2(x, edge_index).relu()
        return self.classifier(x)


_checkpoint = torch.load(
    CHECKPOINT_PATH,
    map_location="cpu",
    weights_only=True,
)

_model = URLGCN(
    input_channels=_checkpoint["input_channels"],
    hidden_channels=_checkpoint["hidden_channels"],
)
_model.load_state_dict(_checkpoint["model_state_dict"])
_model.eval()

_MEAN = np.asarray(_checkpoint["scaler_mean"], dtype=np.float32)
_SCALE = np.asarray(_checkpoint["scaler_scale"], dtype=np.float32)
GNN_DECISION_THRESHOLD = float(_checkpoint["decision_threshold"])
_FEATURE_NAMES = _checkpoint.get("feature_names", FEATURE_NAMES_26)


def _features(url):
    """Use the backend's exact 26-feature extraction and saved column order."""
    extracted = extract_features_26(url)
    return np.asarray(
        [[extracted[name] for name in _FEATURE_NAMES]], dtype=np.float32
    )


def predict_gnn(url: str) -> float:
    """
    Return the model's phishing probability for a URL.

    The candidate was trained/evaluated on isolated URL nodes, matching this
    live inference path. It does not fetch or inspect page DOM structure.
    """
    raw = _features(url)
    scale = np.where(_SCALE == 0, 1.0, _SCALE)
    scaled = (raw - _MEAN) / scale

    x = torch.tensor(scaled, dtype=torch.float32)
    edge_index = torch.tensor([[0], [0]], dtype=torch.long)

    with torch.no_grad():
        logits = _model(x, edge_index)
        probability = torch.softmax(logits, dim=1)[0, 1].item()

    return float(probability)


def predict_gnn_label(url: str) -> dict:
    probability = predict_gnn(url)
    return {
        "phishing_probability": probability,
        "threshold": GNN_DECISION_THRESHOLD,
        "prediction": int(probability >= GNN_DECISION_THRESHOLD),
        "inference_mode": "single_node_url_feature_gcn",
    }


if __name__ == "__main__":
    samples = [
        "https://www.wikipedia.org/",
        "http://paypal.com.security-check.example/login",
    ]

    for sample in samples:
        print(sample)
        print(predict_gnn_label(sample))
