"""Online and local phishing reputation lookups used by the active scan API."""
import base64
import copy
import os
import ipaddress
import socket
import ssl
import threading
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
from concurrent.futures import ThreadPoolExecutor

import requests
try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv(dotenv_path):
        """Load simple KEY=VALUE entries without requiring python-dotenv."""
        try:
            with open(dotenv_path, "r", encoding="utf-8") as env_file:
                lines = env_file.readlines()
        except OSError:
            return False

        loaded = False
        for raw_line in lines:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, separator, value = line.partition("=")
            key = key.strip()
            if not separator or not key:
                continue
            value = value.strip()
            if len(value) >= 2 and value[0] == value[-1] and value[0] in ("\"", "'"):
                value = value[1:-1]
            os.environ.setdefault(key, value)
            loaded = True
        return loaded

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT_DIR = os.path.dirname(BACKEND_DIR)
OPENPHISH_FEED_PATH = os.path.join(BACKEND_DIR, "data", "openphish_feed.txt")

load_dotenv(os.path.join(PROJECT_DIR, ".env"))
VIRUSTOTAL_API_KEY = os.getenv("VIRUSTOTAL_API_KEY")
PHISHTANK_APP_KEY = os.getenv("PHISHTANK_APP_KEY")

_CACHE_TTL_SECONDS = 600
_CACHE = {}
_CACHE_LOCK = threading.Lock()
_DOMAIN_CACHE = {}
_DOMAIN_CACHE_LOCK = threading.Lock()
_USER_AGENT = "PhishGuardXAI/1.0 (local phishing URL scanner)"
PHISHTANK_USER_AGENT = f"phishtank/{os.getenv('PHISHTANK_USERNAME', 'PhishGuardXAI').strip()}"


def _truthy(value):
    return str(value or "").strip().lower() in {"true", "yes", "y", "1"}


def check_phishtank(url):
    """Look up a URL in PhishTank; an unverified listing is not a confirmed hit."""
    data = {"url": url, "format": "json"}
    if PHISHTANK_APP_KEY:
        data["app_key"] = PHISHTANK_APP_KEY
    try:
        response = requests.post(
            "https://checkurl.phishtank.com/checkurl/",
            data=data,
            headers={"User-Agent": PHISHTANK_USER_AGENT},
            timeout=8,
        )
        if response.status_code != 200:
            return {"available": False, "is_malicious": False,
                    "message": f"PhishTank returned HTTP {response.status_code}"}
        result_data = response.json().get("results", {})
        in_database = _truthy(result_data.get("in_database"))
        verified = _truthy(result_data.get("verified"))
        valid = _truthy(result_data.get("valid"))
        confirmed = in_database and verified and valid
        return {
            "available": True,
            "is_malicious": confirmed,
            "in_database": in_database,
            "verified": verified,
            "valid": valid,
            "phish_id": result_data.get("phish_id"),
            "message": "Verified active phishing listing" if confirmed else
                       ("Listed but not verified/active" if in_database else "No listing found"),
        }
    except (requests.RequestException, ValueError) as exc:
        return {"available": False, "is_malicious": False,
                "message": f"PhishTank lookup failed: {exc}"}


