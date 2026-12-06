import pandas as pd
import re

DATASET_PATH = "dataset/phishing_site_urls.csv"

df = pd.read_csv(DATASET_PATH, encoding="latin-1")
df.columns = ["URL", "Label"]

df["URL"] = df["URL"].astype(str).str.strip()
df["Label"] = df["Label"].astype(str).str.strip().str.lower()

domains = [
    "google.com",
    "hindustanuniv.ac.in",
    "paypal.com"
]

for domain in domains:
    matches = df[
        df["URL"].str.contains(
            re.escape(domain),
            case=False,
            na=False
        )
    ]

    print("\n" + "=" * 50)
    print("DOMAIN:", domain)
    print("Total matching rows:", len(matches))

    print("\nLabel distribution:")
    print(matches["Label"].value_counts())

    print("\nMatching URLs:")
    print(matches[["URL", "Label"]].head(20).to_string(index=False))