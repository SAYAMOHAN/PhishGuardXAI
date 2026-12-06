# PhishGuardXAI — project status and validation

**Checked:** 10 November 2026  
**Scope:** Active BERT, URL-GNN, 26-feature LightGBM, risk engine, threat-intelligence configuration, and browser-extension popup.

## Same-sample model check

All models were scored on the same 1,598 URL sample reconstructed from `dataset/phishing_site_urls.csv`. The sample excluded hostnames listed in the BERT training manifest and used a hostname-grouped holdout. It contained 1,090 legitimate and 508 phishing URLs. Positive means phishing; the risk-engine positive class below means a final risk score of at least 30 (Suspicious or higher).

| Component | Accuracy | Precision | Recall | F1 | ROC AUC | Decision threshold |
|---|---:|---:|---:|---:|---:|---:|
| BERT | 93.87% | 96.38% | 83.86% | 89.68% | 97.70% | 0.50 |
| URL-GNN | 78.54% | 73.37% | 50.98% | 60.16% | 81.29% | 0.55 |
| LightGBM, raw | 85.79% | 90.96% | 61.42% | 73.33% | 92.07% | 0.50 |
| LightGBM, after exact-root policy | 85.79% | 90.96% | 61.42% | 73.33% | 92.07% | 0.50 |
| Risk engine, Suspicious-or-higher | 77.72% | 59.29% | 95.47% | 73.15% | 94.80% | risk score 30/100 |

At the current 30/100 cutoff, the risk engine produced 757 true safe classifications, 333 false alarms, 23 missed phishing URLs, and 485 detected phishing URLs. Its high recall comes with many false alarms. Mean model disagreement was 0.1611; 56.45% of sample URLs had MDI above 0.15. This supports showing disagreement as a review signal, not as a phishing probability.

The following sensitivity check applies different final risk-score cutoffs to the same sample. It is for comparison only; the production cutoff was not changed. The 40/100 cutoff had the best test-sample F1, but selecting a cutoff from the test sample would overfit it. Threshold selection belongs on a separate validation set, followed by one untouched test run.

| Risk score cutoff | Accuracy | Precision | Recall | F1 | False alarms | Missed phishing |
|---:|---:|---:|---:|---:|---:|---:|
| 30 | 77.72% | 59.29% | 95.47% | 73.15% | 333 | 23 |
| 40 | 88.86% | 80.11% | 86.42% | 83.14% | 109 | 69 |
| 50 | 87.98% | 89.50% | 70.47% | 78.85% | 42 | 150 |
| 55 | 86.17% | 91.35% | 62.40% | 74.15% | 30 | 191 |
| 80 | 80.04% | 97.49% | 38.19% | 54.88% | 5 | 314 |

The exact-root LightGBM policy did not change scores in this sample because none of its URLs matched an approved root URL. Outside this policy, LightGBM probabilities are the model's own outputs.

## Gmail false-positive correction

Gmail URLs use the exact host `mail.google.com` and commonly have long `/mail/...` paths. The BERT URL-text model and URL-feature GNN do not know that this exact host is Gmail, so those URL patterns can receive high phishing probabilities. The risk engine gives GNN 60% weight, which can push the final score high.

A separate, narrow final-verdict policy now recognizes only `https://mail.google.com` on the default HTTPS port, with no embedded username or password. It does not change any model probability or model artifact. A direct check of `https://mail.google.com/mail/u/0/#inbox` returned BERT 92.9%, GNN 68.2%, LightGBM 46.8%, and actual MDI 0.1884; the final decision was Safe because the exact-host policy applied. A lookalike host remained subject to model scoring and was classified Phishing. HTTP, nonstandard-port, and other Google subdomain URLs did not receive this policy.

## Metric reproducibility note

The current dataset snapshot produces 1,598 BERT test URLs, while the historical `models/bert/evaluation_metrics.json` records 1,604 and has no dataset hash. The fresh current-snapshot metrics are now recorded in `models/bert/evaluation_metrics_current.json` with the dataset SHA-256, checkpoint hashes, split sizes, and test scores. Use that file for the current model. The old 1,604-row result can only be reproduced if its original dataset snapshot is recovered.

The sample is hostname-disjoint from the BERT hosts recorded in its manifest. The GNN and LightGBM training manifests do not provide enough information to prove that every sample hostname was unseen by those models. Treat their results and the ensemble comparison as an informative integration check, not a fully independent final benchmark.

## Threat-intelligence readiness

- VirusTotal: no API key is configured in the project `.env` (and no `.env` file is present).
- OpenPhish: the configured local feed file `backend/data/openphish_feed.txt` is absent.
- PhishTank: a lookup was attempted for a synthetic `example.com` test URL, but the current environment could not resolve the provider host. No provider returned a usable result.
- A miss from a reputation feed is not treated as proof that a site is safe. A confirmed phishing match can raise the final risk decision; a positive benign override requires a strong VirusTotal benign consensus.

As configured and tested here, threat intelligence is not ready to act as a reliable live reputation layer. Provider credentials/feed data and working network access are still needed.

## Browser extension

The extension popup now shows probabilities to two decimal places, so a value such as 0.10% does not round down to 0%. Its fallback explanation reads from the API response. The popup starts in a Scanning state, and failed or malformed API results show Scan unavailable. Missing verdicts never default to Safe. Recognized Google, Bing, Yahoo, DuckDuckGo, and Brave search-results pages now show an informational Search page state instead of a site risk score; opening a result still sends its destination URL to the scan API. JavaScript syntax checks passed, and a simulated extension-background check confirmed Google search pages are not scored while a university URL is scanned. The extension was not loaded in Chrome for a full end-to-end test.

The extension sends the current page URL to the local scan API. The API may also send that URL to configured reputation providers; avoid testing with private URLs or sensitive query strings unless that data sharing is intended.

## Model and code changes in this task

No BERT, GNN, or LightGBM model artifact was modified or retrained. Code changes in this task cover the exact HTTPS Gmail final-verdict policy in `backend/app.py` and `backend/services/risk_engine.py`, plus extension search-page handling and failure/probability display in `extension/background.js`, `extension/content.js`, `extension/popup.html`, and `extension/popup.js`. Gmail's raw model probabilities and measured MDI are preserved. The LightGBM exact-root policy and model artifact remain as they were.

## Remaining work before calling validation complete

1. The current BERT evaluation and exact dataset/checkpoint hashes are now pinned in `models/bert/evaluation_metrics_current.json`. Reproducing the historical 1,604-row result would require recovering that older dataset snapshot.
2. Record train/validation/test domain lists for all three models and produce a shared benchmark with domains excluded from every training set. Recalibrate risk-engine weights/thresholds only on validation data, then report the untouched test results.
3. Configure a VirusTotal key and/or install a regularly refreshed OpenPhish feed, then verify provider lookups on a synthetic URL and a known benign test URL. Never treat an unavailable lookup as a safe result.
4. Load the unpacked extension in Chrome and verify safe, suspicious, phishing, and backend-offline flows, including fractional probability display.