def _utc_day(timestamp):
    try:
        return datetime.fromtimestamp(int(timestamp), timezone.utc).date().isoformat()
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _summarize_vt_report(payload, scope, host=None):
    attrs = payload.get("data", {}).get("attributes", {})
    stats = attrs.get("last_analysis_stats", {}) or {}
    malicious = int(stats.get("malicious", 0) or 0)
    suspicious = int(stats.get("suspicious", 0) or 0)
    harmless = int(stats.get("harmless", 0) or 0)
    undetected = int(stats.get("undetected", 0) or 0)
    confirmed = malicious >= 3
    suspicious_result = not confirmed and (malicious > 0 or suspicious > 0)
    benign_consensus = malicious == 0 and suspicious == 0 and harmless >= 10
    if confirmed:
        message = f"VirusTotal reports multiple malicious detections for this {scope}."
    elif suspicious_result:
        message = f"VirusTotal reports suspicious detections for this {scope}."
    elif benign_consensus:
        message = f"VirusTotal reports at least 10 harmless engines and no malicious or suspicious detections for this {scope}."
    else:
        message = f"VirusTotal {scope} report is inconclusive."

    metadata = {}
    if scope == "domain":
        creation_date = attrs.get("creation_date")
        created_day = _utc_day(creation_date)
        age_days = None
        if creation_date is not None:
            try:
                created = datetime.fromtimestamp(int(creation_date), timezone.utc).date()
                age_days = (datetime.now(timezone.utc).date() - created).days
                if age_days < 0:
                    age_days = None
            except (TypeError, ValueError, OSError, OverflowError):
                age_days = None

        registrar = attrs.get("registrar")
        if created_day and registrar:
            whois_summary = f"Created {created_day}; registrar: {registrar} (VirusTotal record)"
        elif created_day:
            whois_summary = f"Created {created_day}; registrar not listed (VirusTotal record)"
        elif registrar:
            whois_summary = f"Registrar: {registrar} (VirusTotal record)"
        else:
            whois_summary = None

        dns_records = attrs.get("last_dns_records") or []
        dns_types = sorted({
            str(record.get("type", "")).upper()
            for record in dns_records
            if isinstance(record, dict) and record.get("type")
        })
        dns_date = _utc_day(attrs.get("last_dns_records_date"))
        if dns_records:
            type_summary = ", ".join(dns_types) if dns_types else "record types unavailable"
            dns_summary = f"{len(dns_records)} records ({type_summary})"
            if dns_date:
                dns_summary += f"; VirusTotal last saw them {dns_date}"
        else:
            dns_summary = None

        certificate = attrs.get("last_https_certificate") or {}
        validity = certificate.get("validity", {}) if isinstance(certificate, dict) else {}
        expiry = validity.get("not_after") if isinstance(validity, dict) else None
        certificate_date = _utc_day(attrs.get("last_https_certificate_date"))
        if certificate:
            ssl_summary = "Certificate recorded by VirusTotal"
            if expiry:
                ssl_summary += f"; reported expiry {str(expiry)[:10]}"
            if certificate_date:
                ssl_summary += f"; last observed {certificate_date}"
        else:
            ssl_summary = None

        metadata = {
            "domain_age_days": age_days,
            "domain_created_date": created_day,
            "whois_summary": whois_summary,
            "dns_summary": dns_summary,
            "dns_records_date": dns_date,
            "ssl_summary": ssl_summary,
            "ssl_certificate_date": certificate_date,
        }

    return {
        "available": True,
        "is_malicious": confirmed,
        "is_suspicious": suspicious_result,
        "is_benign": benign_consensus if scope == "URL" else False,
        "is_domain_benign": benign_consensus if scope == "domain" else False,
        "scope": scope,
        "host": host,
        "malicious": malicious,
        "suspicious": suspicious,
        "harmless": harmless,
        "undetected": undetected,
        "reputation": attrs.get("reputation"),
        **metadata,
        "message": message,
    }


def _request_vt_report(resource_path, scope, host=None):
    try:
        response = requests.get(
            f"https://www.virustotal.com/api/v3/{resource_path}",
            headers={"x-apikey": VIRUSTOTAL_API_KEY, "User-Agent": _USER_AGENT},
            timeout=10,
        )
        if response.status_code == 404:
            return {
                "available": True,
                "is_malicious": False,
                "is_suspicious": False,
                "is_benign": False,
                "is_domain_benign": False,
                "scope": scope,
                "host": host,
                "message": f"No existing VirusTotal {scope} report",
            }
        if response.status_code != 200:
            return {
                "available": False,
                "is_malicious": False,
                "is_suspicious": False,
                "is_benign": False,
                "is_domain_benign": False,
                "scope": scope,
                "host": host,
                "message": f"VirusTotal returned HTTP {response.status_code}",
            }
        return _summarize_vt_report(response.json(), scope, host)
    except (requests.RequestException, ValueError, TypeError) as exc:
        return {
            "available": False,
            "is_malicious": False,
            "is_suspicious": False,
            "is_benign": False,
            "is_domain_benign": False,
            "scope": scope,
            "host": host,
            "message": f"VirusTotal lookup failed: {exc}",
        }


