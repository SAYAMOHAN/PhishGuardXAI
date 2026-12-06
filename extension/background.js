// =============================================================================
// PhishGuard AI - Browser Extension Background Service Worker (Manifest v3)
// Real-time tab monitoring and background multi-model API classification
// =============================================================================

// Backend server address. For a deployed site, change ONLY this line to your public URL
// (for example "https://YOUR-USERNAME-phishguard-ai.hf.space"), then reload the extension.
const BACKEND_BASE_URL = "http://127.0.0.1:5000";
const API_BASE_URL = BACKEND_BASE_URL + "/api/scan";
const scanInFlightByTab = new Map();
const scheduledScanByTab = new Map();
const lastSuccessfulScanByTab = new Map();
const CONFLICT_ALERT_COOLDOWN_MS = 30 * 60 * 1000;
const AUTO_SCAN_COOLDOWN_MS = 30 * 1000;
const SPA_SCAN_DEBOUNCE_MS = 350;

// 1. Listen for document loads and SPA route changes.
chrome.tabs.onUpdated.addListener((tabId, changeInfo, tab) => {
    if (changeInfo.status === 'complete' && tab.url && /^https?:\/\//i.test(tab.url)) {
        scheduleAutomaticScan(tabId, tab.url);
    }
});

if (chrome.webNavigation) {
    chrome.webNavigation.onCompleted.addListener((details) => {
        if (details.frameId === 0 && details.url && /^https?:\/\//i.test(details.url)) {
            scheduleAutomaticScan(details.tabId, details.url);
        }
    });

    if (chrome.webNavigation.onHistoryStateUpdated) {
        chrome.webNavigation.onHistoryStateUpdated.addListener((details) => {
            if (details.frameId === 0 && details.url && /^https?:\/\//i.test(details.url)) {
                scheduleAutomaticScan(details.tabId, details.url);
            }
        });
    }
}

chrome.tabs.onRemoved.addListener((tabId) => {
    const timer = scheduledScanByTab.get(tabId);
    if (timer) clearTimeout(timer);
    scheduledScanByTab.delete(tabId);
    scanInFlightByTab.delete(tabId);
    lastSuccessfulScanByTab.delete(tabId);
});

function scheduleAutomaticScan(tabId, url) {
    if (shouldSkipUrl(url)) return;
    const previousTimer = scheduledScanByTab.get(tabId);
    if (previousTimer) clearTimeout(previousTimer);
    const timer = setTimeout(() => {
        scheduledScanByTab.delete(tabId);
        analyzeTabUrl(tabId, url);
    }, SPA_SCAN_DEBOUNCE_MS);
    scheduledScanByTab.set(tabId, timer);
}

function setScanUnavailable(tabId, url, message) {
    chrome.storage.local.set({
        [url]: { url, scan_status: "unavailable", scan_error: message }
    });
    chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#64748B" });
    chrome.action.setBadgeText({ tabId: tabId, text: "?" });
}

