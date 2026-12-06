"""Verify public resource URLs without retaining downloaded document content."""

import argparse
import ipaddress
import json
import re
import socket
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit

import requests

from .build_resource_candidates import normalize_url
from .review_resource_candidates import is_privacy_flagged


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_DIR = ROOT / "resource_candidate_discovery_output"
CANDIDATES_PATH = OUTPUT_DIR / "resource_candidates.json"
DECISIONS_PATH = OUTPUT_DIR / "review_decisions.json"
CATALOG_PATH = ROOT / "resource_catalog_candidate.json"
REPORT_PATH = OUTPUT_DIR / "resource_link_verification_report.md"
RESULTS_PATH = OUTPUT_DIR / "resource_link_verification.json"

REDIRECT_CODES = {301, 302, 303, 307, 308}
LOCAL_HOST_SUFFIXES = (
    ".localhost",
    ".local",
    ".internal",
    ".lan",
    ".home",
    ".test",
    ".invalid",
)
LOGIN_TEXT = re.compile(
    r"sign in to continue|sign in to view|you need access|request access|"
    r"must be signed in|log in to view|permission to access|"
    r"please sign in to access",
    re.I,
)
GOOGLE_LOGIN_MARKUP = re.compile(
    r"accounts\.google\.com/(?:ServiceLogin|signin)|"
    r"name=[\"']identifier[\"']|identifierId|choose an account",
    re.I,
)
LOGIN_PATH = re.compile(r"/(?:login|log-in|signin|sign-in|oauth)(?:/|$)", re.I)
ERROR_TEXT = re.compile(
    r"404\s+(?:not found|error)|page not found|file not found|document not found|"
    r"the requested url was not found|this page isn.t available|"
    r"the file you have requested does not exist",
    re.I,
)
RESTRICTED_TEXT = re.compile(
    r"access denied|you need permission|request access|file is private|"
    r"you don.t have access|permission required",
    re.I,
)
OFFICE_EXTENSIONS = {".doc", ".docx", ".xls", ".xlsx", ".ppt", ".pptx", ".odt", ".ods"}
SENSITIVE_QUERY_KEY = re.compile(
    r"^(?:access[_-]?token|api[_-]?key|auth|authorization|client_secret|"
    r"credential|key|password|resourcekey|secret|sig(?:nature)?|token|"
    r"x-amz-credential|x-amz-security-token|x-amz-signature|"
    r"x-goog-credential|x-goog-signature)$",
    re.I,
)


class UnsafeDestination(ValueError):
    """Raised when a URL resolves to a non-public destination."""


class DestinationResolutionError(OSError):
    """Raised when a hostname cannot be safely resolved."""


def _resolve_public_addresses(host, port):
    host = host.rstrip(".").casefold()
    if not host or host == "localhost" or host.endswith(LOCAL_HOST_SUFFIXES):
        raise UnsafeDestination("Local or internal hostname.")

    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None

    if literal_ip is not None:
        addresses = [literal_ip]
    else:
        try:
            results = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        except OSError as error:
            raise DestinationResolutionError("Hostname resolution failed.") from error
        addresses = []
        for result in results:
            try:
                address = ipaddress.ip_address(result[4][0].split("%", 1)[0])
            except (ValueError, IndexError):
                raise DestinationResolutionError("Hostname returned an invalid address.")
            if address not in addresses:
                addresses.append(address)

    if not addresses:
        raise DestinationResolutionError("Hostname returned no addresses.")
    if any(not address.is_global for address in addresses):
        raise UnsafeDestination("Hostname resolves to a non-public address.")
    return addresses