def _cached_vt_domain_report(host):
    now = time.monotonic()
    with _DOMAIN_CACHE_LOCK:
        cached = _DOMAIN_CACHE.get(host)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])
    report = _request_vt_report(
        f"domains/{quote(host, safe='.-')}", "domain", host
    )
    with _DOMAIN_CACHE_LOCK:
        _DOMAIN_CACHE[host] = (now, report)
    return copy.deepcopy(report)


def check_virustotal(url):
    """Check the exact URL and hostname reports, using cached hostname data."""
    if not VIRUSTOTAL_API_KEY:
        return {"available": False, "is_malicious": False, "is_suspicious": False,
                "is_benign": False, "is_domain_benign": False,
                "message": "VirusTotal API key not configured"}

    clean_url = str(url or "").strip()
    url_id = base64.urlsafe_b64encode(clean_url.encode("utf-8")).decode("ascii").rstrip("=")
    url_report = _request_vt_report(f"urls/{url_id}", "URL")
    if not url_report.get("available"):
        return url_report

    try:
        host = (urlsplit(clean_url).hostname or "").rstrip(".").encode("idna").decode("ascii").lower()
    except (UnicodeError, ValueError):
        host = ""
    if not host:
        return url_report

    # URL reputation and hostname metadata are separate VirusTotal reports.
    # Fetch both so a clean exact-URL hit does not leave age/DNS/TLS/WHOIS blank.
    domain_report = _cached_vt_domain_report(host)
    domain_suspicious = bool(domain_report.get("is_malicious") or domain_report.get("is_suspicious"))
    result = {
        "available": bool(url_report.get("available") or domain_report.get("available")),
        "is_malicious": bool(url_report.get("is_malicious") or domain_report.get("is_malicious")),
        "is_suspicious": bool(url_report.get("is_suspicious") or domain_report.get("is_suspicious")),
        # A clean URL report must not override a suspicious hostname report.
        "is_benign": bool(url_report.get("is_benign") and not domain_suspicious),
        "is_domain_benign": bool(domain_report.get("is_domain_benign")),
        "scope": "URL and hostname",
        "host": host,
        "url_report": url_report,
        "domain_report": domain_report,
    }
    summary = domain_report if (domain_report.get("is_malicious") or domain_report.get("is_suspicious") or domain_report.get("is_domain_benign")) else url_report
    for field in ("malicious", "suspicious", "harmless", "undetected", "reputation"):
        if field in summary:
            result[field] = summary[field]
    if result["is_malicious"]:
        result["message"] = "VirusTotal reports multiple malicious detections for this URL or hostname."
    elif result["is_suspicious"]:
        result["message"] = "VirusTotal reports suspicious detections for this URL or hostname."
    elif result["is_benign"]:
        result["message"] = url_report["message"]
    elif result["is_domain_benign"]:
        result["message"] = f"VirusTotal reports a clean reputation for {host}; the exact URL has no report."
    elif domain_report.get("available"):
        result["message"] = f"No decisive URL or hostname reputation result for {host}."
    else:
        result["message"] = url_report.get("message", "VirusTotal lookup inconclusive")
    return result

