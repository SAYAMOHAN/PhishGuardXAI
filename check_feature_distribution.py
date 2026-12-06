import pandas as pd

from backend.feature_extractor import (
    FEATURE_NAMES_26,
    extract_features_26
)

DATASET_PATH = "dataset/Processed_phishing_urls.csv"

df = pd.read_csv(DATASET_PATH)

# Sample URLs from both classes
good = df[df["Label"] == 0].sample(n=2000, random_state=42)
bad = df[df["Label"] == 1].sample(n=2000, random_state=42)

sample = pd.concat([good, bad])

rows = []

print("Extracting the exact 26 model features...")

for i, (_, row) in enumerate(sample.iterrows()):
    url = str(row["URL"])

    features = extract_features_26(url)

    features["Label"] = int(row["Label"])

    rows.append(features)

    if (i + 1) % 500 == 0:
        print(f"Processed {i + 1}/{len(sample)} URLs")

feature_df = pd.DataFrame(rows)

print("\nFeature count:", len(FEATURE_NAMES_26))
print("Extracted columns:", feature_df.shape[1] - 1)

print("\n========== FEATURE MEANS BY LABEL ==========")

comparison = feature_df.groupby("Label")[FEATURE_NAMES_26].mean().T

comparison.columns = ["GOOD", "PHISHING"]

comparison["Difference"] = (
    comparison["PHISHING"] - comparison["GOOD"]
)

print(comparison.sort_values("Difference", ascending=False))

print("\n========== FEATURE MEDIANS BY LABEL ==========")

print(feature_df.groupby("Label")[FEATURE_NAMES_26].median().T)

print("\n========== FEATURE DISTRIBUTION ==========")

for label in [0, 1]:
    print(f"\nLABEL {label}")

    subset = feature_df[feature_df["Label"] == label]

    print(subset[FEATURE_NAMES_26].describe().T)