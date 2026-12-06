

import pandas as pd
from urllib.parse import urlparse

DATASET_PATH = "dataset/phishing_site_urls.csv"

df = pd.read_csv(DATASET_PATH, encoding="latin-1")
df.columns = ["URL", "Label"]

df["URL"] = df["URL"].astype(str).str.strip()
df["Label"] = df["Label"].astype(str).str.strip().str.lower()

def get_hostname(url):
    try:
        if not url.startswith(("http://", "https://")):
            url = "https://" + url

        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""

df["Hostname"] = df["URL"].apply(get_hostname)

domains = [
    "google.com",
    "hindustanuniv.ac.in",
    "paypal.com"
]

for domain in domains:
    exact = df[df["Hostname"] == domain]

    subdomains = df[
        df["Hostname"].str.endswith("." + domain, na=False)
    ]

    lookalikes = df[
        df["Hostname"].str.contains(domain, regex=False, na=False)
        & (df["Hostname"] != domain)
        & (~df["Hostname"].str.endswith("." + domain, na=False))
    ]

    print("\n" + "=" * 60)
    print("DOMAIN:", domain)

    print("\nEXACT DOMAIN:")
    print("Total:", len(exact))
    print(exact["Label"].value_counts())
    print(exact[["URL", "Label"]].head(10).to_string(index=False))

    print("\nGENUINE DOMAIN SUBDOMAIN PATTERN:")
    print("Total:", len(subdomains))
    print(subdomains["Label"].value_counts())
    print(subdomains[["URL", "Label"]].head(10).to_string(index=False))

    print("\nLOOKALIKE / SUFFIX DOMAINS:")
    print("Total:", len(lookalikes))
    print(lookalikes["Label"].value_counts())
    print(lookalikes[["URL", "Label"]].head(10).to_string(index=False))