function setBadgeForDecision(tabId, data) {
    const decision = String(data.decision || data.verdict || "SAFE").toUpperCase().replace(/[\s-]+/g, "_");
    if (decision === "PHISHING" || decision === "HIGH_RISK") {
        chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#FF4B4B" });
        chrome.action.setBadgeText({ tabId: tabId, text: "⚠️" });
    } else if (decision === "SUSPICIOUS") {
        chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#FBBF24" });
        chrome.action.setBadgeText({ tabId: tabId, text: "!" });
    } else {
        chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#00E699" });
        chrome.action.setBadgeText({ tabId: tabId, text: "✓" });
    }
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

function shouldSkipUrl(url) {
    return url.startsWith(BACKEND_BASE_URL) ||
           url.includes("127.0.0.1") || 
           url.includes("localhost") || 
           url.startsWith("chrome://") || 
           url.startsWith("chrome-extension://") ||
           url.startsWith("edge://") ||
           url.startsWith("about:");
}

async function analyzeTabUrl(tabId, url) {
    if (isSearchResultsPage(url)) {
        chrome.storage.local.set({ [url]: { url, scan_status: "search_results" } });
        chrome.action.setBadgeBackgroundColor({ tabId: tabId, color: "#0EA5E9" });
        chrome.action.setBadgeText({ tabId: tabId, text: "S" });
        return;
    }
    if (scanInFlightByTab.get(tabId) === url) return;
    const previousScan = lastSuccessfulScanByTab.get(tabId);
    if (previousScan && previousScan.url === url && Date.now() - previousScan.at < AUTO_SCAN_COOLDOWN_MS) return;
    scanInFlightByTab.set(tabId, url);
    setScanUnavailable(tabId, url, "Scan in progress");
    try {
        const response = await fetch(`${API_BASE_URL}?url=${encodeURIComponent(url)}&source=Extension`);
        if (!response.ok) throw new Error(`Scan endpoint returned HTTP ${response.status}`);

        const data = await response.json();
        if (!data || typeof data !== "object" || (!data.decision && !data.verdict)) {
            setScanUnavailable(tabId, url, "Backend did not return a verdict");
            return;
        }

        // Ignore a delayed result if the user already navigated to another URL.
        const currentTab = await chrome.tabs.get(tabId).catch(() => null);
        if (!currentTab || currentTab.url !== url) return;

        // Save scan result in Chrome storage mapped by tab URL.
        chrome.storage.local.set({ [url]: data });
        lastSuccessfulScanByTab.set(tabId, { url, at: Date.now() });

        // Update Extension Badge on Toolbar Icon
        setBadgeForDecision(tabId, data);

        // Keep one mixed-signal banner per site for this browser session. The toolbar badge
        // still updates for every URL; confirmed phishing alerts are never suppressed.
        if (await shouldShowMixedSignalBanner(tabId, data)) {
            sendVerdictToTab(tabId, data);
        }

    } catch (err) {
        setScanUnavailable(tabId, url, "Could not reach the local scan service");
        console.log("[PhishGuard Background Error]", err);
    } finally {
        if (scanInFlightByTab.get(tabId) === url) scanInFlightByTab.delete(tabId);
    }
}

async function shouldShowMixedSignalBanner(tabId, data) {
    if (data.decision_source !== "model_reputation_conflict") return true;
    try {
        const host = new URL(data.url).hostname.toLowerCase();
        const key = `phishguardMixedSignal:${tabId}:${host}`;
        const now = Date.now();
        const stored = await chrome.storage.session.get(key);
        const previous = Number(stored[key] || 0);
        if (previous && now - previous < CONFLICT_ALERT_COOLDOWN_MS) return false;
        await chrome.storage.session.set({ [key]: now });
    } catch (_) {
        // If session storage is unavailable, show the warning rather than hiding it.
    }
    return true;
}

function sendVerdictToTab(tabId, data) {
    chrome.tabs.sendMessage(tabId, {
        action: "PHISHGUARD_VERDICT_POPUP",
        data: data
    }).catch(() => {
        // Content script may not be injected yet. Dynamically inject and retry.
        if (chrome.scripting) {
            chrome.scripting.executeScript({
                target: { tabId: tabId },
                files: ["content.js"]
            }).then(() => {
                setTimeout(() => {
                    chrome.tabs.sendMessage(tabId, {
                        action: "PHISHGUARD_VERDICT_POPUP",
                        data: data
                    }).catch(e => console.log("[PhishGuard Inject Error]", e));
                }, 100);
            }).catch(e => console.log("[PhishGuard Scripting Error]", e));
        }
    });
}

// 3. Handle popup toolbar menu queries
chrome.runtime.onMessage.addListener((request, sender, sendResponse) => {
    if (request.action === "DISPLAY_VERDICT_ON_TAB" && Number.isInteger(request.tabId) && request.data) {
        setBadgeForDecision(request.tabId, request.data);
        sendVerdictToTab(request.tabId, request.data);
        return;
    }

    if (request.action === "GET_CURRENT_TAB_STATUS") {
        chrome.tabs.query({ active: true, currentWindow: true }, (tabs) => {
            if (tabs && tabs[0] && tabs[0].url) {
                const url = tabs[0].url;
                chrome.storage.local.get([url], (res) => {
                    sendResponse({ data: res[url] || null, url: url, tabId: tabs[0].id });
                });
            } else {
                sendResponse({ data: null, url: "" });
            }
        });
        return true; // Async response
    }
});