def check_openphish(url):
    """Check the locally installed OpenPhish community feed, if present."""
    if not os.path.exists(OPENPHISH_FEED_PATH):
        return {"available": False, "is_malicious": False,
                "message": "OpenPhish feed is not installed"}
    try:
        with open(OPENPHISH_FEED_PATH, "r", encoding="utf-8") as feed:
            feed_urls = {line.strip() for line in feed if line.strip()}
        found = url.strip() in feed_urls
        return {"available": True, "is_malicious": found,
                "message": "URL found in OpenPhish feed" if found else "No exact URL match"}
    except OSError as exc:
        return {"available": False, "is_malicious": False,
                "message": f"OpenPhish feed read failed: {exc}"}


_NETWORK_CACHE = {}
_NETWORK_CACHE_LOCK = threading.Lock()
_REGISTRATION_CACHE = {}
_REGISTRATION_CACHE_LOCK = threading.Lock()


def _get_url_host(url):
    try:
        host = (urlsplit(str(url or "")).hostname or "").rstrip(".")
        return host.encode("idna").decode("ascii").lower() if host else ""
    except (UnicodeError, ValueError):
        return ""


def _check_live_network(host):
    """Check public DNS and verified HTTPS without fetching the page or its content."""
    now = time.monotonic()
    with _NETWORK_CACHE_LOCK:
        cached = _NETWORK_CACHE.get(host)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])

    result = {
        "dns": {"available": False, "summary": "DNS check unavailable"},
        "tls": {"available": False, "summary": "TLS check unavailable"},
    }
    if not host:
        result["dns"]["summary"] = "No valid hostname was supplied"
        result["tls"]["summary"] = "No valid hostname was supplied"
        return result

    try:
        resolved = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except (OSError, socket.gaierror) as exc:
        result["dns"] = {
            "available": False,
            "summary": "No address resolved or DNS lookup failed",
            "error_type": type(exc).__name__,
        }
        result["tls"] = {
            "available": False,
            "summary": "TLS not checked because the hostname did not resolve",
        }
        with _NETWORK_CACHE_LOCK:
            _NETWORK_CACHE[host] = (now, copy.deepcopy(result))
        return result

    public_addresses = {}
    for family, _, _, _, sockaddr in resolved:
        try:
            parsed_address = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        if parsed_address.is_global:
            public_addresses.setdefault(family, set()).add(str(parsed_address))

    ipv4_count = len(public_addresses.get(socket.AF_INET, set()))
    ipv6_count = len(public_addresses.get(socket.AF_INET6, set()))
    if ipv4_count or ipv6_count:
        result["dns"] = {
            "available": True,
            "ipv4_count": ipv4_count,
            "ipv6_count": ipv6_count,
            "summary": f"Live DNS: {ipv4_count} public A and {ipv6_count} public AAAA address(es)",
        }
    else:
        result["dns"] = {
            "available": True,
            "ipv4_count": 0,
            "ipv6_count": 0,
            "summary": "DNS returned no public A/AAAA address; private destinations were not probed",
        }
        result["tls"] = {
            "available": False,
            "summary": "TLS not checked because no public address was resolved",
        }
        with _NETWORK_CACHE_LOCK:
            _NETWORK_CACHE[host] = (now, copy.deepcopy(result))
        return result

    context = ssl.create_default_context()
    addresses = sorted(public_addresses.get(socket.AF_INET, set()))
    addresses += sorted(public_addresses.get(socket.AF_INET6, set()))
    tls_result = None
    for address in addresses[:2]:
        raw_socket = None
        try:
            raw_socket = socket.create_connection((address, 443), timeout=3)
            with context.wrap_socket(raw_socket, server_hostname=host) as secured_socket:
                certificate = secured_socket.getpeercert()
                expiry = certificate.get("notAfter")
                expiry_date = None
                if expiry:
                    expiry_date = datetime.strptime(
                        expiry, "%b %d %H:%M:%S %Y %Z"
                    ).replace(tzinfo=timezone.utc).date().isoformat()
                tls_result = {
                    "available": True,
                    "verified": True,
                    "expiry_date": expiry_date,
                    "summary": (
                        "Live TLS certificate verified"
                        + (f"; expires {expiry_date}" if expiry_date else "")
                    ),
                }
                break
        except ssl.SSLCertVerificationError as exc:
            verification_error = str(
                getattr(exc, "verify_message", None) or exc
            ).strip()[:240]
            issuer_unavailable = any(
                marker in verification_error.lower()
                for marker in (
                    "unable to get local issuer certificate",
                    "unable to get issuer certificate",
                    "unable to verify the first certificate",
                )
            )
            tls_result = {
                "available": True,
                "verified": False,
                "verification_code": getattr(exc, "verify_code", None),
                "verification_error": verification_error,
                "summary": (
                    "TLS chain could not be verified by this local trust store "
                    "(issuer certificate unavailable)"
                    if issuer_unavailable
                    else f"Live TLS certificate failed verification: {verification_error}"
                ),
            }
            break
        except (OSError, ssl.SSLError, ValueError):
            tls_result = {
                "available": False,
                "summary": "Live TLS handshake failed or timed out",
            }
        finally:
            if raw_socket is not None:
                try:
                    raw_socket.close()
                except OSError:
                    pass

    result["tls"] = tls_result or {
        "available": False,
        "summary": "Live TLS connection could not be established",
    }
    with _NETWORK_CACHE_LOCK:
        _NETWORK_CACHE[host] = (now, copy.deepcopy(result))
    return result


