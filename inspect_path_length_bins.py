import pandas as pd
import importlib.util

spec = importlib.util.spec_from_file_location(
    "trainer",
    "dataset/train_model.py"
)

trainer = importlib.util.module_from_spec(spec)
spec.loader.exec_module(trainer)

df = pd.read_csv(
    "dataset/phishing_site_urls.csv",
    encoding="latin-1"
)

df.columns = ["URL", "Label"]
df = df.dropna(subset=["URL", "Label"])

df["Label"] = df["Label"].str.lower().str.strip()

path_index = trainer.FEATURE_NAMES.index("Path_Length")

records = []

for _, row in df.sample(
    n=20000,
    random_state=42
).iterrows():

    features = trainer.extract_improved_features_single(row["URL"])

    records.append({
        "Path_Length": features[path_index],
        "Label": row["Label"]
    })

data = pd.DataFrame(records)

data["Path_Bin"] = pd.cut(
    data["Path_Length"],
    bins=[-1, 5, 10, 20, 40, 60, 100, float("inf")],
    labels=["0-5", "6-10", "11-20", "21-40", "41-60", "61-100", "100+"]
)

print("\nPhishing percentage by Path_Length bin:")
print(
    data.groupby("Path_Bin", observed=True)["Label"]
    .apply(lambda x: (x == "bad").mean() * 100)
    .round(2)
)