def _validate_public_url(url, resolver):
    if not isinstance(url, str) or not url.strip():
        raise UnsafeDestination("URL is missing.")
    try:
        parsed = urlsplit(url.strip())
        port = parsed.port
    except ValueError as error:
        raise UnsafeDestination("URL is malformed.") from error
    if parsed.scheme.casefold() not in ("http", "https"):
        raise UnsafeDestination("Only HTTP and HTTPS URLs are allowed.")
    if not parsed.hostname or parsed.username or parsed.password:
        raise UnsafeDestination("URL must have a public hostname and no credentials.")
    if any(SENSITIVE_QUERY_KEY.fullmatch(key) for key, _value in parse_qsl(parsed.query)):
        raise UnsafeDestination("Credential-like query parameters are not allowed.")
    try:
        literal_address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        literal_address = None
    if literal_address is not None and not literal_address.is_global:
        raise UnsafeDestination("IP literal is not publicly routable.")
    addresses = resolver(
        parsed.hostname,
        port or (443 if parsed.scheme.casefold() == "https" else 80),
    )
    if not addresses:
        raise DestinationResolutionError("Hostname returned no addresses.")
    for address_value in addresses:
        try:
            address = (
                address_value
                if isinstance(
                    address_value,
                    (ipaddress.IPv4Address, ipaddress.IPv6Address),
                )
                else ipaddress.ip_address(str(address_value).split("%", 1)[0])
            )
        except ValueError as error:
            raise DestinationResolutionError("Hostname returned an invalid address.") from error
        if not address.is_global:
            raise UnsafeDestination("Hostname resolves to a non-public address.")
    return parsed


def _redact_url(url):
    if not isinstance(url, str):
        return ""
    try:
        parsed = urlsplit(url)
        query = parse_qsl(parsed.query, keep_blank_values=True)
        fragment = parse_qsl(parsed.fragment, keep_blank_values=True)
    except ValueError:
        return "[invalid URL]"
    has_sensitive_query = any(
        SENSITIVE_QUERY_KEY.fullmatch(key) for key, _value in query + fragment
    )
    if not parsed.username and not parsed.password and not has_sensitive_query:
        return url

    host = parsed.hostname or ""
    if ":" in host and not host.startswith("["):
        host = "[{}]".format(host)
    try:
        port = parsed.port
    except ValueError:
        port = None
    netloc = host + (":{}".format(port) if port else "")
    safe_query = [
        (key, "[REDACTED]" if SENSITIVE_QUERY_KEY.fullmatch(key) else value)
        for key, value in query
    ]
    safe_fragment = [
        (key, "[REDACTED]" if SENSITIVE_QUERY_KEY.fullmatch(key) else value)
        for key, value in fragment
    ]
    encoded_query = urlencode(safe_query).replace("%5BREDACTED%5D", "[REDACTED]")
    encoded_fragment = urlencode(safe_fragment).replace("%5BREDACTED%5D", "[REDACTED]")
    if not safe_fragment:
        encoded_fragment = parsed.fragment
    return urlunsplit(
        (parsed.scheme, netloc, parsed.path, encoded_query, encoded_fragment)
    )


def _new_session():
    session = requests.Session()
    session.trust_env = False
    session.headers.clear()
    return session


def _read_sample(response, limit):
    sample = bytearray()
    for chunk in response.iter_content(chunk_size=min(1024, limit)):
        if not chunk:
            continue
        remaining = limit - len(sample)
        sample.extend(chunk[:remaining])
        if len(sample) >= limit:
            break
    return bytes(sample)


def _perform_with_redirects(
    session,
    method,
    initial_url,
    timeout,
    max_bytes,
    max_redirects,
    resolver,
):
    current_url = initial_url
    for redirect_number in range(max_redirects + 1):
        try:
            _validate_public_url(current_url, resolver)
        except UnsafeDestination:
            return {
                "status": None,
                "headers": {},
                "final_url": current_url if redirect_number == 0 else "",
                "sample": b"",
                "error": "public_destination_rejected",
            }
        except DestinationResolutionError:
            return {
                "status": None,
                "headers": {},
                "final_url": current_url if redirect_number == 0 else "",
                "sample": b"",
                "error": "hostname_resolution_failed",
            }

        headers = {
            "User-Agent": "MPS-resource-link-verifier/1.0",
            "Accept": "text/html,application/pdf,application/octet-stream,*/*",
            "Accept-Encoding": "identity",
        }
        if method == "GET":
            headers["Range"] = "bytes=0-{}".format(max_bytes - 1)

        try:
            session.cookies.clear()
            response = session.request(
                method,
                current_url,
                headers=headers,
                timeout=timeout,
                allow_redirects=False,
                stream=True,
            )
        except requests.RequestException:
            return {
                "status": None,
                "headers": {},
                "final_url": current_url if redirect_number == 0 else "",
                "sample": b"",
                "error": "http_request_failed",
            }

        status = response.status_code
        response_headers = dict(response.headers)
        if status in REDIRECT_CODES:
            location = response_headers.get("Location") or response_headers.get("location")
            response.close()
            if not location:
                return {
                    "status": status,
                    "headers": response_headers,
                    "final_url": current_url,
                    "sample": b"",
                    "error": "redirect_without_location",
                }
            if redirect_number >= max_redirects:
                return {
                    "status": status,
                    "headers": response_headers,
                    "final_url": current_url,
                    "sample": b"",
                    "error": "redirect_limit_reached",
                }
            current_url = urljoin(current_url, location)
            continue

        try:
            sample = _read_sample(response, max_bytes) if method == "GET" else b""
        except requests.RequestException:
            return {
                "status": None,
                "headers": {},
                "final_url": current_url,
                "sample": b"",
                "error": "http_request_failed",
            }
        finally:
            response.close()
        return {
            "status": status,
            "headers": response_headers,
            "final_url": current_url,
            "sample": sample,
            "error": "",
        }

    return {
        "status": None,
        "headers": {},
        "final_url": "",
        "sample": b"",
        "error": "redirect_limit_reached",
    }


