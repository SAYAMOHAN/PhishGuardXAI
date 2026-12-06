from urllib.parse import urlparse
import re
import math

FEATURE_NAMES = [
    "URL_Length",
    "No_of_Dots",
    "No_of_Hyphens",
    "No_of_Digits",
    "Has_HTTPS",
    "No_of_Slashes",
    "No_of_Underscores",
    "No_of_QuestionMarks",
    "No_of_EqualSigns",
    "No_of_At",
    "Has_IP"
]


def extract_features(url):
    """
    Extract the 11 lexical features expected by the
    existing LightGBM model.
    """

    parsed = urlparse(url)

    features = {}

    features["URL_Length"] = len(url)

    features["No_of_Dots"] = url.count(".")

    features["No_of_Hyphens"] = url.count("-")

    features["No_of_Digits"] = sum(char.isdigit() for char in url)

    features["Has_HTTPS"] = 1 if url.lower().startswith("https://") else 0

    features["No_of_Slashes"] = url.count("/")

    features["No_of_Underscores"] = url.count("_")

    features["No_of_QuestionMarks"] = url.count("?")

    features["No_of_EqualSigns"] = url.count("=")

    features["No_of_At"] = url.count("@")

    hostname = parsed.hostname or ""

    # Detect IPv4 address
    ip_pattern = r"^(?:\d{1,3}\.){3}\d{1,3}$"

    features["Has_IP"] = 1 if re.search(r"(\d{1,3}\.){3}\d{1,3}", url) else 0

    return features

SUSPICIOUS_KEYWORDS = [
    "login", "signin", "verify", "verification", "secure",
    "account", "update", "confirm", "banking", "password",
    "credential", "wallet", "paypal", "free", "bonus",
    "recover", "authentication", "authorize"
]

SHORTENING_SERVICES = [
    "bit.ly", "tinyurl.com", "goo.gl", "t.co",
    "ow.ly", "is.gd", "buff.ly", "adf.ly",
    "bit.do", "cutt.ly", "shorturl.at"
]


FEATURE_NAMES_26 = [
    "URL_Length", "No_of_Dots", "No_of_Hyphens", "No_of_Digits",
    "Has_HTTPS", "No_of_Slashes", "No_of_Underscores",
    "No_of_QuestionMarks", "No_of_EqualSigns", "No_of_At", "Has_IP",
    "Domain_Length", "Subdomain_Count", "Path_Length", "Query_Length",
    "Fragment_Length", "Path_Depth", "Digit_Ratio",
    "Special_Character_Count", "Suspicious_Keyword_Count",
    "Shortening_Service", "Punycode_Indicator", "Port_Presence",
    "Double_Slash_Redirect", "WWW_Indicator", "URL_Entropy"
]



def extract_features_26(url):
    """Extract the 26 URL features used by the candidate model."""

    url = str(url).strip()

    # Add scheme consistently for bare domains
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    # Normalize www consistently
    url = re.sub(r'(?i)(https?://)www\.', r'\1', url)

    url_lower = url.lower()


    parsed = urlparse(url if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*://", url)
                      else "http://" + url)

    hostname = parsed.hostname or ""
    path = parsed.path or ""
    query = parsed.query or ""
    fragment = parsed.fragment or ""

    digit_count = sum(char.isdigit() for char in url)
    special_count = sum(not char.isalnum() for char in url)

    frequencies = {}
    for char in url:
        frequencies[char] = frequencies.get(char, 0) + 1

    entropy = 0.0
    if url:
        for count in frequencies.values():
            probability = count / len(url)
            entropy -= probability * math.log2(probability)

    try:
        port_presence = int(parsed.port is not None)
    except ValueError:
        port_presence = 0

    features = {
        "URL_Length": len(url),
        "No_of_Dots": url.count("."),
        "No_of_Hyphens": url.count("-"),
        "No_of_Digits": digit_count,
        "Has_HTTPS": int(url_lower.startswith("https://")),
        "No_of_Slashes": url.count("/"),
        "No_of_Underscores": url.count("_"),
        "No_of_QuestionMarks": url.count("?"),
        "No_of_EqualSigns": url.count("="),
        "No_of_At": url.count("@"),
        "Has_IP": int(bool(re.search(r"(\d{1,3}\.){3}\d{1,3}", url))),
        "Domain_Length": len(hostname),
        "Subdomain_Count": max(0, hostname.count(".") - 1),
        "Path_Length": len(path),
        "Query_Length": len(query),
        "Fragment_Length": len(fragment),
        "Path_Depth": path.count("/"),
        "Digit_Ratio": digit_count / len(url) if url else 0.0,
        "Special_Character_Count": special_count,
        "Suspicious_Keyword_Count": sum(
            keyword in url_lower for keyword in SUSPICIOUS_KEYWORDS
        ),
        "Shortening_Service": int(
            any(service in hostname.lower() for service in SHORTENING_SERVICES)
        ),
        "Punycode_Indicator": int("xn--" in hostname.lower()),
        "Port_Presence": port_presence,
        "Double_Slash_Redirect": int("//" in path),
        "WWW_Indicator": int(hostname.lower().startswith("www.")),
        "URL_Entropy": entropy,
    }

    return features


if __name__ == "__main__":
    test_url = "https://example.com/login?id=123"

    result = extract_features(test_url)

    print("URL:", test_url)
    print("\nExtracted Features:")

    for feature in FEATURE_NAMES:
        print(f"{feature}: {result[feature]}")
