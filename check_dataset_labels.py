import pandas as pd
from urllib.parse import urlparse

DATASET_PATH = "dataset/Processed_phishing_urls.csv"

df = pd.read_csv(DATASET_PATH)

print("DATASET SHAPE:", df.shape)
print("COLUMNS:", df.columns.tolist())

print("\n========== FULL LABEL DISTRIBUTION ==========")
print(df["Label"].value_counts(dropna=False))

print("\n========== LABEL DISTRIBUTION (%) ==========")
print(df["Label"].value_counts(normalize=True, dropna=False) * 100)

# Normalize URLs and extract domain safely

def extract_domain(value):
    try:
        url = str(value).strip()

        if not url or url.lower() in ["nan", "none"]:
            return "INVALID"

        if not url.startswith(("http://", "https://")):
            url = "http://" + url

        parsed = urlparse(url)
        domain = parsed.hostname

        if domain:
            return domain.lower().removeprefix("www.")

        return "INVALID"

    except Exception:
        return "INVALID"


df["domain"] = df["URL"].apply(extract_domain)

print("\nInvalid URLs:", (df["domain"] == "INVALID").sum())

print("\nTop 30 domains:")
print(df["domain"].value_counts().head(30))

print("\nTop domains with label counts:")
for domain in df["domain"].value_counts().head(30).index:
    subset = df[df["domain"] == domain]
    print(f"\n{domain} | Total: {len(subset)}")
    print(subset["Label"].value_counts())

print("\n========== TOP 30 DOMAINS ==========")
print(df["domain"].value_counts().head(30))

print("\n========== LABEL COUNTS FOR TOP DOMAINS ==========")
top_domains = df["domain"].value_counts().head(30).index

for domain in top_domains:
    subset = df[df["domain"] == domain]

    print(f"\nDOMAIN: {domain}")
    print("Records:", len(subset))
    print(subset["Label"].value_counts(dropna=False))

    print("\n========== DOMAIN LABEL MIXING ==========")

domain_label_table = pd.crosstab(
    df["domain"],
    df["Label"]
)

domain_label_table.columns = ["Legitimate", "Phishing"]

domain_label_table["Total"] = (
    domain_label_table["Legitimate"] +
    domain_label_table["Phishing"]
)

domain_label_table["Phishing_Ratio"] = (
    domain_label_table["Phishing"] /
    domain_label_table["Total"]
)

print("\nDomains appearing in BOTH labels:")
mixed_domains = domain_label_table[
    (domain_label_table["Legitimate"] > 0) &
    (domain_label_table["Phishing"] > 0)
]

print("Mixed domain count:", len(mixed_domains))
print(mixed_domains.sort_values("Total", ascending=False).head(30))

print("\nDomains appearing ONLY as legitimate:")
print(
    domain_label_table[
        (domain_label_table["Legitimate"] > 0) &
        (domain_label_table["Phishing"] == 0)
    ].sort_values("Total", ascending=False).head(30)
)

print("\nDomains appearing ONLY as phishing:")
print(
    domain_label_table[
        (domain_label_table["Phishing"] > 0) &
        (domain_label_table["Legitimate"] == 0)
    ].sort_values("Total", ascending=False).head(30)
)