def _header(probe, name):
    headers = probe.get("headers", {})
    return headers.get(name, headers.get(name.casefold(), ""))


def _host_is_google(url):
    try:
        host = (urlsplit(url).hostname or "").casefold().rstrip(".")
    except ValueError:
        return False
    return host == "google.com" or host.endswith(".google.com") or host == "googleusercontent.com" or host.endswith(".googleusercontent.com")


def _body_text(sample):
    return sample.decode("utf-8", errors="ignore")


def _is_login_page(text, final_url, original_url):
    try:
        path = urlsplit(final_url).path
        host = urlsplit(final_url).hostname or ""
    except ValueError:
        path, host = "", ""
    if host.casefold() in ("accounts.google.com", "login.microsoftonline.com"):
        return True
    if LOGIN_PATH.search(path):
        return True
    if LOGIN_TEXT.search(text):
        return True
    return _host_is_google(original_url) and bool(GOOGLE_LOGIN_MARKUP.search(text))


def _looks_like_error_page(text):
    return bool(ERROR_TEXT.search(text))


def _file_signature_is_valid(sample, content_type, final_url, disposition):
    content_type = content_type.casefold()
    try:
        extension = Path(urlsplit(final_url).path).suffix.casefold()
    except ValueError:
        extension = ""
    if not extension:
        filename = re.search(r'filename\*?=(?:UTF-8\'\')?"?([^";]+)', disposition, re.I)
        if filename:
            extension = Path(filename.group(1).strip('" ')).suffix.casefold()

    if sample.startswith(b"%PDF-"):
        return content_type == "application/pdf" or extension == ".pdf" or "pdf" in content_type
    if sample.startswith(b"PK\x03\x04"):
        return extension in OFFICE_EXTENSIONS or any(
            marker in content_type
            for marker in ("officedocument", "opendocument", "msword", "ms-excel", "ms-powerpoint")
        )
    if sample.startswith(bytes.fromhex("D0CF11E0A1B11AE1")):
        return extension in OFFICE_EXTENSIONS or any(
            marker in content_type for marker in ("msword", "ms-excel", "ms-powerpoint")
        )
    return False


