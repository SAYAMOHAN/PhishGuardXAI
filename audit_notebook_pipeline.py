
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

notebooks = [
    ROOT / "notebooks" / "Preprocessed_phishing_site_urls.ipynb",
    ROOT / "notebooks" / "Preprocessed_phishing_site_urls (2).ipynb",
    ROOT / "dataset" / "Preprocessed_phishing_site_urls (1).ipynb",
]

keywords = [
    "dropna", "drop_duplicates", "duplicated", "replace(",
    "map(", "label", "bad", "good", "phishing",
    "legitimate", "to_csv", "read_csv", "train_test_split",
    "value_counts", "resample", "sample(", "filter",
    "feature", "class", "isin(", "query("
]

report = []

for path in notebooks:
    if not path.exists():
        continue

    nb = json.loads(path.read_text(encoding="utf-8"))
    report.append(f"\n{'=' * 80}\nNOTEBOOK: {path.relative_to(ROOT)}")

    for i, cell in enumerate(nb.get("cells", [])):
        source = "".join(cell.get("source", []))
        if not source.strip():
            continue

        if any(word in source.lower() for word in keywords):
            report.append(f"\n--- CELL {i} ({cell.get('cell_type')}) ---")
            report.append(source[:3500])

            # Include relevant saved output summaries when available.
            for output in cell.get("outputs", []):
                text = output.get("text", [])
                if text:
                    report.append(
                        "SAVED OUTPUT:\n" + "".join(text)[:1200]
                    )

                data = output.get("data", {})
                plain = data.get("text/plain", [])
                if plain:
                    report.append(
                        "SAVED RESULT:\n" + "".join(plain)[:1200]
                    )

output_path = ROOT / "notebook_pipeline_audit.txt"
output_path.write_text("\n".join(report), encoding="utf-8")

print("Notebook audit complete:", output_path)
print("Characters written:", len("\n".join(report)))
