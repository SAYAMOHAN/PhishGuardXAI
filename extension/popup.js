// PhishGuard AI Extension Toolbar Popup Logic

// Backend server address. For a deployed site, change ONLY this line to your public URL
// (keep it identical to BACKEND_BASE_URL in background.js), then reload the extension.
const BACKEND_BASE_URL = "http://127.0.0.1:5000";

document.addEventListener("DOMContentLoaded", () => {
    const currentUrlEl = document.getElementById("current-url");
    const verdictCard = document.getElementById("verdict-card");
    const verdictBadge = document.getElementById("verdict-badge");
    const verdictTitle = document.getElementById("verdict-title");
    const verdictSub = document.getElementById("verdict-sub");
    
    const scoreBert = document.getElementById("score-bert");
    const scoreBertName = document.getElementById("score-name-bert");
    const scoreGnn = document.getElementById("score-gnn");
    const scoreLgb = document.getElementById("score-lgb");
    
    const riskScoreVal = document.getElementById("risk-score-val");
    const riskBarFill = document.getElementById("risk-bar-fill");
    const mdiVal = document.getElementById("mdi-val");

    const btnRecheck = document.getElementById("btn-recheck");
    const btnDashboard = document.getElementById("btn-dashboard");

    // Request active tab status from background service worker
    loadTabStatus();

    btnRecheck.addEventListener("click", () => {
        verdictTitle.textContent = "Scanning URL...";
        verdictSub.textContent = "Querying BERT + GNN + LightGBM models";
        loadTabStatus(true);
    });

    btnDashboard.addEventListener("click", () => {
        chrome.tabs.create({ url: BACKEND_BASE_URL });
    });

    function loadTabStatus(forceRescan = false) {
        chrome.runtime.sendMessage({ action: "GET_CURRENT_TAB_STATUS" }, (response) => {
            if (!response || !response.url) {
                currentUrlEl.textContent = "No active URL target";
                showScanUnavailable("Open an http(s) website to scan it.");
                return;
            }

            const currentUrl = response.url;
            currentUrlEl.textContent = currentUrl;

            if (isSearchResultsPage(currentUrl)) {
                chrome.storage.local.set({ [currentUrl]: { url: currentUrl, scan_status: "search_results" } });
                showSearchResultsNotice();
                return;
            }

            if (response.data && !forceRescan && hasFreshScan(response.data)) {
                renderVerdict(response.data);
            } else {
                // Fetch directly from backend API
                fetch(`${BACKEND_BASE_URL}/api/scan?url=${encodeURIComponent(currentUrl)}&source=Extension`)
                    .then(res => {
                        if (!res.ok) throw new Error(`Scan endpoint returned HTTP ${res.status}`);
                        return res.json();
                    })
                    .then(data => {
                        if (!data || typeof data !== "object" || (!data.decision && !data.verdict)) {
                            throw new Error("Backend did not return a verdict");
                        }
                        chrome.storage.local.set({ [currentUrl]: data });
                        renderVerdict(data);
                        if (Number.isInteger(response.tabId)) {
                            chrome.runtime.sendMessage({
                                action: "DISPLAY_VERDICT_ON_TAB",
                                tabId: response.tabId,
                                data: data
                            }).catch(() => {});
                        }
                    })
                    .catch(err => {
                        showScanUnavailable("Could not get a valid result. Check that the Flask backend is running, then rescan.");
                    });
            }
        });
    }

    function isSearchResultsPage(url) {
        try {
            const parsed = new URL(url);
            const host = parsed.hostname.toLowerCase();
            const path = parsed.pathname.toLowerCase();
            const hasQuery = (name) => parsed.searchParams.has(name);
            return (
                (["google.com", "www.google.com", "google.co.in", "www.google.co.in"].includes(host) && path === "/search" && hasQuery("q")) ||
                (["bing.com", "www.bing.com"].includes(host) && path === "/search" && hasQuery("q")) ||
                (host === "search.yahoo.com" && path === "/search" && hasQuery("p")) ||
                (["duckduckgo.com", "www.duckduckgo.com"].includes(host) && hasQuery("q")) ||
                (host === "search.brave.com" && path === "/search" && hasQuery("q"))
            );
        } catch (_) {
            return false;
        }
    }

    function hasFreshScan(data) {
        const rawTimestamp = String(data && data.scanned_at || "").trim();
        const parsedTimestamp = Date.parse(rawTimestamp.replace(" ", "T"));
        const ageMs = Date.now() - parsedTimestamp;
        return Number.isFinite(parsedTimestamp) && ageMs >= 0 && ageMs < 5 * 60 * 1000;
    }

    function showSearchResultsNotice() {
        verdictCard.className = "verdict-card";
        verdictBadge.textContent = "🔎 SEARCH PAGE";
        verdictTitle.textContent = "Search results are not checked";
        verdictSub.textContent = "Open a result to scan that site's actual address. Links on this page have not been checked.";
        scoreBert.textContent = "Not scanned";
        scoreGnn.textContent = "Not scanned";
        scoreLgb.textContent = "Not scanned";
        riskScoreVal.textContent = "-- / 100";
        riskBarFill.style.width = "0%";
        mdiVal.textContent = "--";
    }

    function showScanUnavailable(message) {
        verdictCard.className = "verdict-card";
        verdictBadge.textContent = "⚠️ SCAN UNAVAILABLE";
        verdictTitle.textContent = "No verdict received";
        verdictSub.textContent = message;
        scoreBert.textContent = "Unavailable";
        scoreGnn.textContent = "Unavailable";
        scoreLgb.textContent = "Unavailable";
        riskScoreVal.textContent = "-- / 100";
        riskBarFill.style.width = "0%";
        mdiVal.textContent = "--";
    }

    function renderVerdict(data) {
        if (data && data.scan_status === "search_results") {
            showSearchResultsNotice();
            return;
        }
        const probabilities = data && [data.bert_probability, data.gnn_probability, data.lightgbm_probability];
        const validProbabilities = Array.isArray(probabilities) && probabilities.every(
            value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1
        );
        if (!data || typeof data !== "object" || (!data.decision && !data.verdict) || !validProbabilities || !Number.isFinite(data.risk_score)) {
            showScanUnavailable(data && data.scan_error ? data.scan_error : "Backend did not return all three model scores. Rescan this page.");
            return;
        }
        let rawDecision = data.decision || data.verdict;
        let level = "SAFE";
        if (typeof rawDecision === 'string') {
            level = rawDecision;
        } else if (rawDecision && rawDecision.level) {
            level = rawDecision.level;
        }
        level = level.replace(/_/g, ' ').toUpperCase();

        const score = typeof data.risk_score === 'number' ? data.risk_score : (typeof rawDecision === 'object' && rawDecision.risk_score ? rawDecision.risk_score : 0);
        const colorClass = level.replace(/\s+/g, '-').toLowerCase();

        verdictCard.className = `verdict-card ${colorClass}`;
        
        const badgeIcon = level === "PHISHING" ? "⛔" : level === "HIGH RISK" ? "🚨" : level === "SUSPICIOUS" ? "⚠️" : "🛡️";
        verdictBadge.textContent = `${badgeIcon} ${level}`;
        verdictTitle.textContent = typeof rawDecision === 'object' && rawDecision.title ? rawDecision.title : `${level} Web Domain`;
        verdictSub.textContent = (data.adaptive_risk_assessment && data.adaptive_risk_assessment.risk_level_explanation) || data.recommendation || "Evaluation complete.";

        const formatProbability = (probability) => {
            if (typeof probability !== "number" || !Number.isFinite(probability)) return "Unavailable";
            return `${(probability * 100).toFixed(2)}%`;
        };
        scoreBert.textContent = formatProbability(data.bert_probability);
        if (scoreBertName) scoreBertName.textContent = data.bert_probability_calibrated ? "BERT (calibrated)" : "BERT";
        scoreGnn.textContent = formatProbability(data.gnn_probability);
        scoreLgb.textContent = formatProbability(data.lightgbm_probability);

        riskScoreVal.textContent = `${score.toFixed(1)} / 100`;
        riskBarFill.style.width = `${Math.min(100, Math.max(5, score))}%`;
        
        mdiVal.textContent = Number.isFinite(data.model_disagreement) ? data.model_disagreement.toFixed(3) : "--";
    }
});