def _classify_probe(probe, original_url):
    status = probe.get("status")
    headers = probe.get("headers", {})
    final_url = probe.get("final_url") or original_url
    content_type = _header(probe, "Content-Type").split(";", 1)[0].strip().casefold()
    text = _body_text(probe.get("sample", b""))

    result = {
        "verification_state": "inconclusive",
        "destination_reachable": None,
        "authentication_or_sharing_may_be_required": None,
        "response_kind": "unknown",
        "http_status": status,
        "content_type": content_type,
        "final_url": final_url,
        "diagnostic_code": probe.get("error", ""),
    }
    if probe.get("error"):
        if probe["error"] in ("public_destination_rejected", "hostname_resolution_failed", "http_request_failed"):
            result["verification_state"] = "request_failed"
            result["destination_reachable"] = False
        return result
    if status in (401, 403):
        result.update(
            verification_state="access_restricted",
            destination_reachable=False,
            authentication_or_sharing_may_be_required=True,
            response_kind="error_page",
        )
        return result
    if status in (404, 410):
        result.update(
            verification_state="not_found",
            destination_reachable=False,
            authentication_or_sharing_may_be_required=False,
            response_kind="error_page",
        )
        return result
    if status not in (200, 206):
        return result

    if _is_login_page(text, final_url, original_url) or RESTRICTED_TEXT.search(text):
        result.update(
            verification_state="access_restricted",
            destination_reachable=False,
            authentication_or_sharing_may_be_required=True,
            response_kind="login_page",
            diagnostic_code="login_or_permission_page_detected",
        )
        return result
    if _looks_like_error_page(text):
        result.update(
            verification_state="not_found",
            destination_reachable=False,
            authentication_or_sharing_may_be_required=None,
            response_kind="error_page",
            diagnostic_code="not_found_page_detected",
        )
        return result

    sample = probe.get("sample", b"")
    disposition = _header(probe, "Content-Disposition")
    if _file_signature_is_valid(sample, content_type, final_url, disposition):
        result.update(
            verification_state="reachable",
            destination_reachable=True,
            authentication_or_sharing_may_be_required=False,
            response_kind="actual_resource",
        )
        return result
    if _host_is_google(original_url) and content_type in (
        "text/html",
        "application/xhtml+xml",
    ):
        result.update(
            destination_reachable=True,
            diagnostic_code="google_viewer_content_not_verified",
        )
        return result
    if content_type in ("text/html", "application/xhtml+xml") or re.search(
        rb"<!doctype\s+html|<html\b|<body\b", sample[:512], re.I
    ):
        if len(sample.strip()) >= 32:
            result.update(
                verification_state="reachable",
                destination_reachable=True,
                authentication_or_sharing_may_be_required=False,
                response_kind="actual_resource",
            )
        return result
    if content_type.startswith("text/") and len(sample.strip()) >= 32:
        result.update(
            verification_state="reachable",
            destination_reachable=True,
            authentication_or_sharing_may_be_required=False,
            response_kind="actual_resource",
        )
    return result


def _base_result(candidate_id, original_url, timestamp):
    return {
        "candidate_id": candidate_id,
        "original_url": original_url,
        "final_url": original_url,
        "http_status": None,
        "content_type": "",
        "destination_reachable": None,
        "authentication_or_sharing_may_be_required": None,
        "response_kind": "unknown",
        "verification_state": "inconclusive",
        "verification_timestamp": timestamp,
        "method_used": "",
        "resource_identity_verified": False,
        "diagnostic_code": "",
    }


def verify_url(
    original_url,
    candidate_id="",
    session=None,
    timeout=10,
    max_bytes=4096,
    max_redirects=5,
    resolver=_resolve_public_addresses,
):
    timestamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    result = _base_result(candidate_id, _redact_url(original_url), timestamp)
    owns_session = session is None
    session = session or _new_session()
    try:
        head_probe = _perform_with_redirects(
            session,
            "HEAD",
            original_url,
            timeout,
            max_bytes,
            max_redirects,
            resolver,
        )
        if head_probe["error"] in (
            "public_destination_rejected",
            "hostname_resolution_failed",
            "redirect_limit_reached",
            "redirect_without_location",
        ):
            result.update(_classify_probe(head_probe, original_url))
            result["original_url"] = _redact_url(original_url)
            result["final_url"] = _redact_url(result.get("final_url"))
            return result

        use_get_from_original = (
            head_probe["error"] == "http_request_failed"
            or head_probe["status"] in (401, 403, 405, 501)
            or (head_probe["status"] is not None and head_probe["status"] >= 500)
        )
        get_start_url = original_url if use_get_from_original else (
            head_probe["final_url"] or original_url
        )
        get_probe = _perform_with_redirects(
            session,
            "GET",
            get_start_url,
            timeout,
            max_bytes,
            max_redirects,
            resolver,
        )
        result.update(_classify_probe(get_probe, original_url))
        result["original_url"] = _redact_url(original_url)
        result["final_url"] = _redact_url(result.get("final_url"))
        result["method_used"] = "GET"
        if get_probe["error"] and head_probe.get("status") is not None:
            result["http_status"] = head_probe["status"]
            result["content_type"] = (
                _header(head_probe, "Content-Type").split(";", 1)[0].strip().casefold()
            )
            result["final_url"] = head_probe.get("final_url") or original_url
            result["final_url"] = _redact_url(result["final_url"])
        return result
    finally:
        if owns_session:
            session.close()


