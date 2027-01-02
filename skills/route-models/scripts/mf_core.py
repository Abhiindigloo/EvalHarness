"""Model Finder core: provider clients, deterministic checks, cost math.

Standard library only (Python 3.9+), so nothing extra is installed.
Security properties:
  * API keys are read from environment variables named in the config; a key
    value is never accepted from the config, printed, or written to disk.
  * Remote endpoints must use HTTPS; plain HTTP is allowed only for loopback
    hosts (local runtimes such as Ollama or vLLM).
  * HTTP redirects are refused so credentials cannot be forwarded elsewhere.
  * Response bodies, regex patterns, and inputs are size-capped.

This file is intentionally duplicated in skills/route-models/scripts/ so each
skill works when installed on its own. the test suite fails if the two
copies drift apart (see tests/test_all.py).
"""
from __future__ import annotations

import datetime
import functools
import hashlib
import http.client
import ipaddress
import json
import math
import os
import re
import statistics
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

PROVIDERS = ("anthropic", "openai", "gemini", "openai_compatible")
DEFAULT_BASE_URLS = {
    "anthropic": "https://api.anthropic.com",
    "openai": "https://api.openai.com",
    "gemini": "https://generativelanguage.googleapis.com",
}
ANTHROPIC_VERSION = "2023-06-01"
CHECK_TYPES = ("contains", "not_contains", "exact", "regex", "json_keys", "max_chars")

MAX_RESPONSE_BYTES = 10 * 1024 * 1024
MAX_PATTERN_CHARS = 500
MAX_REGEX_SUBJECT_CHARS = 100_000
MAX_OUTPUT_TOKENS = 64_000
MAX_RETRIES = 2
MIN_REDACTED_KEY_CHARS = 16  # shorter ones are dummies for local servers ("ollama", "x"), and may be words in an answer
MAX_RETRY_WAIT_S = 30.0

_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_MODEL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}$")
_ENV_RE = re.compile(r"^[A-Z_][A-Z0-9_]{0,127}$")


class ConfigError(ValueError):
    """Raised for invalid configuration. Messages never include secrets."""


RATE_LIMITED = "rate_limited"


class ModelCallError(RuntimeError):
    """Raised when a provider call fails after retries. `kind` is "rate_limited" when the provider still
    answered HTTP 429 after the retries (a quota or throughput limit, not a quality result), else "error"."""

    def __init__(self, message: str, kind: str = "error") -> None:
        super().__init__(message)
        self.kind = kind


def is_rate_limited(record: Dict[str, Any]) -> bool:
    """True for an attempt that ended on HTTP 429: its quality was never measured."""
    return record.get("error_kind") == RATE_LIMITED


# --------------------------------------------------------------------------
# Data types
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Price:
    """USD per million tokens, from a verified official source."""

    input: float
    output: float
    cached_input: Optional[float] = None
    source: str = ""
    checked: str = ""


@dataclass(frozen=True)
class Candidate:
    id: str
    provider: str
    model: str
    api_key_env: Optional[str]
    base_url: str
    price: Optional[Price]
    lifecycle: Optional[Dict[str, str]] = None

    def public_dict(self) -> Dict[str, Any]:
        """Serializable view. Contains env var *names* only, never values."""
        return {
            "id": self.id,
            "provider": self.provider,
            "model": self.model,
            "api_key_env": self.api_key_env,
            "base_url": self.base_url,
            "price_per_million": None
            if self.price is None
            else {
                "input": self.price.input,
                "output": self.price.output,
                "cached_input": self.price.cached_input,
                "source": self.price.source,
                "checked": self.price.checked,
            },
            "lifecycle": self.lifecycle,
        }


@dataclass(frozen=True)
class Settings:
    max_output_tokens: int
    timeout_s: float = 60.0
    temperature: Optional[float] = None
    system: Optional[str] = None


@dataclass
class Usage:
    uncached_input: Optional[int] = None
    cached_input: int = 0
    output: Optional[int] = None

    @property
    def known(self) -> bool:
        return self.uncached_input is not None and self.output is not None


@dataclass
class CallResult:
    text: str
    usage: Usage
    latency_ms: float
    retries: int = 0
    raw_finish: Optional[str] = None
    notes: List[str] = field(default_factory=list)


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------
def _is_loopback(host: str) -> bool:
    if host in ("localhost",):
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def validate_base_url(url: str) -> str:
    if not isinstance(url, str) or len(url) > 300:
        raise ConfigError("base_url must be a string under 300 characters.")
    parts = urllib.parse.urlsplit(url)
    if parts.username or parts.password:
        raise ConfigError("base_url must not contain credentials.")
    host = parts.hostname or ""
    if not host:
        raise ConfigError("base_url has no host. Write it as https://host/path.")
    if parts.scheme == "https":
        pass
    elif parts.scheme == "http" and _is_loopback(host):
        pass
    else:
        raise ConfigError("base_url must use https (http is allowed only for localhost/loopback).")
    if parts.query or parts.fragment:
        raise ConfigError("base_url must not include a query string or fragment.")
    base = url.rstrip("/")
    # Every provider adapter appends its own version path (/v1/..., /v1beta/...), so a base URL written
    # in the common ".../v1" form would call ".../v1/v1/..." and return 404 on every request.
    # Repeated until none is left, so validating an already-stored base_url again (routing re-reads the
    # one saved in results.json) can never give a different endpoint from the one that was evaluated.
    stripped = True
    while stripped:
        stripped = False
        for suffix in ("/v1beta", "/v1"):
            if base.lower().endswith(suffix):
                base = base[: -len(suffix)].rstrip("/")
                stripped = True
                break
    if not urllib.parse.urlsplit(base).hostname:
        raise ConfigError("base_url has no host. Write it as https://host/path.")
    return base