def _rdap_date(value):
    if not value:
        return None
    try:
        normalized = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(normalized)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc).date()
    except (TypeError, ValueError, OverflowError):
        return None


def _rdap_registrar(payload):
    for entity in payload.get("entities", []) or []:
        roles = [str(role).lower() for role in (entity.get("roles") or [])]
        if "registrar" not in roles:
            continue
        vcard = entity.get("vcardArray")
        if isinstance(vcard, list) and len(vcard) > 1 and isinstance(vcard[1], list):
            for field in vcard[1]:
                if isinstance(field, list) and len(field) >= 4 and str(field[0]).lower() in {"fn", "org"}:
                    value = field[3]
                    if isinstance(value, list):
                        value = " ".join(str(item) for item in value if item)
                    if value:
                        return str(value)[:120]
    return None


def _check_registration(host):
    """Get public registration metadata via RDAP; never use it to label a URL safe."""
    now = time.monotonic()
    with _REGISTRATION_CACHE_LOCK:
        cached = _REGISTRATION_CACHE.get(host)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])

    unavailable = {
        "data_available": False,
        "domain_age_days": None,
        "created_date": None,
        "summary": "Registration lookup unavailable",
    }
    if not host:
        return unavailable
    try:
        ipaddress.ip_address(host)
        return {
            "data_available": False,
            "domain_age_days": None,
            "created_date": None,
            "summary": "Registration data is not available for an IP address",
        }
    except ValueError:
        pass

    labels = host.split(".")
    candidates = [host]
    # RDAP records are for registered domains; try a small number of parent names
    # for common hosts such as www.example.com without guessing public-suffix rules.
    for offset in range(1, min(3, len(labels) - 1)):
        candidate = ".".join(labels[offset:])
        if candidate not in candidates:
            candidates.append(candidate)

    result = unavailable
    for candidate in candidates:
        try:
            response = requests.get(
                f"https://rdap.org/domain/{quote(candidate, safe='.-')}",
                headers={
                    "Accept": "application/rdap+json, application/json",
                    "User-Agent": _USER_AGENT,
                },
                timeout=(2, 3),
            )
            if response.status_code == 404:
                continue
            if response.status_code != 200:
                result = {
                    **unavailable,
                    "summary": f"RDAP returned HTTP {response.status_code}",
                }
                break
            payload = response.json()
            events = payload.get("events", []) if isinstance(payload, dict) else []
            created = None
            expires = None
            for event in events or []:
                action = str(event.get("eventAction", "")).lower()
                event_date = _rdap_date(event.get("eventDate"))
                if action in {"registration", "registered"} and event_date:
                    created = event_date
                elif action in {"expiration", "expiry"} and event_date:
                    expires = event_date
            age_days = None
            if created:
                age_days = max(0, (datetime.now(timezone.utc).date() - created).days)
            registrar = _rdap_registrar(payload if isinstance(payload, dict) else {})
            details = []
            if created:
                details.append(f"created {created.isoformat()}")
            if expires:
                details.append(f"expires {expires.isoformat()}")
            if registrar:
                details.append(f"registrar: {registrar}")
            summary = (
                f"RDAP record for {candidate}"
                + (f" ({'; '.join(details)})" if details else
                   " (registration date/registrar not published)")
            )
            result = {
                "data_available": True,
                "registered_domain": candidate,
                "domain_age_days": age_days,
                "created_date": created.isoformat() if created else None,
                "expiry_date": expires.isoformat() if expires else None,
                "registrar": registrar,
                "summary": summary,
            }
            break
        except (requests.RequestException, ValueError, TypeError):
            result = {
                **unavailable,
                "summary": "RDAP lookup timed out or returned invalid data",
            }
            break

    with _REGISTRATION_CACHE_LOCK:
        _REGISTRATION_CACHE[host] = (now, copy.deepcopy(result))
        expired = [item for item, (stamp, _) in _REGISTRATION_CACHE.items()
                   if now - stamp >= _CACHE_TTL_SECONDS]
        for item in expired:
            _REGISTRATION_CACHE.pop(item, None)
    return copy.deepcopy(result)