def _catalog_matches(candidate, catalog_resources):
    candidate_id = candidate.get("candidate_id", "")
    candidate_source_url = candidate.get("source_url", "")
    candidate_url = normalize_url(candidate_source_url) if isinstance(candidate_source_url, str) else ""
    matches = []
    for resource in catalog_resources:
        if not isinstance(resource, dict):
            continue
        resource_url = resource.get("url", "")
        normalized_resource_url = normalize_url(resource_url) if isinstance(resource_url, str) else ""
        if resource.get("id") == candidate_id or (
            candidate_url and normalized_resource_url == candidate_url
        ):
            resource_id = resource.get("id")
            if isinstance(resource_id, str) and resource_id not in matches:
                matches.append(resource_id)
    return matches


def load_targets(candidates_document, decisions_document, catalog_document, all_candidates=False):
    if not isinstance(candidates_document, dict) or not isinstance(decisions_document, dict) or not isinstance(catalog_document, dict):
        raise ValueError("Candidate, decision, and catalog inputs must be JSON objects.")
    candidates = candidates_document.get("candidates", [])
    decisions = decisions_document.get("decisions", {})
    catalog_resources = catalog_document.get("resources", [])
    if not isinstance(candidates, list) or not isinstance(decisions, dict):
        raise ValueError("Candidate and review-decision inputs have invalid structures.")
    if not isinstance(catalog_resources, list):
        raise ValueError("Catalog input must contain a resources array.")

    candidate_map = {
        item.get("candidate_id"): item
        for item in candidates
        if isinstance(item, dict) and isinstance(item.get("candidate_id"), str)
    }
    selected = []
    if all_candidates:
        selected = [
            item for item in candidates
            if isinstance(item, dict) and isinstance(item.get("candidate_id"), str)
        ]
    else:
        for candidate_id, decision in decisions.items():
            if isinstance(decision, dict) and decision.get("status") == "approved":
                candidate = candidate_map.get(candidate_id)
                if candidate is None:
                    candidate = {"candidate_id": candidate_id, "source_url": ""}
                selected.append(candidate)

    targets = []
    for candidate in selected:
        targets.append(
            {
                "candidate_id": candidate.get("candidate_id", ""),
                "original_url": candidate.get("source_url", ""),
                "privacy_flagged": is_privacy_flagged(candidate),
                "existing_catalog_matches": _catalog_matches(candidate, catalog_resources),
            }
        )
    return targets


def verify_targets(
    targets,
    session_factory=_new_session,
    timeout=10,
    delay=0.5,
    max_bytes=4096,
    max_redirects=5,
    resolver=_resolve_public_addresses,
    sleep=time.sleep,
):
    results = []
    session = session_factory()
    try:
        for index, target in enumerate(targets):
            if index and delay:
                sleep(delay)
            candidate_id = target.get("candidate_id", "")
            url = target.get("original_url", "")
            if target.get("privacy_flagged"):
                result = _base_result(
                    candidate_id,
                    "",
                    datetime.now(timezone.utc).isoformat(timespec="seconds"),
                )
                result["final_url"] = ""
                result.update(
                    response_kind="not_checked_privacy",
                    diagnostic_code="privacy_flagged_not_checked",
                )
            else:
                result = verify_url(
                    url,
                    candidate_id=candidate_id,
                    session=session,
                    timeout=timeout,
                    max_bytes=max_bytes,
                    max_redirects=max_redirects,
                    resolver=resolver,
                )
            result["existing_catalog_matches"] = target.get("existing_catalog_matches", [])
            results.append(result)
    finally:
        session.close()
    return results


def summarize(results):
    states = {
        state: sum(result.get("verification_state") == state for result in results)
        for state in ("reachable", "access_restricted", "not_found", "inconclusive", "request_failed")
    }
    google_results = [
        result for result in results
        if _host_is_google(result.get("original_url", ""))
        or _host_is_google(result.get("final_url", ""))
    ]
    google_states = {
        state: sum(result.get("verification_state") == state for result in google_results)
        for state in states
    }
    return {
        "total": len(results),
        "states": states,
        "google_hosted_total": len(google_results),
        "google_hosted_states": google_states,
    }


def _markdown_cell(value):
    if value is None:
        return ""
    return str(value).replace("|", "\\|").replace("\n", " ").strip()


