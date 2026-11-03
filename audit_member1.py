import json
from pathlib import Path
import pandas as pd

ROOT = Path(__file__).resolve().parent
report = []

csv_files = [
    ROOT / "dataset" / "phishing_site_urls.csv",
    ROOT / "dataset" / "processed_phishing_urls.csv",
    ROOT / "datasets" / "processed" / "processed_phishing_urls.csv",
    ROOT / "notebooks" / "phishing_dataset_final_cleaned.csv",
]

for path in csv_files:
    if not path.exists():
        continue

    try:
        df = pd.read_csv(path, encoding="latin-1", nrows=600000)
        info = {
            "file": str(path.relative_to(ROOT)),
            "rows_inspected": len(df),
            "columns": list(df.columns),
            "missing_values": df.isna().sum().to_dict(),
            "duplicate_rows": int(df.duplicated().sum()),
        }

        for col in ["Label", "label", "target"]:
            if col in df.columns:
                info["label_distribution"] = (
                    df[col].astype(str).value_counts().to_dict()
                )
                break

        report.append(info)

    except Exception as exc:
        report.append({
            "file": str(path.relative_to(ROOT)),
            "error": str(exc),
        })

notebook_files = [
    ROOT / "notebooks" / "Preprocessed_phishing_site_urls.ipynb",
    ROOT / "notebooks" / "Preprocessed_phishing_site_urls (2).ipynb",
    ROOT / "dataset" / "Preprocessed_phishing_site_urls (1).ipynb",
]

for path in notebook_files:
    if not path.exists():
        continue

    try:
        notebook = json.loads(path.read_text(encoding="utf-8"))
        cells = []

        for cell in notebook.get("cells", []):
            source = "".join(cell.get("source", []))
            if source.strip():
                cells.append(source[:1500])

        report.append({
            "notebook": str(path.relative_to(ROOT)),
            "cell_count": len(notebook.get("cells", [])),
            "code_excerpt": cells[:12],
        })

    except Exception as exc:
        report.append({
            "notebook": str(path.relative_to(ROOT)),
            "error": str(exc),
        })

output = ROOT / "member1_audit_report.json"
output.write_text(
    json.dumps(report, indent=2, default=str),
    encoding="utf-8",
)

print("Audit complete:", output)
print("Files inspected:", len(report))