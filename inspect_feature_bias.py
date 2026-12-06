
import os
import pandas as pd
import numpy as np

from dataset.train_model import (
    FEATURE_NAMES,
    extract_improved_features_single
)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

DATASET_PATH = os.path.join(
    BASE_DIR,
    "dataset",
    "phishing_site_urls.csv"
)

FEATURES_TO_INSPECT = [
    "Path_Length",
    "WWW_Indicator",
    "No_of_Underscores",
    "No_of_Hyphens",
    "Query_Length",
    "Domain_Length",
    "No_of_Dots",
    "Suspicious_Keyword_Count"
]


def main():

    print("=" * 70)
    print("PHISHGUARD AI - FEATURE BIAS INSPECTION")
    print("=" * 70)

    df = pd.read_csv(
        DATASET_PATH,
        encoding="latin-1"
    )

    df.columns = ["URL", "Label"]

    df = df.dropna(
        subset=["URL", "Label"]
    ).copy()

    df["URL"] = df["URL"].astype(str).str.strip()

    df = df[df["URL"] != ""].copy()

    df = df.drop_duplicates(
        subset=["URL", "Label"]
    )

    conflicting_urls = (
        df.groupby("URL")["Label"]
        .nunique()
    )

    conflicting_urls = conflicting_urls[
        conflicting_urls > 1
    ].index

    df = df[
        ~df["URL"].isin(conflicting_urls)
    ].copy()

    df = df.drop_duplicates(
        subset=["URL"]
    ).reset_index(drop=True)

    df["Label"] = (
        df["Label"]
        .astype(str)
        .str.strip()
        .str.lower()
        .map({
            "good": 0,
            "bad": 1
        })
    )

    df = df.dropna(
        subset=["Label"]
    ).copy()

    df["Label"] = df["Label"].astype(int)

    print(
        f"\nCleaned dataset: {len(df):,} URLs"
    )

    print("\nExtracting features...")

    feature_rows = df["URL"].apply(
        extract_improved_features_single
    ).tolist()

    X = pd.DataFrame(
        feature_rows,
        columns=FEATURE_NAMES
    )

    df = pd.concat(
        [
            df.reset_index(drop=True),
            X.reset_index(drop=True)
        ],
        axis=1
    )

    print("\n" + "=" * 70)
    print("FEATURE DISTRIBUTION BY CLASS")
    print("=" * 70)

    for feature in FEATURES_TO_INSPECT:

        print("\n" + "-" * 60)
        print(f"FEATURE: {feature}")

        for label, class_name in [
            (0, "LEGITIMATE"),
            (1, "PHISHING")
        ]:

            values = df.loc[
                df["Label"] == label,
                feature
            ]

            print(f"\n{class_name}:")

            print(
                f"Mean: {values.mean():.4f}"
            )

            print(
                f"Median: {values.median():.4f}"
            )

            print(
                f"25th percentile: "
                f"{values.quantile(0.25):.4f}"
            )

            print(
                f"75th percentile: "
                f"{values.quantile(0.75):.4f}"
            )

            if feature in [
                "WWW_Indicator",
                "No_of_Underscores",
                "No_of_Hyphens",
                "No_of_Dots"
            ]:

                print(
                    f"Percentage with value > 0: "
                    f"{(values > 0).mean() * 100:.2f}%"
                )

    print("\n" + "=" * 70)
    print("FEATURE BIAS INSPECTION COMPLETED")
    print("=" * 70)


if __name__ == "__main__":
    main()