def render_report(report):
    summary = report["summary"]
    lines = [
        "# Resource link verification",
        "",
        "URL accessibility preflight only. A reachable result does not verify resource identity, correctness, or suitability.",
        "No response body content is retained or included in this report.",
        "",
        "## Summary",
        "",
        "- Checked: {}".format(summary["total"]),
    ]
    for state, count in summary["states"].items():
        lines.append("- {}: {}".format(state.replace("_", " ").title(), count))
    lines.extend(
        [
            "- Google-hosted destinations: {}".format(summary["google_hosted_total"]),
            "",
            "### Google-hosted result states",
        ]
    )
    for state, count in summary["google_hosted_states"].items():
        lines.append("- {}: {}".format(state.replace("_", " ").title(), count))
    lines.extend(
        [
            "",
            "Google-hosted HTML viewer shells are inconclusive unless a login/permission signal or recognized file signature is observed. A 403 indicates server denial but does not prove authentication is required; automated-request blocking may also cause it.",
            "",
            "## Results",
            "",
            "| Candidate ID | State | HTTP | Type | Reachable | Access may be required | Response | Original URL | Final URL |",
            "|---|---|---:|---|---|---|---|---|---|",
        ]
    )
    for result in report["results"]:
        lines.append(
            "| {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
                _markdown_cell(result.get("candidate_id")),
                _markdown_cell(result.get("verification_state")),
                _markdown_cell(result.get("http_status")),
                _markdown_cell(result.get("content_type")),
                _markdown_cell(result.get("destination_reachable")),
                _markdown_cell(result.get("authentication_or_sharing_may_be_required")),
                _markdown_cell(result.get("response_kind")),
                _markdown_cell(result.get("original_url")),
                _markdown_cell(result.get("final_url")),
            )
        )
    return "\n".join(lines) + "\n"


def _read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise OSError("Unable to read {}: {}".format(path, error)) from error
    except json.JSONDecodeError as error:
        raise ValueError("Invalid JSON in {}: {}".format(path, error)) from error


def _write_outputs(report):
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    RESULTS_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    REPORT_PATH.write_text(render_report(report), encoding="utf-8")


def _arguments():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--all-candidates",
        action="store_true",
        help="Check all candidates instead of approved candidates only.",
    )
    parser.add_argument("--timeout", type=float, default=10, help="Per-request timeout in seconds.")
    parser.add_argument("--delay", type=float, default=0.5, help="Delay between candidate URLs.")
    parser.add_argument("--max-bytes", type=int, default=4096, help="Maximum response sample size.")
    parser.add_argument("--max-redirects", type=int, default=5)
    return parser.parse_args()


def run():
    args = _arguments()
    if args.timeout <= 0 or args.delay < 0 or args.max_bytes <= 0 or args.max_redirects < 0:
        raise ValueError("Timeout and sample size must be positive; delay and redirects cannot be negative.")
    candidates = _read_json(CANDIDATES_PATH)
    decisions = _read_json(DECISIONS_PATH)
    catalog = _read_json(CATALOG_PATH)
    targets = load_targets(candidates, decisions, catalog, all_candidates=args.all_candidates)
    results = verify_targets(
        targets,
        timeout=args.timeout,
        delay=args.delay,
        max_bytes=args.max_bytes,
        max_redirects=args.max_redirects,
    )
    report = {
        "schema_version": "1.0",
        "verification_mode": "all_candidates" if args.all_candidates else "approved_only",
        "generated_at_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "summary": summarize(results),
        "results": results,
    }
    _write_outputs(report)
    print(
        "Checked {total}: {reachable} reachable, {restricted} restricted, "
        "{not_found} not found, {inconclusive} inconclusive, {failed} request failed.".format(
            total=report["summary"]["total"],
            reachable=report["summary"]["states"]["reachable"],
            restricted=report["summary"]["states"]["access_restricted"],
            not_found=report["summary"]["states"]["not_found"],
            inconclusive=report["summary"]["states"]["inconclusive"],
            failed=report["summary"]["states"]["request_failed"],
        )
    )
    print("JSON report: {}".format(RESULTS_PATH))
    print("Markdown summary: {}".format(REPORT_PATH))
    return report


if __name__ == "__main__":
    try:
        run()
    except (OSError, ValueError, requests.RequestException) as error:
        print("Resource URL verification failed: {}".format(error), file=sys.stderr)
        raise SystemExit(1)
