# PhishGuard AI - Hugging Face Docker Space (also works for any Docker host).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# libgomp1 is required by LightGBM.
RUN apt-get update \
    && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*

# Hugging Face Spaces run the container as user id 1000.
RUN useradd -m -u 1000 user
WORKDIR /app

COPY requirements.txt .

# Prefer the much smaller CPU-only PyTorch build; fall back to the normal PyPI build if unavailable.
RUN pip install torch==2.15.0 --index-url https://download.pytorch.org/whl/cpu \
    || pip install torch==2.15.0
RUN pip install -r requirements.txt

# --chown makes /app/backend writable so the SQLite scan_history.db can be created.
COPY --chown=user:user . /app
USER user

EXPOSE 7860

# One worker keeps memory low (BERT + GNN + SHAP are loaded once); threads handle concurrent requests.
CMD ["gunicorn", "--bind", "0.0.0.0:7860", "--workers", "1", "--threads", "4", "--timeout", "180", "backend.app:app"]