def number_in_range(value: Any, name: str, lo: float, hi: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ConfigError(f"{name} must be a finite number.")
    if not lo <= value <= hi:
        raise ConfigError(f"{name} must be between {lo} and {hi}.")
    return float(value)


def validate_price(raw: Any, where: str) -> Optional[Price]:
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: price_per_million must be an object or null.")
    cached = raw.get("cached_input")
    price = Price(
        input=number_in_range(raw.get("input"), f"{where}: price input", 0, 10_000),
        output=number_in_range(raw.get("output"), f"{where}: price output", 0, 10_000),
        cached_input=None if cached is None else number_in_range(cached, f"{where}: price cached_input", 0, 10_000),
        source=str(raw.get("source", ""))[:500],
        checked=str(raw.get("checked", ""))[:40],
    )
    if not price.source or not price.checked:
        raise ConfigError(
            f"{where}: price needs 'source' (official URL) and 'checked' (date). "
            "Use null if the price is not verified."
        )
    return price


def parse_iso_date(value: Any, where: str) -> datetime.date:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        raise ConfigError(f"{where} must be a date written YYYY-MM-DD.")
    try:
        return datetime.date.fromisoformat(value)
    except ValueError:
        raise ConfigError(f"{where}: {value!r} is not a real calendar date.") from None


def validate_lifecycle(raw: Any, where: str) -> Optional[Dict[str, str]]:
    """Retirement date of the model on this route, from the provider's official deprecations page:
    {"retires_on": "YYYY-MM-DD", "source": <official URL>, "checked": "YYYY-MM-DD"}. null = not verified.
    "retires_on": null (the key must be present) records that the page was checked on `checked` and announces
    no retirement date for this route."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ConfigError(f"{where}: lifecycle must be an object or null.")
    unknown = sorted(set(raw) - {"retires_on", "source", "checked"})
    if unknown:
        raise ConfigError(f"{where}: unknown lifecycle field(s) {unknown}.")
    if "retires_on" not in raw:
        raise ConfigError(f"{where}: lifecycle needs 'retires_on': a YYYY-MM-DD date, or null if the official "
                          "page was checked and announces no retirement date.")
    retires = None if raw["retires_on"] is None else parse_iso_date(raw["retires_on"], f"{where}: lifecycle.retires_on")
    checked = parse_iso_date(raw.get("checked"), f"{where}: lifecycle.checked")
    source = raw.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ConfigError(f"{where}: lifecycle needs 'source' (official deprecations URL) as a non-empty string. "
                          "Use lifecycle: null if not verified.")
    source = source.strip()
    if len(source) > 500:  # cutting it would record a page that does not exist
        raise ConfigError(f"{where}: lifecycle.source is longer than 500 characters.")
    try:
        page = urllib.parse.urlsplit(source)
        is_page = page.scheme in ("http", "https") and bool(page.hostname) and not re.search(r"\s", source)
    except ValueError:
        is_page = False
    if not is_page:
        raise ConfigError(f"{where}: lifecycle.source must be the web address of the page that was checked (https://...). "
                          "Use lifecycle: null if not verified.")
    return {"retires_on": retires.isoformat() if retires else None, "source": source,
            "checked": checked.isoformat()}


def validate_candidate(raw: Any, index: int) -> Candidate:
    where = f"candidates[{index}]"
    if not isinstance(raw, dict):
        raise ConfigError(f"{where} must be an object.")
    forbidden = {"api_key", "key", "token", "secret", "authorization"} & {k.lower() for k in raw}
    if forbidden:
        raise ConfigError(
            f"{where}: remove {sorted(forbidden)}. Put the key in an environment variable "
            "and reference it with 'api_key_env'."
        )
    cid = raw.get("id")
    if not isinstance(cid, str) or not _ID_RE.match(cid):
        raise ConfigError(f"{where}: 'id' must be 1-64 chars of letters, digits, '.', '_' or '-'.")
    provider = raw.get("provider")
    if provider not in PROVIDERS:
        raise ConfigError(f"{where}: 'provider' must be one of {', '.join(PROVIDERS)}.")
    model = raw.get("model")
    if not isinstance(model, str) or not _MODEL_RE.match(model):
        raise ConfigError(f"{where}: 'model' must be the exact provider model ID (no spaces).")
    env = raw.get("api_key_env")
    if env is not None and (not isinstance(env, str) or not _ENV_RE.match(env)):
        raise ConfigError(f"{where}: 'api_key_env' must be an UPPER_SNAKE environment variable name.")
    if env is None and provider != "openai_compatible":
        raise ConfigError(f"{where}: 'api_key_env' is required for provider {provider}.")
    base = raw.get("base_url")
    if base is None:
        if provider == "openai_compatible":
            raise ConfigError(f"{where}: 'base_url' is required for openai_compatible.")
        base = DEFAULT_BASE_URLS[provider]
    base = validate_base_url(base)
    return Candidate(cid, provider, model, env, base, validate_price(raw.get("price_per_million"), where),
                     validate_lifecycle(raw.get("lifecycle"), where))


def validate_settings(raw: Any) -> Settings:
    if not isinstance(raw, dict):
        raise ConfigError("'settings' must be an object.")
    max_out = raw.get("max_output_tokens")
    if isinstance(max_out, bool) or not isinstance(max_out, int) or not 1 <= max_out <= MAX_OUTPUT_TOKENS:
        raise ConfigError(f"settings.max_output_tokens must be an integer 1-{MAX_OUTPUT_TOKENS}.")
    temp = raw.get("temperature")
    system = raw.get("system")
    if system is not None and (not isinstance(system, str) or len(system) > 50_000):
        raise ConfigError("settings.system must be a string under 50,000 characters.")
    return Settings(
        max_output_tokens=max_out,
        timeout_s=number_in_range(raw.get("timeout_s", 60), "settings.timeout_s", 1, 600),
        temperature=None if temp is None else number_in_range(temp, "settings.temperature", 0, 2),
        system=system,
    )



REGEX_PROBE_TIMEOUT_S = 3.0

try:  # the regex parser moved in Python 3.11; importing the old name there only adds a warning
    import re._constants as _sre_c  # type: ignore[import-not-found]
    import re._parser as _sre_parse  # type: ignore[import-not-found]
except ImportError:  # Python 3.9-3.10
    import sre_constants as _sre_c  # type: ignore[no-redef]
    import sre_parse as _sre_parse  # type: ignore[no-redef]

_REPEAT_OPS = {_sre_c.MAX_REPEAT, _sre_c.MIN_REPEAT} | ({_sre_c.POSSESSIVE_REPEAT}
                                                         if hasattr(_sre_c, "POSSESSIVE_REPEAT") else set())
_NESTED_PARTS = {_sre_c.BRANCH, _sre_c.ASSERT, _sre_c.ASSERT_NOT, _sre_c.GROUPREF, _sre_c.GROUPREF_EXISTS} \
    | _REPEAT_OPS


def _children(op: Any, av: Any) -> List[Any]:
    """The sub-patterns directly inside one parsed node."""
    if op in _REPEAT_OPS:
        return [av[2]]
    if op is _sre_c.SUBPATTERN or op in (_sre_c.ASSERT, _sre_c.ASSERT_NOT):
        return [av[-1]]
    if op is _sre_c.BRANCH:
        return list(av[1])
    if op is _sre_c.GROUPREF_EXISTS:
        return [p for p in av[1:] if p is not None]
    if op is getattr(_sre_c, "ATOMIC_GROUP", None):
        return [av]
    return []


def _has_part(items: Any, ops: Any) -> bool:
    return any(op in ops or any(_has_part(child, ops) for child in _children(op, av)) for op, av in items)


def _repeats_a_complex_part(items: Any) -> bool:
    """True if some repeat wraps another repeat, an alternation, a lookaround or a backreference.

    Only such patterns can backtrack exponentially: (a+)+, (a|aa)*, (?:(?=a)|(?=a)){100}. A pattern without
    one, such as ^INV-\\d+$ or "category":\\s*"(billing|refund)", matches in time bounded by the reply's length."""
    for op, av in items:
        if op in _REPEAT_OPS and av[1] > 1 and _has_part(av[2], _NESTED_PARTS):
            return True
        if any(_repeats_a_complex_part(child) for child in _children(op, av)):
            return True
    return False


# Runs in a separate Python process, so a pathological pattern can be stopped by a timeout: Python's re cannot
# be interrupted from inside the process. Prints "slow" if the match time grows exponentially with the length
# of a run of one character the pattern uses (or a common one), ending in a character that forces a failed
# match; "ok" otherwise. Over 6 characters even slow exponential growth such as (a|aa)+ is about 17-fold,
# while cubic growth at these lengths is under 3-fold.
_PROBE_SCRIPT = """
import json, re, sys, time
pattern, flags = json.loads(sys.stdin.read())
rx = re.compile(pattern, flags)
def took(text):
    started = time.perf_counter()
    rx.search(text)
    return time.perf_counter() - started
chars = {c for c in pattern if c.isalnum() or c in " _-.,:;/@#"} | set("ax0 -.")
for char in sorted(chars)[:40]:
    for tail in ("!", "\\n"):
        times = []
        for length in range(1, 23):
            spent = took(char * length + tail)
            if spent > 0.001:
                spent = min(spent, took(char * length + tail))
            if spent > 0.001:
                before = times[-6] if len(times) >= 6 else (times[0] if times else 0.0)
                if spent > 6 * max(before, 1e-5):
                    print("slow")
                    sys.exit(0)
                break
            times.append(spent)
print("ok")
"""


REGEX_MATCH_TIMEOUT_S = 2.0
_MATCH_SCRIPT = "import json, re, sys\npattern, text = json.loads(sys.stdin.read())\n" \
                "print('1' if re.search(pattern, text) else '0')\n"


@functools.lru_cache(maxsize=256)
def regex_is_simple(pattern: str) -> bool:
    """True if no repeat in the pattern wraps another repeat, an alternation, a lookaround or a backreference.

    Only patterns that are not simple can backtrack exponentially, so only they need a time limit."""
    try:
        return not _repeats_a_complex_part(_sre_parse.parse(pattern))
    except Exception:  # the parser is internal; treat a pattern it cannot read as not simple
        return False


def regex_search(pattern: str, text: str) -> Optional[bool]:
    """re.search with a time limit: True or False, or None if it did not finish within REGEX_MATCH_TIMEOUT_S.

    Python's re cannot be interrupted, and no check of the pattern alone can prove it safe for every reply
    (^prefix(a+)+$ only backtracks after its prefix). So a simple pattern runs here, and any other runs in a
    separate Python process that is stopped at the time limit."""
    if regex_is_simple(pattern):
        return re.search(pattern, text) is not None
    try:
        proc = subprocess.run([sys.executable or "python3", "-I", "-S", "-c", _MATCH_SCRIPT],
                              input=json.dumps([pattern, text]), capture_output=True, text=True,
                              timeout=REGEX_MATCH_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return None
    answer = proc.stdout.strip()
    return None if proc.returncode or answer not in ("0", "1") else answer == "1"


def regex_backtracks(compiled: "re.Pattern[str]") -> bool:
    """True if the regex shows exponential backtracking on short probes, or the probe cannot finish.

    This gives early feedback when a config or guard is validated. It is a sample, not a proof (a pattern can
    backtrack only after a prefix the probe does not contain), so matching itself is also time-limited: see
    regex_search.

    Python's re has no timeout, so a pattern such as (a+)+$ could hang a run, the router or the MCP server on
    one unlucky reply. A pattern in which no repeat wraps another repeat, an alternation, a lookaround or a
    backreference is accepted at once. Any other pattern is probed in a separate Python process with a hard
    time limit (REGEX_PROBE_TIMEOUT_S): it is rejected if its match time grows exponentially on short inputs,
    if the probe does not finish in time, or if the probe cannot be run."""
    if regex_is_simple(compiled.pattern):
        return False
    try:
        proc = subprocess.run([sys.executable or "python3", "-I", "-S", "-c", _PROBE_SCRIPT],
                              input=json.dumps([compiled.pattern, compiled.flags]), capture_output=True,
                              text=True, timeout=REGEX_PROBE_TIMEOUT_S)
    except (subprocess.TimeoutExpired, OSError):
        return True
    return proc.returncode != 0 or proc.stdout.strip() != "ok"


def validate_checks(raw: Any, where: str, allow_empty: bool = False) -> List[Dict[str, Any]]:
    if not isinstance(raw, list) or (not raw and not allow_empty) or len(raw) > 50:
        raise ConfigError(f"{where}: 'checks' must be a list of 1-50 checks.")
    out: List[Dict[str, Any]] = []
    for i, check in enumerate(raw):
        loc = f"{where}.checks[{i}]"
        if not isinstance(check, dict) or check.get("type") not in CHECK_TYPES:
            raise ConfigError(f"{loc}: 'type' must be one of {', '.join(CHECK_TYPES)}.")
        kind = check["type"]
        if kind in ("contains", "not_contains", "exact"):
            value = check.get("value")
            if not isinstance(value, str) or not value or len(value) > 10_000:
                raise ConfigError(f"{loc}: 'value' must be a non-empty string.")
            out.append({"type": kind, "value": value, "ignore_case": bool(check.get("ignore_case", False))})
        elif kind == "regex":
            pattern = check.get("pattern")
            if not isinstance(pattern, str) or not pattern or len(pattern) > MAX_PATTERN_CHARS:
                raise ConfigError(f"{loc}: 'pattern' must be a string up to {MAX_PATTERN_CHARS} chars.")
            try:
                compiled = re.compile(pattern)
            except re.error as exc:
                raise ConfigError(f"{loc}: invalid regex ({exc}).") from None
            if regex_backtracks(compiled):
                raise ConfigError(f"{loc}: this regex can take exponential time on some replies (nested or "
                                  "overlapping repeats such as (a+)+ or (a|a)*), or could not be checked in "
                                  f"{REGEX_PROBE_TIMEOUT_S:g} s. Rewrite it without them.")
            out.append({"type": kind, "pattern": pattern})
        elif kind == "json_keys":
            keys = check.get("keys")
            if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
                raise ConfigError(f"{loc}: 'keys' must be a non-empty list of strings.")
            out.append({"type": kind, "keys": keys})
        else:  # max_chars
            limit = check.get("value")
            if isinstance(limit, bool) or not isinstance(limit, int) or limit < 1:
                raise ConfigError(f"{loc}: 'value' must be a positive integer.")
            out.append({"type": kind, "value": limit})
    return out


# --------------------------------------------------------------------------
# Results schema, example tags, fingerprints and per-example evidence
# --------------------------------------------------------------------------
RESULTS_SCHEMA_V1 = "model-finder-eval/1"
RESULTS_SCHEMA_V2 = "model-finder-eval/2"
RESULTS_SCHEMAS = {RESULTS_SCHEMA_V1: 1, RESULTS_SCHEMA_V2: 2}
MAX_TAGS = 8
MAX_TAG_CHARS = 32
UNTAGGED = "untagged"  # group name for examples without tags; reserved, so not a valid tag
TAG_RE = re.compile(r"[a-z0-9-]{1,%d}" % MAX_TAG_CHARS)  # used with fullmatch: no trailing newline
EXAMPLE_STATUSES = ("pass", "fail", "mixed", "no_data")


def results_schema_version(results: Any) -> int:
    """Return 1 or 2 for a results.json object written by eval_models.py; raise ConfigError otherwise."""
    schema = results.get("schema") if isinstance(results, dict) else None
    version = RESULTS_SCHEMAS.get(schema) if isinstance(schema, str) else None
    if version is None:
        raise ConfigError("results must be the full results.json object written by eval_models.py "
                          f"(\"schema\": \"{RESULTS_SCHEMA_V2}\" or \"{RESULTS_SCHEMA_V1}\").")
    return version


def validate_tags(raw: Any, where: str) -> List[str]:
    """Optional example tags: lowercase [a-z0-9-], up to 32 chars each, at most 8 after de-duplication."""
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ConfigError(f"{where}: 'tags' must be a list of strings.")
    tags = set()
    for tag in raw:
        if not isinstance(tag, str) or not TAG_RE.fullmatch(tag):
            raise ConfigError(f"{where}: each tag must be 1-{MAX_TAG_CHARS} characters of lowercase "
                              "letters, digits or '-'.")
        if tag == UNTAGGED:
            raise ConfigError(f"{where}: '{UNTAGGED}' is reserved for examples without tags.")
        tags.add(tag)
    if len(tags) > MAX_TAGS:
        raise ConfigError(f"{where}: at most {MAX_TAGS} distinct tags per example.")
    return sorted(tags)


def normalize_input(text: str) -> str:
    """Input as fingerprinted: Unicode NFC, LF line endings, surrounding whitespace trimmed."""
    return unicodedata.normalize("NFC", text.replace("\r\n", "\n").replace("\r", "\n")).strip()


def example_fingerprint(text: str, checks: List[Dict[str, Any]], tags: List[str]) -> str:
    """SHA-256 of the normalised input, the validated checks (order-insensitive) and the sorted tags.

    Two runs can compare an example only when its fingerprint matches; any change to the input,
    checks or tags makes it a different example."""
    payload = {
        "input": normalize_input(text),
        "checks": sorted(json.dumps(c, sort_keys=True, ensure_ascii=False) for c in checks),
        "tags": sorted(tags),
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    # surrogatepass: json.loads accepts an escaped lone surrogate, and the fingerprint must not crash on it.
    return "sha256:" + hashlib.sha256(blob.encode("utf-8", "surrogatepass")).hexdigest()


def example_status(outcomes: List[bool]) -> str:
    """Status of one example for one model from its completed attempts (errored attempts count as failures)."""
    if not outcomes:
        return "no_data"
    if all(outcomes):
        return "pass"
    return "fail" if not any(outcomes) else "mixed"


def _status_counts(statuses: List[str]) -> Dict[str, Any]:
    counts = {s: statuses.count(s) for s in EXAMPLE_STATUSES}
    return {"unique_examples": len(statuses), "statuses": counts,
            "example_pass_rate": (counts["pass"] / len(statuses)) if statuses else None}


def example_evidence(records: List[Dict[str, Any]], candidate_id: str,
                     examples: List[Dict[str, Any]], repeats: Optional[int]) -> Dict[str, Any]:
    """Coverage and evidence for one candidate: examples vs attempts, per-example statuses, per-tag groups.

    `examples` is a list of {"id", "tags"}; `repeats` is the configured repeats (None if unknown).
    Overall figures always come from unique examples; tag groups can overlap. A rate-limited attempt
    (HTTP 429 after retries) is counted on its own and is not a completed attempt: its quality was never
    measured, so it stays incomplete evidence rather than a failure."""
    outcomes: Dict[str, List[bool]] = {ex["id"]: [] for ex in examples}
    errors = {eid: 0 for eid in outcomes}
    limited = {eid: 0 for eid in outcomes}
    missing = {eid: {"cost": 0, "usage": 0, "latency": 0} for eid in outcomes}
    for rec in records:
        eid = rec.get("example")
        if rec.get("candidate") != candidate_id or eid not in outcomes:
            continue
        if is_rate_limited(rec):
            limited[eid] += 1
            continue
        outcomes[eid].append(bool(rec.get("passed")) and not rec.get("error"))
        if rec.get("error"):
            errors[eid] += 1
            continue
        missing[eid]["cost"] += int(rec.get("cost_usd") is None)
        missing[eid]["usage"] += int(rec.get("uncached_input_tokens") is None or rec.get("output_tokens") is None)
        missing[eid]["latency"] += int(rec.get("latency_ms") is None)
    per_example = {eid: example_status(v) for eid, v in outcomes.items()}

    def summarise(ids: List[str]) -> Dict[str, Any]:
        """Example statuses and attempt-level evidence for a set of examples (overall or one tag)."""
        scheduled = len(ids) * repeats if repeats else None
        completed = sum(len(outcomes[i]) for i in ids)
        return {
            **_status_counts([per_example[i] for i in ids]),
            "scheduled_attempts": scheduled,
            "completed_attempts": completed,
            "incomplete_attempts": (scheduled - completed) if scheduled is not None else None,
            "errored_attempts": sum(errors[i] for i in ids),
            "rate_limited_attempts": sum(limited[i] for i in ids),
            "missing_measurements": {k: sum(missing[i][k] for i in ids) for k in ("cost", "usage", "latency")},
        }

    groups: Dict[str, List[str]] = {}
    for ex in examples:
        if not ex.get("tags_known", True):  # version 1: no tags recorded, so no tag groups (not "untagged")
            continue
        for tag in ex.get("tags") or [UNTAGGED]:
            groups.setdefault(tag, []).append(ex["id"])
    return {
        **summarise(list(outcomes)),
        "configured_repeats": repeats,
        "per_example": per_example,
        "attempts_per_example": {eid: len(v) for eid, v in outcomes.items()},
        "by_tag": {tag: summarise(ids) for tag, ids in sorted(groups.items())},
    }


def results_evidence(results: Dict[str, Any], candidate_id: str) -> Optional[Dict[str, Any]]:
    """Evidence for one candidate: the stored v2 evidence, or rebuilt from v1 records; None if the
    file has neither (e.g. a summary-only file)."""
    row = next((r for r in results.get("summary") or [] if isinstance(r, dict) and r.get("id") == candidate_id), {})
    if isinstance(row.get("evidence"), dict) and "attempts_per_example" in row["evidence"]:
        return row["evidence"]
    records = [r for r in results.get("records") or [] if isinstance(r, dict)]
    if not records:
        return None
    repeats = results.get("repeats")
    return example_evidence(records, candidate_id, results_examples(results),
                            repeats if isinstance(repeats, int) and not isinstance(repeats, bool) else None)


# --------------------------------------------------------------------------
# Eligibility: one evaluator for ranking, routing and CI
# --------------------------------------------------------------------------
ELIGIBILITY_RATE_RULES = ("min_pass_rate", "min_example_pass_rate")
ELIGIBILITY_LATENCY_RULES = ("max_p95_ms", "max_median_ms")
RETIREMENT_RULE = "min_days_before_retirement"
STALE_LIFECYCLE_DAYS = 90  # a retirement page checked longer ago than this is flagged in the reason text
REQUIRE_KINDS = ("cost", "usage", "latency", "complete")
ELIGIBILITY_STATUSES = ("eligible", "unknown", "ineligible")


def validate_eligibility(raw: Any, where: str = "eligibility", pass_threshold: Any = None,
                         require_quality: Any = False) -> Dict[str, Any]:
    """Validate eligibility rules, e.g. {"min_pass_rate": 0.9, "min_tag_pass_rate": {"extraction": 0.9},
    "max_p95_ms": 2000, "require": ["cost", "latency"]}. Unknown keys are rejected.

    Rules that set no pass-rate rule keep the run's pass_threshold as `min_pass_rate`, so a latency or
    require rule never makes a model that fails every check eligible."""
    if not isinstance(raw, dict) or not raw:
        raise ConfigError(f"{where} must be a non-empty object of rules.")
    allowed = set(ELIGIBILITY_RATE_RULES) | set(ELIGIBILITY_LATENCY_RULES) | {"min_tag_pass_rate", "require", RETIREMENT_RULE, "as_of", "judged_on"}
    unknown = sorted(set(raw) - allowed)
    if unknown:
        raise ConfigError(f"{where}: unknown rule(s) {unknown}. Allowed: {', '.join(sorted(allowed))}.")
    rules: Dict[str, Any] = {}
    for key in ELIGIBILITY_RATE_RULES:
        if key in raw:
            rules[key] = number_in_range(raw[key], f"{where}.{key}", 0.0, 1.0)
    for key in ELIGIBILITY_LATENCY_RULES:
        if key in raw:
            rules[key] = number_in_range(raw[key], f"{where}.{key}", 0.001, 3_600_000.0)
    if "min_tag_pass_rate" in raw:
        tags = raw["min_tag_pass_rate"]
        if not isinstance(tags, dict) or not tags or len(tags) > 50:
            raise ConfigError(f"{where}.min_tag_pass_rate must map 1-50 tags to a rate between 0 and 1.")
        out = {}
        for tag, rate in tags.items():
            if not isinstance(tag, str) or not (tag == UNTAGGED or TAG_RE.fullmatch(tag)):
                raise ConfigError(f"{where}.min_tag_pass_rate: {tag!r} is not a valid tag.")
            out[tag] = number_in_range(rate, f"{where}.min_tag_pass_rate.{tag}", 0.0, 1.0)
        rules["min_tag_pass_rate"] = dict(sorted(out.items()))
    if RETIREMENT_RULE in raw:
        days = raw[RETIREMENT_RULE]
        if isinstance(days, bool) or not isinstance(days, int) or not 0 <= days <= 3650:
            raise ConfigError(f"{where}.{RETIREMENT_RULE} must be a whole number of days, 0-3650.")
        rules[RETIREMENT_RULE] = days
    if "as_of" in raw:
        if RETIREMENT_RULE not in raw:
            raise ConfigError(f"{where}.as_of only applies together with {RETIREMENT_RULE}.")
        rules["as_of"] = parse_iso_date(raw["as_of"], f"{where}.as_of").isoformat()
    if "judged_on" in raw:  # written by the tools, not by users: the date a rule without as_of was judged on
        if RETIREMENT_RULE not in raw:
            raise ConfigError(f"{where}.judged_on only applies together with {RETIREMENT_RULE}.")
        rules["judged_on"] = parse_iso_date(raw["judged_on"], f"{where}.judged_on").isoformat()
    if "require" in raw:
        req = raw["require"]
        if not isinstance(req, list) or not all(isinstance(r, str) and r in REQUIRE_KINDS for r in req):
            raise ConfigError(f"{where}.require must list any of: {', '.join(REQUIRE_KINDS)}.")
        rules["require"] = sorted(set(req))
    rules = with_pass_floor(rules, pass_threshold)
    if not any(key != "require" for key in rules) and not rules.get("require"):
        raise ConfigError(f"{where} must set at least one rule; an empty 'require' list on its own checks nothing.")
    if require_quality and not any(key in rules for key in QUALITY_RULES):
        hint = ("set pass_threshold in the eval config" if require_quality == "config"
                else "these results record no pass_threshold set by their config")
        raise ConfigError(f"{where} sets no pass-rate rule, so a model that fails every check could be eligible. "
                          f"Add min_pass_rate, min_example_pass_rate or min_tag_pass_rate ({hint}).")
    return rules


QUALITY_RULES = ("min_pass_rate", "min_example_pass_rate", "min_tag_pass_rate")
LATENCY_FIELDS = {"max_p95_ms": ("p95_latency_ms", "p95"), "max_median_ms": ("median_latency_ms", "median")}


def percentile(values: List[float], pct: float) -> Optional[float]:
    """Nearest-rank percentile: the eval script's p95 and its latency bounds both use this one definition."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(pct * len(ordered)) - 1)]


def latency_bounds(latencies: List[float], errored: int) -> Optional[Dict[str, List[Optional[float]]]]:
    """Lowest and highest possible median and p95 when errored attempts (timeouts included) have no latency:
    counted as 0 ms for the low bound and as unbounded for the high bound (None). None when nothing errored."""
    if not errored or not latencies:
        return None
    inf = float("inf")
    low, high = latencies + [0.0] * errored, latencies + [inf] * errored
    finite = lambda v: None if v is None or v == inf else float(v)
    return {"median": [finite(statistics.median(low)), finite(statistics.median(high))],
            "p95": [finite(percentile(low, 0.95)), finite(percentile(high, 0.95))]}


def with_pass_floor(rules: Dict[str, Any], pass_threshold: Any) -> Dict[str, Any]:
    """Add the run's pass_threshold as min_pass_rate when the rules set no pass-rate rule of their own."""
    numeric = isinstance(pass_threshold, (int, float)) and not isinstance(pass_threshold, bool)
    if not numeric or any(key in rules for key in QUALITY_RULES):
        return rules
    return {"min_pass_rate": float(pass_threshold), **rules}


def default_eligibility(pass_threshold: Any) -> Dict[str, Any]:
    """Rules equivalent to the classic pass_threshold (attempt pass rate)."""
    threshold = pass_threshold if isinstance(pass_threshold, (int, float)) and not isinstance(pass_threshold, bool) else 1.0
    return {"min_pass_rate": float(threshold)}


def _fmt_pct(value: float) -> str:
    return f"{value:.0%}" if abs(value * 100 - round(value * 100)) < 1e-9 else f"{value:.1%}"


def _rate_check(rule: str, minimum: float, low: Optional[float], high: Optional[float], measured: str) -> Dict[str, str]:
    """Compare a rate to a minimum when part of the evidence may be missing: [low, high] bounds the
    rate the complete evidence could have. Below the minimum even at best = fail; at or above it even
    at worst = pass; otherwise the missing evidence decides = unknown."""
    if low is None or high is None:
        return {"rule": rule, "outcome": "unknown", "detail": f"no evidence for {measured}"}
    need = f"needs {_fmt_pct(minimum)}"
    if high < minimum:
        return {"rule": rule, "outcome": "fail", "detail": f"{measured} {_fmt_pct(high)}, {need}"}
    if low >= minimum:
        return {"rule": rule, "outcome": "pass", "detail": f"{measured} {_fmt_pct(low)}, {need}"}
    return {"rule": rule, "outcome": "unknown",
            "detail": f"{measured} between {_fmt_pct(low)} and {_fmt_pct(high)} depending on missing attempts, {need}"}


def _example_rate_bounds(ids: List[str], evidence: Dict[str, Any]) -> Tuple[Optional[float], Optional[float]]:
    """Bounds on the example pass rate for a set of example ids. An example counts as passing for sure only
    when every configured repeat completed and passed; one with missing repeats could still pass or fail."""
    if not ids:
        return None, None
    statuses = evidence.get("per_example") or {}
    attempts = evidence.get("attempts_per_example") or {}
    repeats = evidence.get("configured_repeats")
    sure = maybe = 0
    for eid in ids:
        status, done = statuses.get(eid, "no_data"), attempts.get(eid, 0)
        complete = repeats is not None and done >= repeats
        if status == "pass":
            sure += complete
            maybe += 1
        elif status == "no_data":
            maybe += 1
    return sure / len(ids), maybe / len(ids)


def _retirement_check(lifecycle: Any, minimum_days: int, as_of: Optional[str]) -> Dict[str, str]:
    """Days from `as_of` (default today, UTC) to the verified retirement date. Closer than the minimum, or
    already past = fail; no verified lifecycle = unknown, never a pass. A verified lifecycle whose
    `retires_on` is null (official page checked, no retirement announced) passes. A page "checked" in the
    future was not checked, so it is unknown. An old check keeps its outcome, and the reason says how old it is."""
    rule = RETIREMENT_RULE
    # Rows of a supplied results.json are not validated when read, so the lifecycle is validated here:
    # a date or "none announced" counts only with the page it came from and the date it was checked.
    try:
        verified = validate_lifecycle(lifecycle, "lifecycle")
    except ConfigError:
        return {"rule": rule, "outcome": "unknown",
                "detail": "lifecycle is incomplete or malformed (needs retires_on, source and checked date)"}
    if verified is None:
        return {"rule": rule, "outcome": "unknown",
                "detail": "no verified retirement date (add lifecycle from the provider's deprecations page)"}
    now = datetime.datetime.now(datetime.timezone.utc).date()
    checked = datetime.date.fromisoformat(verified["checked"])
    if (checked - now).days > 1:  # one day of slack: it is already tomorrow east of UTC
        return {"rule": rule, "outcome": "unknown", "detail": f"lifecycle.checked is in the future ({checked})"}
    today = datetime.date.fromisoformat(as_of) if as_of else now
    age = (today - checked).days
    stale = f"; the page was checked {age} days before {today}, check it again" if age > STALE_LIFECYCLE_DAYS else ""
    if verified["retires_on"] is None:
        return {"rule": rule, "outcome": "pass",
                "detail": f"no retirement announced (official page checked {checked}){stale}"}
    retires = datetime.date.fromisoformat(verified["retires_on"])
    days = (retires - today).days
    need = f"needs at least {_plural(minimum_days, 'day')}{stale}"
    if days < 0:
        return {"rule": rule, "outcome": "fail", "detail": f"retired {_plural(-days, 'day')} ago ({retires}), {need}"}
    outcome = "pass" if days >= minimum_days else "fail"
    return {"rule": rule, "outcome": outcome, "detail": f"retires {retires} ({_plural(days, 'day')} from {today}), {need}"}


def _latency_range(stored: Any, stat: str) -> Optional[Tuple[float, Optional[float]]]:
    """A stored [low, high] latency range, or None when missing or malformed (results.json is user input).
    low must be a number; high is a number or None (unbounded)."""
    pair = stored.get(stat) if isinstance(stored, dict) else None
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        return None
    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v == v and v >= 0
    low, high = pair
    if not num(low) or not (high is None or (num(high) and high >= low)):
        return None
    return float(low), (float(high) if high is not None else None)


def evaluate_eligibility(row: Dict[str, Any], rules: Dict[str, Any], evidence: Optional[Dict[str, Any]],
                         examples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Apply validated rules to one candidate's summary row and evidence.

    Precedence: any known threshold failure -> "ineligible"; otherwise any missing required evidence ->
    "unknown"; otherwise "eligible". Every rule's outcome is returned in `reasons`. Missing evidence is
    never an automatic pass."""
    reasons: List[Dict[str, str]] = []
    if "min_pass_rate" in rules:
        passed, rate = row.get("passed"), row.get("pass_rate")
        scheduled = evidence.get("scheduled_attempts") if evidence else None
        incomplete = (evidence.get("incomplete_attempts") or 0) if evidence else 0
        if scheduled and incomplete > 0 and isinstance(passed, int):
            low, high = passed / scheduled, (passed + incomplete) / scheduled
        else:
            low = high = rate if isinstance(rate, (int, float)) else None
        reasons.append(_rate_check("min_pass_rate", rules["min_pass_rate"], low, high, "attempt pass rate"))
    if "min_example_pass_rate" in rules:
        low, high = _example_rate_bounds([ex["id"] for ex in examples], evidence) if evidence else (None, None)
        reasons.append(_rate_check("min_example_pass_rate", rules["min_example_pass_rate"], low, high,
                                   "example pass rate"))
    tags_known = all(ex.get("tags_known", True) for ex in examples)
    for tag, minimum in (rules.get("min_tag_pass_rate") or {}).items():
        ids = [ex["id"] for ex in examples if tag in (ex.get("tags") or [UNTAGGED])]
        rule = f"min_tag_pass_rate.{tag}"
        if not tags_known:
            reasons.append({"rule": rule, "outcome": "unknown", "detail": "these results do not record example tags (version 1)"})
            continue
        if not ids:
            reasons.append({"rule": rule, "outcome": "unknown", "detail": f"no examples tagged {tag!r} in these results"})
            continue
        low, high = _example_rate_bounds(ids, evidence) if evidence else (None, None)
        reasons.append(_rate_check(rule, minimum, low, high, f"{tag!r} example pass rate"))
    missing = (evidence or {}).get("missing_measurements") or {}
    for key, (field, stat) in LATENCY_FIELDS.items():
        if key not in rules:
            continue
        value = row.get(field)
        unfinished = (evidence or {}).get("incomplete_attempts") or 0
        errored = (evidence or {}).get("errored_attempts") or row.get("errors") or 0
        bounds = _latency_range(row.get("latency_bounds_ms"), stat) if errored else None
        if value is not None and not missing.get("latency") and not unfinished and errored and bounds:
            # Errored attempts (timeouts included) have no latency: judge the range they allow.
            low, high = bounds
            limit = rules[key]
            span = f"{stat} latency between {low:,.0f} ms and " + (f"{high:,.0f} ms" if high is not None else "unbounded")
            detail = f"{span} ({errored} errored attempts have no latency), limit {limit:,.0f} ms"
            outcome = ("fail" if low is not None and low > limit
                       else "pass" if high is not None and high <= limit else "unknown")
            reasons.append({"rule": key, "outcome": outcome, "detail": detail})
        elif value is None or missing.get("latency") or unfinished or errored:
            # A percentile can move either way when more attempts arrive, so no verdict until all are in.
            gap = (f"{missing['latency']} attempts have no latency" if missing.get("latency")
                   else f"{unfinished} scheduled attempts not completed" if unfinished
                   else f"{errored} errored attempts (such as timeouts) have no latency and these results "
                        "carry no latency range" if errored else "no latency measured")
            reasons.append({"rule": key, "outcome": "unknown", "detail": gap})
        else:
            ok = value <= rules[key]
            reasons.append({"rule": key, "outcome": "pass" if ok else "fail",
                            "detail": f"{field.split('_')[0]} latency {value:,.0f} ms, limit {rules[key]:,.0f} ms"})
    if RETIREMENT_RULE in rules:
        reasons.append(_retirement_check(row.get("lifecycle"), rules[RETIREMENT_RULE],
                                         rules.get("as_of") or rules.get("judged_on")))
    for kind in rules.get("require") or []:
        rule = f"require.{kind}"
        if kind == "cost":
            ok, gap = bool(row.get("cost_known")), "cost unknown (no verified price, or an attempt has no usage)"
        elif evidence is None:
            ok, gap = False, "no per-attempt evidence in these results"
        elif kind == "usage":
            measured = (evidence.get("completed_attempts") or 0) - (evidence.get("errored_attempts") or 0)
            ok = measured > 0 and not missing.get("usage")
            gap = (f"{missing.get('usage')} attempts have no token usage" if missing.get("usage")
                   else "no successful attempt reported token usage")
        elif kind == "latency":
            ok = not missing.get("latency") and row.get("median_latency_ms") is not None
            gap = "latency missing on some or all attempts"
        else:  # complete
            incomplete = evidence.get("incomplete_attempts")
            ok = (evidence.get("scheduled_attempts") is not None and incomplete == 0
                  and not (evidence.get("statuses") or {}).get("no_data"))
            gap = (f"{incomplete} scheduled attempts not completed" if incomplete
                   else "configured repeats unknown, so completeness cannot be checked" if incomplete is None
                   else "some examples have no completed attempts")
        reasons.append({"rule": rule, "outcome": "pass" if ok else "unknown",
                        "detail": "present" if ok else gap})
    outcomes = {r["outcome"] for r in reasons}
    status = "ineligible" if "fail" in outcomes else ("unknown" if "unknown" in outcomes else "eligible")
    return {"status": status, "reasons": reasons}


def _judged_today(rules: Dict[str, Any]) -> Dict[str, Any]:
    """Rules for judging saved results now. A user-set `as_of` fixes the date and is kept. Without it the
    retirement rule is judged on today's date (UTC), recorded as `judged_on`; the `judged_on` an earlier run
    stored is replaced, never reused, because a retirement date comes closer as days pass."""
    if RETIREMENT_RULE not in rules:
        return rules
    fresh = {k: v for k, v in rules.items() if k != "judged_on"}
    if "as_of" not in fresh:
        fresh["judged_on"] = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    return fresh


def resolve_rules(results: Dict[str, Any], rules: Optional[Dict[str, Any]] = None) -> Optional[Dict[str, Any]]:
    """The rules to apply: explicit rules, else those stored in the results, else the run's pass_threshold.
    None when the file has none of these: verdicts then come from each row's recorded meets_threshold.
    This is for judging saved results, so a retirement rule without a user-set `as_of` is dated today."""
    # The run's pass_threshold is a floor for explicit rules only when its config set it (1.0 is just the default).
    # Older files have no pass_threshold_set: any value other than the 1.0 default must have been set by hand.
    threshold = results.get("pass_threshold")
    marked = results.get("pass_threshold_set")
    numeric = isinstance(threshold, (int, float)) and not isinstance(threshold, bool)
    was_set = bool(marked) if marked is not None else (numeric and threshold != 1.0)
    threshold = threshold if was_set else None
    if rules is not None:
        return _judged_today(validate_eligibility(rules, pass_threshold=threshold, require_quality=True))
    if results.get("eligibility_rules"):
        # Stored rules are already final (the eval script added any floor when it ran).
        return _judged_today(validate_eligibility(results["eligibility_rules"], "eligibility_rules"))
    if isinstance(results.get("pass_threshold"), (int, float)) and not isinstance(results.get("pass_threshold"), bool):
        return default_eligibility(results["pass_threshold"])
    return None


def row_verdict(row: Dict[str, Any], rules: Optional[Dict[str, Any]], evidence: Optional[Dict[str, Any]],
                examples: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Verdict under `rules`; with no rules available, the run's own recorded meets_threshold (the same
    fallback ranking and routing use, so all tools agree)."""
    if rules is not None:
        return evaluate_eligibility(row, rules, evidence, examples)
    met = row.get("meets_threshold")
    if not isinstance(met, bool):
        return {"status": "unknown", "reasons": [{"rule": "pass_threshold", "outcome": "unknown",
                                                  "detail": "no rules, pass threshold or recorded verdict in these results"}]}
    return {"status": "eligible" if met else "ineligible",
            "reasons": [{"rule": "pass_threshold", "outcome": "pass" if met else "fail",
                         "detail": "as recorded by the run (the file does not state its threshold)"}]}


def apply_eligibility(results: Dict[str, Any], rules: Optional[Dict[str, Any]] = None) -> Dict[str, Dict[str, Any]]:
    """Eligibility verdict per candidate id for a results object (v1 or v2); rules as in resolve_rules()."""
    return verdicts_under(results, resolve_rules(results, rules))


def verdicts_under(results: Dict[str, Any], rules: Optional[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    """Verdict per candidate id under rules that are already resolved (no floor or default is added)."""
    examples = results_examples(results)
    return {row["id"]: row_verdict(row, rules, results_evidence(results, row["id"]), examples)
            for row in results.get("summary") or [] if isinstance(row, dict) and "id" in row}


def results_examples(results: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Examples of a results object as [{"id", "tags", "fingerprint"}].

    Version 1 files have no example list: ids come from the records in first-seen order, tags are
    empty and fingerprints are None (compatibility with other runs is unknown). Their examples carry
    `tags_known: False`, because an empty list there means "not recorded", not "untagged"."""
    if results_schema_version(results) >= 2 and isinstance(results.get("examples"), list):
        return [{"id": ex.get("id"), "tags": list(ex.get("tags") or []), "fingerprint": ex.get("fingerprint")}
                for ex in results["examples"] if isinstance(ex, dict)]
    seen: List[str] = []
    for rec in results.get("records") or []:
        if isinstance(rec, dict) and rec.get("example") not in seen:
            seen.append(rec.get("example"))
    return [{"id": eid, "tags": [], "fingerprint": None, "tags_known": False} for eid in seen]


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" if n == 1 else f"{n} {word}s"


def describe_evidence(ev: Optional[Dict[str, Any]]) -> Dict[str, str]:
    """Plain-language evidence: `summary` (examples vs attempts and statuses) and `gaps` (errors and
    missing measurements, empty when there are none). Shared by summary.md, ranking and the report."""
    if not ev:
        return {"summary": "no per-example evidence in these results", "gaps": ""}
    repeats = ev.get("configured_repeats")
    parts = [_plural(ev["unique_examples"], "unique example"),
             _plural(repeats, "configured repeat") if repeats is not None else "configured repeats unknown",
             _plural(ev["completed_attempts"], "completed attempt")]
    if ev.get("incomplete_attempts"):
        parts.append(f"{ev['incomplete_attempts']} scheduled attempts not completed")
    st = ev["statuses"]
    summary = (f"{', '.join(parts[:3])}{'; ' + parts[3] if len(parts) > 3 else ''}. Examples: {st['pass']} pass, "
               f"{st['mixed']} mixed, {st['fail']} fail, {st['no_data']} no data")
    gaps = []
    if ev.get("rate_limited_attempts"):
        gaps.append(f"{_plural(ev['rate_limited_attempts'], 'rate-limited attempt')} (HTTP 429; quality not "
                    "measured, so not counted as failures)")
    if ev.get("errored_attempts"):
        gaps.append(f"{_plural(ev['errored_attempts'], 'errored attempt')} (counted as failures)")
    missing = {k: v for k, v in (ev.get("missing_measurements") or {}).items() if v}
    if missing:
        gaps.append("missing " + ", ".join(f"{k} on {_plural(v, 'attempt')}" for k, v in missing.items()))
    return {"summary": summary, "gaps": "; ".join(gaps)}


def evidence_report(results: Dict[str, Any], rules: Optional[Dict[str, Any]] = None,
                    candidate_ids: Optional[List[str]] = None) -> Dict[str, Any]:
    """Coverage and evidence for a results object (v1 or v2): a file-level summary plus, per candidate,
    examples vs attempts, statuses, per-tag figures, gaps and the eligibility verdict with every reason.
    Uses the same evaluator as ranking and routing, so verdicts always agree."""
    version = results_schema_version(results)
    rules_used = resolve_rules(results, rules)
    examples = results_examples(results)
    rows = [r for r in results.get("summary") or [] if isinstance(r, dict) and "id" in r]
    known = [r["id"] for r in rows]
    if candidate_ids:
        unknown_ids = sorted(set(candidate_ids) - set(known))
        if unknown_ids:
            raise ConfigError(f"Unknown candidate id(s) {unknown_ids}. Known: {', '.join(known)}.")
        rows = [r for r in rows if r["id"] in candidate_ids]
    tags = sorted({t for ex in examples for t in ex["tags"]})
    fingerprinted = sum(1 for ex in examples if ex.get("fingerprint"))
    notes = []
    if version == 1:
        notes.append("Version 1 results: no example fingerprints or tags, so per-example comparison with other "
                      "runs is not possible and tag rules come out unknown.")
    rows_all = [r for r in results.get("summary") or [] if isinstance(r, dict) and "id" in r]
    if not results.get("records"):
        if any(isinstance(r.get("evidence"), dict) for r in rows_all):
            notes.append("No per-call records in this file: example-level figures come from the evidence stored "
                         "with each model.")
        else:
            notes.append("No per-call records or stored evidence in this file: example-level evidence and "
                         "example or tag rules are unknown.")
    candidates = []
    for row in rows:
        ev = results_evidence(results, row["id"])
        text = describe_evidence(ev)
        if ev is None:
            # Summary-only files still record how many calls errored or were rate-limited; keep those gaps visible.
            known = []
            if isinstance(row.get("rate_limited"), int) and row["rate_limited"]:
                known.append(f"{_plural(row['rate_limited'], 'rate-limited attempt')} (HTTP 429; quality not "
                             "measured, so not counted as failures)")
            if isinstance(row.get("errors"), int) and row["errors"]:
                known.append(f"{_plural(row['errors'], 'errored attempt')} (counted as failures)")
            text["gaps"] = "; ".join(known)
        entry = {
            "id": row["id"], "model": row.get("model"),
            "attempt_pass_rate": row.get("pass_rate"), "attempts_passed": row.get("passed"), "attempts": row.get("calls"),
            "example_pass_rate": ev.get("example_pass_rate") if ev else None,
            "evidence_summary": text["summary"], "evidence_gaps": text["gaps"],
            "errored_attempts": row.get("errors") if ev is None else ev.get("errored_attempts"),
            "rate_limited_attempts": (row.get("rate_limited") if ev is None
                                      else ev.get("rate_limited_attempts", row.get("rate_limited"))),
            "eligibility": row_verdict(row, rules_used, ev, examples),
        }
        if ev:
            entry.update({k: ev.get(k) for k in ("unique_examples", "configured_repeats", "scheduled_attempts",
                                                  "completed_attempts", "incomplete_attempts", "errored_attempts",
                                                  "missing_measurements", "statuses")})
            entry["rate_limited_attempts"] = ev.get("rate_limited_attempts", row.get("rate_limited"))
            entry["by_tag"] = ev.get("by_tag") or {}
        candidates.append(entry)
    return {
        "schema_version": version,
        # None when the file lists no examples and has no records to count them from (unknown, not zero).
        "unique_examples": len(examples) if examples else None,
        "configured_repeats": results.get("repeats"),
        "tags": tags,
        "untagged_examples": (sum(1 for ex in examples if not ex["tags"])
                              if examples and all(ex.get("tags_known", True) for ex in examples) else None),
        "fingerprints": f"{fingerprinted} of {len(examples)} examples" if examples else "unknown",
        "eligibility_rules": rules_used if rules_used is not None else {},
        "notes": notes + ([] if rules_used is not None else
                          ["No eligibility rules or pass threshold in this file: verdicts use each model's recorded "
                           "meets_threshold. Pass eligibility to apply explicit rules."]),
        "candidates": candidates,
    }


def with_eligibility(results: Dict[str, Any], rules: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """A copy of results whose summary rows carry eligibility verdicts under `rules` (validated here).
    With rules None, the rules the evidence report uses are applied (stored rules, else the run's
    pass_threshold; see resolve_rules), so ranking, routing and the evidence report always agree. Only a
    file with neither is returned unchanged: rows then keep their recorded meets_threshold. A retirement
    rule is judged on today's date (UTC, recorded as `judged_on`) unless a user-set `as_of` fixes it."""
    rules = resolve_rules(results, rules)
    if rules is None:
        return results
    verdicts = verdicts_under(results, rules)  # resolved once: stored rules are not topped up again
    rows = [dict(r, eligibility=verdicts[r["id"]]) if isinstance(r, dict) and r.get("id") in verdicts else r
            for r in results.get("summary") or []]
    return dict(results, summary=rows, eligibility_rules=rules)


def row_is_eligible(row: Dict[str, Any]) -> bool:
    """Eligible under the stored verdict; rows without one (v1 files) fall back to meets_threshold."""
    verdict = row.get("eligibility")
    return verdict.get("status") == "eligible" if isinstance(verdict, dict) else bool(row.get("meets_threshold"))


# --------------------------------------------------------------------------
# Deterministic checks
# --------------------------------------------------------------------------
def _extract_json(text: str) -> Any:
    """Parse JSON from a reply, tolerating a single fenced code block."""
    stripped = text.strip()
    fence = re.match(r"^```(?:json)?\s*(.*?)\s*```$", stripped, re.DOTALL)
    if fence:
        stripped = fence.group(1)
    return json.loads(stripped)


def run_checks(text: str, checks: List[Dict[str, Any]]) -> List[str]:
    """Return human-readable descriptions of failed checks (empty = pass)."""
    failures: List[str] = []
    for check in checks:
        kind = check["type"]
        if kind in ("contains", "not_contains", "exact"):
            subject, value = text, check["value"]
            if check.get("ignore_case"):
                subject, value = subject.lower(), value.lower()
            if kind == "contains" and value not in subject:
                failures.append(f"missing {check['value']!r}")
            elif kind == "not_contains" and value in subject:
                failures.append(f"contains forbidden {check['value']!r}")
            elif kind == "exact" and subject.strip() != value.strip():
                failures.append("not an exact match")
        elif kind == "regex":
            found = regex_search(check["pattern"], text[:MAX_REGEX_SUBJECT_CHARS])
            if found is None:
                failures.append(f"/{check['pattern']}/ did not finish within {REGEX_MATCH_TIMEOUT_S:g} s "
                                "(counted as a failure)")
            elif not found:
                failures.append(f"no match for /{check['pattern']}/")
        elif kind == "json_keys":
            try:
                parsed = _extract_json(text)
            except (json.JSONDecodeError, ValueError):
                failures.append("not valid JSON")
                continue
            if not isinstance(parsed, dict):
                failures.append("JSON is not an object")
                continue
            missing = [k for k in check["keys"] if k not in parsed]
            if missing:
                failures.append(f"JSON missing keys {missing}")
        elif kind == "max_chars" and len(text) > check["value"]:
            failures.append(f"longer than {check['value']} chars")
    return failures


# --------------------------------------------------------------------------
# Sensitive-data guard (personal data and secrets)
# --------------------------------------------------------------------------
# Detects common identifiers so personal data is not sent to model providers
# by accident. Reports categories and counts only, never the matched values,
# so the guard itself cannot leak what it finds. Pattern matching is a
# safeguard, not a guarantee: names, addresses and free-text personal details
# are not detected, and some matches may be false positives.
PERSONAL_CATEGORIES = ("aadhaar", "pan", "gstin", "payment_card", "passport", "bank_account",
                       "medical_record_id", "email", "upi_id", "indian_mobile")
SECRET_CATEGORY = "secret"
MAX_SCAN_CHARS = 1_000_000

_SECRET_RES = [
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\b[sr]k_(?:live|test)_[A-Za-z0-9]{16,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{20,}"),
    re.compile(r"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----"),
]
# A number is skipped when it is part of a longer one or of a decimal (3.4111, 4111.5). A full stop that ends
# a sentence or an abbreviation ("card no.4111 ... 1111.") is punctuation and must not hide the number.
_NUMBER_START = r"(?:(?<![\d.])|(?<=[^\W\d_]\.))"
_NUMBER_END = r"(?!\.?\d)"
_CARD_RE = re.compile(_NUMBER_START + r"\d(?:[ -]?\d){12,18}" + _NUMBER_END)
# The same number grouped as it is printed, so that an expiry date, a CVV or another number beside it does not hide
# it. The lookahead tries every position, which finds a card that follows an Aadhaar number.
_CARD_PRINTED_RE = re.compile(
    _NUMBER_START + r"(?=(?P<value>(?:(?:[3-6]\d|2[2-7]|8[12])\d{2}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}|3\d{3}[ -]?\d{6}[ -]?\d{4,5})"
    + _NUMBER_END + "))")
# Numbers without a checksum are only reported next to their label: "a/c 501...", {"passport_no": "A123..."}.
_LABEL_NUMBER = r"(?:[ _-]?(?:number|num|no))?(?: is)?[\s\"'\\:#=.-]{0,5}"
_PASSPORT_RE = re.compile(r"\bpassport" + _LABEL_NUMBER + r"(?P<value>[A-Z]\d{7})(?!\w)", re.I)
_BANK_ACCOUNT_RE = re.compile(r"\b(?:a/c|acct|account)" + _LABEL_NUMBER
                              + r"(?P<value>\d{9,18}|\d{3,6}(?:[ -]\d{3,6}){1,5})(?!\d)", re.I)
_MEDICAL_ID_RE = re.compile(r"\b(?:mrn|uhid|patient[ _-]?id)(?!\w)" + _LABEL_NUMBER
                            + r"(?P<value>[A-Z0-9][A-Z0-9/-]{3,31})(?!\w)", re.I)
_AADHAAR_RE = re.compile(_NUMBER_START + r"[2-9]\d{3}[ -]?\d{4}[ -]?\d{4}" + _NUMBER_END)
_PAN_RE = re.compile(r"\b[A-Z]{3}[ABCFGHJLPT][A-Z]\d{4}[A-Z]\b")
_GSTIN_RE = re.compile(r"\b\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]\b")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}\b")
_UPI_RE = re.compile(r"(?<![\w.@-])[A-Za-z0-9._-]{2,256}@[A-Za-z]{2,64}(?![\w@]|[.-]\w)")
# After +91 or 0091 the digits may be grouped in any way. Without it only groupings that are typical of an Indian
# mobile count, so that US numbers (650-253-0000), prices and lists of numbers are left alone.
_MOBILE_RE = re.compile(r"(?<![\d+])(?:(?:\+91|0091)[ -]?[6-9](?:[ -]?\d){9}"
                        r"|(?:91[ -]?|0)?[6-9]\d{4}[ -]?\d{5}"
                        r"|[6-9]\d{3}-\d{3}-\d{3})(?!\d)")

# Verhoeff checksum tables (used by Aadhaar).
_V_D = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
        [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
        [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
        [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
        [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0]]
_V_P = [[0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
        [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
        [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
        [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8]]


def verhoeff_valid(digits: str) -> bool:
    check = 0
    for i, ch in enumerate(reversed(digits)):
        check = _V_D[check][_V_P[i % 8][int(ch)]]
    return check == 0


_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def gstin_valid(code: str) -> bool:
    """Whether the last character of a 15-character GSTIN is the right check character (modulo 36)."""
    total = 0
    for i, ch in enumerate(code[:14]):
        total += sum(divmod(_GSTIN_CHARS.index(ch) * (1 + i % 2), 36))
    return _GSTIN_CHARS[-total % 36] == code[14]


def luhn_valid(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch)
        if i % 2:
            n = n * 2 - 9 if n > 4 else n * 2
        total += n
    return total % 10 == 0


def detect_sensitive(text: str) -> Dict[str, int]:
    """Return {category: count} for personal data and secrets found in text.

    Matched spans are blanked before later detectors run, so one value is
    counted once (an Aadhaar number is not also reported as a phone number).
    """
    if not isinstance(text, str) or not text:
        return {}
    work = text[:MAX_SCAN_CHARS]
    found: Dict[str, int] = {}

    def take(pattern: "re.Pattern[str]", category: str, check=None) -> None:
        nonlocal work
        spans: List[tuple] = []
        group = "value" if "value" in pattern.groupindex else 0
        for match in pattern.finditer(work):
            if spans and match.start(group) < spans[-1][1]:
                continue  # overlaps the value just found
            if check is None or check(re.sub(r"[ -]", "", match.group(group))):
                spans.append(match.span(group))
        if spans:
            found[category] = found.get(category, 0) + len(spans)
            chars = list(work)
            for start, end in spans:
                chars[start:end] = " " * (end - start)
            work = "".join(chars)

    for pattern in _SECRET_RES:
        take(pattern, SECRET_CATEGORY)
    take(_CARD_RE, "payment_card", lambda d: 13 <= len(d) <= 19 and len(set(d)) > 1 and luhn_valid(d))
    take(_CARD_PRINTED_RE, "payment_card", lambda d: len(set(d)) > 1 and luhn_valid(d))
    take(_AADHAAR_RE, "aadhaar", lambda d: len(d) == 12 and verhoeff_valid(d))
    take(_PASSPORT_RE, "passport")
    take(_BANK_ACCOUNT_RE, "bank_account", lambda d: len(d) >= 9)
    take(_MEDICAL_ID_RE, "medical_record_id", lambda d: sum(c.isdigit() for c in d) >= 4)
    take(_GSTIN_RE, "gstin", gstin_valid)
    take(_PAN_RE, "pan")
    take(_EMAIL_RE, "email")
    take(_UPI_RE, "upi_id")
    take(_MOBILE_RE, "indian_mobile")
    return found


def split_findings(found: Dict[str, int]) -> tuple:
    """(personal_data_counts, secret_count)."""
    personal = {k: v for k, v in found.items() if k in PERSONAL_CATEGORIES}
    return personal, found.get(SECRET_CATEGORY, 0)


def describe_findings(found: Dict[str, int]) -> str:
    return ", ".join(f"{k} ×{v}" for k, v in sorted(found.items())) or "none"


# --------------------------------------------------------------------------
# Cost
# --------------------------------------------------------------------------
def compute_cost(usage: Usage, price: Optional[Price]) -> Optional[float]:
    """USD cost, or None when price or token usage is unknown (never 0 by default)."""
    if price is None or not usage.known:
        return None
    cached_rate = price.cached_input if price.cached_input is not None else price.input
    total = (
        (usage.uncached_input or 0) * price.input
        + usage.cached_input * cached_rate
        + (usage.output or 0) * price.output
    )
    return total / 1_000_000


def estimate_monthly_cost(requests_per_month: float, input_tokens: float, output_tokens: float,
                          input_price: float, output_price: float, cached_fraction: float = 0.0,
                          cached_input_price: Optional[float] = None,
                          pass_rate: Optional[float] = None) -> Dict[str, Any]:
    """Planning estimate from per-request averages and USD-per-million prices.

    cached_fraction is the share of input tokens billed at the cached rate. When
    pass_rate is given, cost per accepted result assumes failures are retried
    until one passes (expected attempts = 1 / pass_rate).
    """
    requests_per_month = number_in_range(requests_per_month, "requests_per_month", 0, 1e12)
    input_tokens = number_in_range(input_tokens, "input_tokens", 0, 1e8)
    output_tokens = number_in_range(output_tokens, "output_tokens", 0, 1e8)
    input_price = number_in_range(input_price, "input_price", 0, 10_000)
    output_price = number_in_range(output_price, "output_price", 0, 10_000)
    cached_fraction = number_in_range(cached_fraction, "cached_fraction", 0, 1)
    if cached_fraction and cached_input_price is None:
        raise ConfigError("cached_input_price is required when cached_fraction is above 0.")
    cached_rate = input_price if cached_input_price is None else number_in_range(
        cached_input_price, "cached_input_price", 0, 10_000)
    per_request = (input_tokens * (1 - cached_fraction) * input_price
                   + input_tokens * cached_fraction * cached_rate
                   + output_tokens * output_price) / 1_000_000
    result: Dict[str, Any] = {
        "cost_per_request_usd": per_request,
        "monthly_cost_usd": per_request * requests_per_month,
        "assumptions": [
            "Token charges only: tools, storage, batch discounts, tiered pricing and taxes are excluded.",
            "Prices are whatever was supplied; confirm them on the provider's official pricing page.",
        ],
    }
    if pass_rate is not None:
        pass_rate = number_in_range(pass_rate, "pass_rate", 0.000001, 1)
        result["cost_per_accepted_result_usd"] = per_request / pass_rate
        result["monthly_cost_with_retries_usd"] = per_request * requests_per_month / pass_rate
        result["assumptions"].append("Failed requests are retried until one passes (1 / pass_rate attempts).")
    for key, value in result.items():  # drop floating-point noise such as 2.6999999999999997
        if isinstance(value, float):
            result[key] = round(value, 10)
    return result


# --------------------------------------------------------------------------
# HTTP
# --------------------------------------------------------------------------
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise ModelCallError(f"Refused HTTP {code} redirect (credentials are never forwarded).")


_OPENER = urllib.request.build_opener(_NoRedirect())


def _read_key(candidate: Candidate) -> Optional[str]:
    if candidate.api_key_env is None:
        return None
    value = os.environ.get(candidate.api_key_env, "").strip()
    if not value:
        raise ModelCallError(f"Environment variable {candidate.api_key_env} is not set.")
    return value


def _scrub(text: str, secret: Optional[str]) -> str:
    # Redact first: truncating first could cut the secret in two and leave its first part in the message.
    if not secret:
        return text[:500]
    text = text.replace(secret, "[redacted]")
    # The text may itself be cut short (only the first part of an error body is read), ending in the
    # first part of the key. Mask the longest such ending of 6+ characters.
    for size in range(min(len(secret) - 1, len(text)), 5, -1):
        if text.endswith(secret[:size]):
            text = text[: -size] + "[redacted]"
            break
    return text[:500]


def _post_json(url: str, headers: Dict[str, str], body: Dict[str, Any], timeout: float,
               secret: Optional[str]) -> tuple:
    """POST JSON and return (response object, retries, seconds the final attempt took). The time excludes
    earlier failed attempts and the waits between them, so retries do not inflate reported latency."""
    data = json.dumps(body).encode("utf-8")
    retries = 0
    while True:
        request = urllib.request.Request(url, data=data, method="POST")
        request.add_header("Content-Type", "application/json")
        for name, value in headers.items():
            request.add_unredirected_header(name, value)
        attempt_started = time.perf_counter()
        try:
            with _OPENER.open(request, timeout=timeout) as response:
                payload = response.read(MAX_RESPONSE_BYTES + 1)
            elapsed = time.perf_counter() - attempt_started
            if len(payload) > MAX_RESPONSE_BYTES:
                raise ModelCallError("Response exceeded the 10 MiB limit.")
            text = payload.decode("utf-8")
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                raise
            except (ValueError, RecursionError):  # e.g. a number too long to convert, or nesting too deep
                raise ModelCallError("Provider returned JSON that could not be read.") from None
            if not isinstance(parsed, dict):
                raise ModelCallError("Provider returned JSON that is not an object.")
            return parsed, retries, elapsed
        except urllib.error.HTTPError as exc:
            status = exc.code
            try:
                detail = _scrub(exc.read(2000).decode("utf-8", "replace"), secret)
            except (OSError, http.client.HTTPException, ValueError):
                detail = "(error body could not be read)"  # the connection failed after the status line
            if (status == 429 or status >= 500) and retries < MAX_RETRIES:
                wait = 2.0 ** retries
                retry_after = exc.headers.get("Retry-After") if exc.headers else None
                if retry_after and retry_after.strip().isdigit():
                    wait = float(retry_after.strip())
                time.sleep(min(wait, MAX_RETRY_WAIT_S))
                retries += 1
                continue
            raise ModelCallError(f"HTTP {status}: {detail}",
                                 kind=RATE_LIMITED if status == 429 else "error") from None
        except urllib.error.URLError as exc:
            raise ModelCallError(f"Network error: {_scrub(str(exc.reason), secret)}") from None
        except json.JSONDecodeError:
            raise ModelCallError("Provider returned non-JSON content.") from None
        except (OSError, http.client.HTTPException) as exc:
            # A timeout or dropped connection while reading the response is not wrapped in URLError.
            detail = _scrub(f"{type(exc).__name__}: {exc}".rstrip(": "), secret)
            raise ModelCallError(f"Network error: {detail}") from None
        except UnicodeDecodeError:
            raise ModelCallError("Provider returned content that is not valid UTF-8.") from None
        except ValueError:
            # Raised while the request is built, e.g. a key or URL with characters a header cannot carry.
            # The exception text can contain the key, so it is not included.
            raise ModelCallError("Could not build the request: check the API key and base_url for "
                                 "unusual characters (for example a pasted smart quote).") from None


# --------------------------------------------------------------------------
# Provider adapters
# --------------------------------------------------------------------------
def _int_or_none(value: Any) -> Optional[int]:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def call_model(candidate: Candidate, prompt: str, settings: Settings) -> CallResult:
    """Send one prompt and return text, normalized usage, and latency. Every provider-side failure,
    including a reply whose fields have the wrong type, is a ModelCallError."""
    try:
        return _call_model(candidate, prompt, settings)
    except (AttributeError, KeyError, IndexError, TypeError):
        raise ModelCallError("Provider reply has an unexpected shape (a field has the wrong type).") from None


def _call_model(candidate: Candidate, prompt: str, settings: Settings) -> CallResult:
    key = _read_key(candidate)
    if candidate.provider == "anthropic":
        body: Dict[str, Any] = {
            "model": candidate.model,
            "max_tokens": settings.max_output_tokens,
            "messages": [{"role": "user", "content": prompt}],
        }
        if settings.system:
            body["system"] = settings.system
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
        headers = {"x-api-key": key or "", "anthropic-version": ANTHROPIC_VERSION}
        data, retries, took = _post_json(f"{candidate.base_url}/v1/messages", headers, body, settings.timeout_s, key)
        blocks = data.get("content") if isinstance(data, dict) else None
        text = "".join(b.get("text", "") for b in blocks or [] if isinstance(b, dict) and b.get("type") == "text")
        u = data.get("usage") or {}
        usage = Usage(_int_or_none(u.get("input_tokens")), _int_or_none(u.get("cache_read_input_tokens")) or 0,
                      _int_or_none(u.get("output_tokens")))
        finish = data.get("stop_reason")
    elif candidate.provider == "gemini":
        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"maxOutputTokens": settings.max_output_tokens},
        }
        if settings.system:
            body["systemInstruction"] = {"parts": [{"text": settings.system}]}
        if settings.temperature is not None:
            body["generationConfig"]["temperature"] = settings.temperature
        model_path = urllib.parse.quote(candidate.model, safe="")
        url = f"{candidate.base_url}/v1beta/models/{model_path}:generateContent"
        data, retries, took = _post_json(url, {"x-goog-api-key": key or ""}, body, settings.timeout_s, key)
        cands = data.get("candidates") or []
        first = cands[0] if cands and isinstance(cands[0], dict) else {}
        parts = (first.get("content") or {}).get("parts") or []
        text = "".join(p.get("text", "") for p in parts if isinstance(p, dict) and not p.get("thought"))
        u = data.get("usageMetadata") or {}
        prompt_tokens = _int_or_none(u.get("promptTokenCount"))
        cached = _int_or_none(u.get("cachedContentTokenCount")) or 0
        visible = _int_or_none(u.get("candidatesTokenCount")) or 0
        thoughts = _int_or_none(u.get("thoughtsTokenCount")) or 0
        usage = Usage(None if prompt_tokens is None else max(prompt_tokens - cached, 0), cached,
                      None if prompt_tokens is None else visible + thoughts)
        finish = first.get("finishReason")
    else:  # openai, openai_compatible (Chat Completions)
        body = {"model": candidate.model, "messages": []}
        if settings.system:
            body["messages"].append({"role": "system", "content": settings.system})
        body["messages"].append({"role": "user", "content": prompt})
        token_field = "max_completion_tokens" if candidate.provider == "openai" else "max_tokens"
        body[token_field] = settings.max_output_tokens
        if settings.temperature is not None:
            body["temperature"] = settings.temperature
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        data, retries, took = _post_json(f"{candidate.base_url}/v1/chat/completions", headers, body,
                                   settings.timeout_s, key)
        choices = data.get("choices") or []
        first = choices[0] if choices and isinstance(choices[0], dict) else {}
        text = (first.get("message") or {}).get("content") or ""
        u = data.get("usage") or {}
        prompt_tokens = _int_or_none(u.get("prompt_tokens"))
        cached = _int_or_none((u.get("prompt_tokens_details") or {}).get("cached_tokens")) or 0
        usage = Usage(None if prompt_tokens is None else max(prompt_tokens - cached, 0), cached,
                      _int_or_none(u.get("completion_tokens")))
        finish = first.get("finish_reason")
    latency = took * 1000
    text = text if isinstance(text, str) else ""
    if key and len(key) >= MIN_REDACTED_KEY_CHARS:  # a gateway that echoes the request must not get the key saved
        text = text.replace(key, "[redacted]")
    result = CallResult(text=text, usage=usage, latency_ms=latency,
                        retries=retries, raw_finish=finish if isinstance(finish, str) else None)
    if not usage.known:
        result.notes.append("provider did not report token usage; cost unknown")
    if usage.cached_input and candidate.price and candidate.price.cached_input is None:
        result.notes.append("cached tokens billed at full input price (no cached price supplied)")
    return result
