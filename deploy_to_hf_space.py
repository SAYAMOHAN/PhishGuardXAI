#!/usr/bin/env python3
"""
Upload PhishGuard AI to a Hugging Face *Docker Space*.

Run from the project root, using your project's Python (pip.exe is not needed):

    venv312\\Scripts\\python.exe deploy_to_hf_space.py --space YOUR_USERNAME/phishguard-ai

What it does
  1. Checks that the real BERT weights are present (not a Git LFS pointer).
  2. Copies ONLY the files needed at runtime into a clean bundle folder
     (datasets, notebooks, training scripts and backups are left out).
  3. Creates the Space (if it does not exist), optionally stores your API keys as
     Space secrets, and uploads the bundle.

Your Hugging Face token is read from the HF_TOKEN environment variable, or typed
at a hidden prompt. Never paste a token into a chat or commit it to GitHub.

Use --bundle-only to build the bundle folder without uploading anything.
"""
import argparse
import getpass
import hashlib
import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

ROOT_FILES = [
    "index.html", "history.html", "result.html", "settings.html", "about.html",
    "requirements.txt", "Dockerfile",
]
WHOLE_DIRS = ["css", "js", "backend", "xai"]
MODEL_FILES = [
    "models/bert/predict.py",
    "models/bert/temperature_calibration.json",
    "models/gnn/predict.py",
    "models/gnn/saved_model/url_gcn.pt",
    "models/lightgbm/lightgbm_model.pkl",
    "models/lightgbm/lightgbm_model_26_parity_candidate.pkl",
]
BERT_DIR = "models/bert/saved_model"  # copied whole: config, tokenizer files and weights
BERT_WEIGHTS = ROOT / BERT_DIR / "model.safetensors"
MIN_REAL_WEIGHTS_BYTES = 50_000_000  # an LFS pointer is ~134 bytes; the real file is ~437 MB

SECRET_NAMES = ["PHISHGUARD_ADMIN_KEY", "VIRUSTOTAL_API_KEY", "PHISHTANK_APP_KEY"]

SPACE_README = """---
title: PhishGuard AI
emoji: 🛡️
colorFrom: blue
colorTo: indigo
sdk: docker
app_port: 7860
pinned: false
---

# PhishGuard AI

AI-based real-time phishing website detection using BERT, a URL-feature GNN and LightGBM,
an adaptive risk engine, SHAP explainability and threat-intelligence lookups.
"""

IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", "*.sqlite", "*.sqlite3", ".env", ".env.*")


def fail(message):
    print("\nERROR: " + message)
    sys.exit(1)


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def check_project(skip_weight_check):
    missing = [f for f in ROOT_FILES + MODEL_FILES if not (ROOT / f).is_file()]
    missing += [d for d in WHOLE_DIRS + [BERT_DIR] if not (ROOT / d).is_dir()]
    if missing:
        fail("These required project files/folders are missing: " + ", ".join(missing)
             + "\nRun this script from the PhishGuardXAI project folder.")
    if skip_weight_check:
        return
    if not BERT_WEIGHTS.is_file():
        fail("BERT weights not found at " + str(BERT_WEIGHTS))
    size = BERT_WEIGHTS.stat().st_size
    if size < MIN_REAL_WEIGHTS_BYTES:
        fail("model.safetensors is only %d bytes - it is a Git LFS pointer, not the real model.\n"
             "Run:  git lfs pull   and try again." % size)
    calibration = json.loads((ROOT / "models/bert/temperature_calibration.json").read_text(encoding="utf-8"))
    expected = str(calibration.get("checkpoint_sha256", "")).lower()
    print("Checking BERT weights fingerprint (about %d MB)..." % (size // 1_000_000))
    actual = sha256_of(BERT_WEIGHTS)
    if expected and actual != expected:
        print("WARNING: BERT weights do not match the calibration file hash. The app will still run, but\n"
              "         calibrated BERT probabilities would be replaced by raw ones.")
    else:
        print("BERT weights match the calibration profile.")


def build_bundle(out_dir):
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    for name in ROOT_FILES:
        shutil.copy2(ROOT / name, out_dir / name)
    for name in WHOLE_DIRS:
        shutil.copytree(ROOT / name, out_dir / name, ignore=IGNORE)
    for name in MODEL_FILES:
        target = out_dir / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ROOT / name, target)
    shutil.copytree(ROOT / BERT_DIR, out_dir / BERT_DIR, ignore=IGNORE)
    (out_dir / "README.md").write_text(SPACE_README, encoding="utf-8")
    total = sum(p.stat().st_size for p in out_dir.rglob("*") if p.is_file())
    print("Bundle ready: %s (%.0f MB)" % (out_dir, total / 1_000_000))


def main():
    parser = argparse.ArgumentParser(description="Deploy PhishGuard AI to a Hugging Face Docker Space.")
    parser.add_argument("--space", help="Space id, e.g. YOUR_USERNAME/phishguard-ai")
    parser.add_argument("--bundle-only", action="store_true", help="Only build the bundle folder; upload nothing.")
    parser.add_argument("--out", default=str(ROOT.parent / "PhishGuardXAI-space-bundle"),
                        help="Where to build the bundle folder.")
    parser.add_argument("--private", action="store_true", help="Create the Space as private.")
    parser.add_argument("--skip-weight-check", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()

    if not args.bundle_only and not args.space:
        fail("Give --space YOUR_USERNAME/phishguard-ai (or use --bundle-only).")

    check_project(args.skip_weight_check)
    out_dir = Path(args.out).resolve()
    build_bundle(out_dir)
    if args.bundle_only:
        print("Bundle-only mode: nothing was uploaded.")
        return

    try:
        from huggingface_hub import HfApi
    except ImportError:
        fail("huggingface_hub is not installed in this Python. Use your project's venv312 Python.")

    token = os.environ.get("HF_TOKEN") or getpass.getpass("Hugging Face access token (input is hidden): ").strip()
    if not token:
        fail("No token provided.")
    api = HfApi(token=token)
    try:
        who = api.whoami()["name"]
    except Exception as err:
        fail("Could not log in with that token (%s). Create a WRITE token at "
             "https://huggingface.co/settings/tokens" % type(err).__name__)
    print("Logged in as: " + who)

    print("Creating/finding the Space: " + args.space)
    api.create_repo(repo_id=args.space, repo_type="space", space_sdk="docker",
                    private=args.private, exist_ok=True)

    if sys.stdin.isatty():
        print("\nOptional secrets (stored privately by Hugging Face; press Enter to skip any):")
        for name in SECRET_NAMES:
            value = getpass.getpass("  %s: " % name).strip()
            if value:
                api.add_space_secret(repo_id=args.space, key=name, value=value)
                print("  saved " + name)

    print("\nUploading (the BERT model is ~437 MB, so this can take several minutes)...")
    api.upload_folder(folder_path=str(out_dir), repo_id=args.space, repo_type="space",
                      commit_message="Deploy PhishGuard AI")
    owner, _, name = args.space.partition("/")
    direct = "https://%s-%s.hf.space" % (owner.lower(), name.lower().replace("_", "-").replace(".", "-"))
    print("\nDone. Hugging Face is now building the Space (first build takes roughly 10-20 minutes).")
    print("  Space page : https://huggingface.co/spaces/" + args.space)
    print("  Live site  : " + direct + "   (once the status shows 'Running')")


if __name__ == "__main__":
    main()
