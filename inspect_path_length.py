import pandas as pd
import importlib.util
import numpy as np

# Load the training feature extractor
spec = importlib.util.spec_from_file_location(
    "trainer",
    "dataset/train_model.py"
)
trainer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trainer)

# Load dataset
df = pd.read_csv(
    "dataset/phishing_site_urls.csv",
    encoding="latin-1"
)

df.columns = ["URL", "Label"]
df = df.dropna(subset=["URL", "Label"])

# Sample each class
good = df[df["Label"].str.lower() == "good"].sample(
    n=5000, random_state=42
)
bad = df[df["Label"].str.lower() == "bad"].sample(
    n=5000, random_state=42
)

samples = pd.concat([good, bad])

# Locate Path_Length feature
path_index = trainer.FEATURE_NAMES.index("Path_Length")

good_lengths = []
bad_lengths = []

for _, row in samples.iterrows():
    features = trainer.extract_improved_features_single(row["URL"])
    value = features[path_index]

    if row["Label"].lower() == "good":
        good_lengths.append(value)
    else:
        bad_lengths.append(value)

print("\nPath_Length statistics")

print("\nLEGITIMATE:")
print("Mean:", np.mean(good_lengths))
print("Median:", np.median(good_lengths))
print("90th percentile:", np.percentile(good_lengths, 90))

print("\nPHISHING:")
print("Mean:", np.mean(bad_lengths))
print("Median:", np.median(bad_lengths))
print("90th percentile:", np.percentile(bad_lengths, 90))