def _lookup_all(url):
    # Run provider and live-network checks concurrently to keep scan latency bounded.
    host = _get_url_host(url)
    with ThreadPoolExecutor(max_workers=5) as pool:
        phishtank = pool.submit(check_phishtank, url)
        virustotal = pool.submit(check_virustotal, url)
        openphish = pool.submit(check_openphish, url)
        network = pool.submit(_check_live_network, host)
        registration = pool.submit(_check_registration, host)
        results = {
            "phishtank": phishtank.result(),
            "virustotal": virustotal.result(),
            "openphish": openphish.result(),
            "network": network.result(),
            "registration": registration.result(),
        }
    sources = [name for name, result in results.items() if result.get("is_malicious")]
    benign = results["virustotal"].get("is_benign", False)
    domain_benign = results["virustotal"].get("is_domain_benign", False)
    available = [name for name, result in results.items() if result.get("available")]
    return {
        "url": url,
        "is_malicious": bool(sources),
        "is_suspicious": results["virustotal"].get("is_suspicious", False),
        "is_benign": bool(benign) and not sources,
        "is_domain_benign": bool(domain_benign) and not sources,
        "sources": sources,
        "available_sources": available,
        **results,
        "message": ("Confirmed phishing match" if sources else
                    "VirusTotal has clean hostname consensus; exact URL is unreported" if domain_benign else
                    "No known match; this is not proof that the URL is safe" if available else
                    "Threat-intelligence lookups unavailable"),
    }


def check_threat_intelligence(url):
    """Return cached provider results for 10 minutes to limit repeated API calls."""
    key = str(url).strip()
    now = time.monotonic()
    with _CACHE_LOCK:
        cached = _CACHE.get(key)
        if cached and now - cached[0] < _CACHE_TTL_SECONDS:
            return copy.deepcopy(cached[1])
    result = _lookup_all(key)
    with _CACHE_LOCK:
        _CACHE[key] = (now, result)
        expired = [item for item, (stamp, _) in _CACHE.items()
                   if now - stamp >= _CACHE_TTL_SECONDS]
        for item in expired:
            _CACHE.pop(item, None)
    return copy.deepcopy(result)
