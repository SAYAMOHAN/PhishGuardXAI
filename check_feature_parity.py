from dataset.train_model import (
    FEATURE_NAMES,
    extract_improved_features_single,
)
from backend.feature_extractor import (
    FEATURE_NAMES_26,
    extract_features_26,
)

test_urls = [
    "https://www.google.com",
    "google.com",
    "http://www.example.com/login?id=123",
    "https://example.com/verify/account",
]

all_passed = True

for url in test_urls:
    train_values = extract_improved_features_single(url)
    backend_values = extract_features_26(url)

    train_features = dict(zip(FEATURE_NAMES, train_values))

    mismatches = [
        name
        for name in FEATURE_NAMES_26
        if train_features[name] != backend_values[name]
    ]

    if mismatches:
        all_passed = False
        print(f"FAIL: {url}")
        print("Mismatched features:", mismatches)
    else:
        print(f"PASS: {url}")

print("\nOverall:", "PASS" if all_passed else "FAIL")