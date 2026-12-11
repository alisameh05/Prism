"""Deterministic HTTP request feature extraction and fitted z-score preprocessor."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import html
import math
import re
from typing import Any, Callable, Mapping, Sequence
from urllib.parse import unquote_plus

import numpy as np

from core.contracts import (
    ArtifactValidationError,
    SUPPORTED_FEATURE_SCHEMA_VERSION,
    SUPPORTED_FEATURE_SCHEMA_VERSIONS,
    is_exact_int,
)
from core.request_parser import parse_http_request


FEATURE_NAMES_V1: tuple[str, ...] = (
    "request_length",
    "line_count",
    "endpoint_length",
    "query_length",
    "body_length",
    "header_count",
    "param_count",
    "method_get",
    "method_post",
    "method_put",
    "method_delete",
    "method_other",
    "digit_ratio",
    "uppercase_ratio",
    "whitespace_ratio",
    "non_ascii_count",
    "url_encoding_count",
    "url_encoding_ratio",
    "char_entropy",
    "count_single_quote",
    "count_double_quote",
    "count_lt",
    "count_gt",
    "count_semicolon",
    "count_pipe",
    "count_ampersand",
    "count_dollar",
    "count_dot_dot",
    "count_slash",
    "count_backslash",
    "count_percent",
    "count_lparen",
    "count_rparen",
    "count_lbrace",
    "count_rbrace",
    "count_equals",
)

_URL_ENCODING_RE = re.compile(r"%[0-9a-fA-F]{2}")


def _shannon_entropy(text: str) -> float:
    total = len(text)
    if total == 0:
        return 0.0
    counts = Counter(text)
    entropy = 0.0
    for count in counts.values():
        prob = count / total
        entropy -= prob * math.log2(prob)
    return entropy


def _extract_v1(request_text: str) -> np.ndarray:
    """Schema v1: 36 raw length, ratio and character-count features on the undecoded text."""

    parsed = parse_http_request(request_text)
    total_len = len(request_text)
    denom = float(max(1, total_len))
    line_count = float(request_text.count("\n") + 1) if total_len > 0 else 0.0

    endpoint = parsed.endpoint or ""
    endpoint_len = float(len(endpoint))
    if "?" in endpoint:
        _, query = endpoint.split("?", 1)
    else:
        query = ""
    query_len = float(len(query))
    body_len = float(len(parsed.body))
    header_count = float(len(parsed.headers))

    param_source = f"{query}&{parsed.body}" if query or parsed.body else ""
    param_count = float(endpoint.count("?") + param_source.count("&") + param_source.count("="))

    method = parsed.method
    method_get = 1.0 if method == "GET" else 0.0
    method_post = 1.0 if method == "POST" else 0.0
    method_put = 1.0 if method == "PUT" else 0.0
    method_delete = 1.0 if method == "DELETE" else 0.0
    method_other = 1.0 if method not in {"GET", "POST", "PUT", "DELETE"} else 0.0

    digit_count = sum(1 for ch in request_text if ch.isdigit())
    upper_count = sum(1 for ch in request_text if "A" <= ch <= "Z")
    ws_count = sum(1 for ch in request_text if ch.isspace())
    non_ascii_count = float(sum(1 for ch in request_text if ord(ch) > 127))
    url_encoding_count = float(len(_URL_ENCODING_RE.findall(request_text)))

    values = (
        float(total_len),
        line_count,
        endpoint_len,
        query_len,
        body_len,
        header_count,
        param_count,
        method_get,
        method_post,
        method_put,
        method_delete,
        method_other,
        digit_count / denom,
        upper_count / denom,
        ws_count / denom,
        non_ascii_count,
        url_encoding_count,
        (url_encoding_count * 3.0) / denom,
        _shannon_entropy(request_text),
        float(request_text.count("'")),
        float(request_text.count('"')),
        float(request_text.count("<")),
        float(request_text.count(">")),
        float(request_text.count(";")),
        float(request_text.count("|")),
        float(request_text.count("&")),
        float(request_text.count("$")),
        float(request_text.count("..")),
        float(request_text.count("/")),
        float(request_text.count("\\")),
        float(request_text.count("%")),
        float(request_text.count("(")),
        float(request_text.count(")")),
        float(request_text.count("{")),
        float(request_text.count("}")),
        float(request_text.count("=")),
    )
    return np.asarray(values, dtype=np.float64)


FEATURE_NAMES_V2: tuple[str, ...] = (
    # Structure (log1p of lengths and counts, so short manual requests stay in range).
    "log_request_length",
    "log_line_count",
    "log_endpoint_length",
    "log_query_length",
    "log_body_length",
    "log_header_count",
    "log_param_count",
    "method_get",
    "method_post",
    "method_put",
    "method_delete",
    "method_other",
    # Character mix.
    "digit_ratio",
    "uppercase_ratio",
    "whitespace_ratio",
    "log_non_ascii_count",
    "log_url_encoding_count",
    "url_encoding_ratio",
    "char_entropy",
    "decode_layers",
    # Special characters, counted after URL and HTML decoding (log1p).
    "log_single_quote",
    "log_double_quote",
    "log_lt",
    "log_gt",
    "log_semicolon",
    "log_pipe",
    "log_ampersand",
    "log_dollar",
    "log_dot_dot",
    "log_slash",
    "log_backslash",
    "log_percent",
    "log_lparen",
    "log_rparen",
    "log_lbrace",
    "log_rbrace",
    "log_equals",
    "log_backtick",
    "log_hash",
    # Attack vocabulary, matched on the decoded, lowercased request without its method token (log1p).
    "log_sql_keyword",
    "log_sql_tautology",
    "log_sql_comment",
    "log_xss_tag",
    "log_xss_script",
    "log_traversal_sequence",
    "log_sensitive_path",
    "log_shell_command",
    "log_shell_substitution",
    "log_template_marker",
    "log_url_scheme",
    "log_internal_host",
    "log_code_exec_call",
    "log_xml_entity",
    # One count over every vocabulary group, so a tree can flag a payload type its training rows never showed.
    "log_attack_vocab_total",
)

_MAX_DECODE_LAYERS = 3
_LEADING_METHOD_RE = re.compile(r"^\s*[a-z]{3,10}\s+")
_V2_PATTERNS: tuple[re.Pattern[str], ...] = (
    # sql_keyword
    re.compile(
        r"\b(?:select|union|insert\s+into|update\s+\w+\s+set|delete\s+from|drop\s+(?:table|database)|"
        r"from\s+\w+|where\s+\w+|having|order\s+by|group\s+by|sleep|benchmark|waitfor\s+delay|"
        r"extractvalue|updatexml|xmltype|information_schema|concat|load_file|into\s+outfile|pg_sleep|dual)\b"
    ),
    # sql_tautology
    re.compile(
        r"['\"`)]\s*(?:or|and|\|\||&&)\s*['\"`(\d]|\b(?:or|and)\s+\d+\s*[=<>]\s*\d+|"
        r"\b(?:or|and)\s+['\"]?\w+['\"]?\s*=\s*['\"]?\w+['\"]?\s*(?:--|#|/\*|$)|'\s*=\s*'"
    ),
    # sql_comment
    re.compile(r"(?:--(?:\s|$|['\")])|/\*|\*/|;\s*--)", re.MULTILINE),
    # xss_tag
    re.compile(
        r"<\s*/?\s*(?:script|img|svg|iframe|frame|body|object|embed|video|audio|details|math|style|link|meta|"
        r"marquee|isindex|form|input|base|a)\b"
    ),
    # xss_script
    re.compile(
        r"\bon[a-z]{3,20}\s*=|javascript\s*:|vbscript\s*:|\b(?:alert|prompt|confirm)\s*\(|"
        r"document\s*\.\s*(?:cookie|location|domain|write)|window\s*\.\s*location|fromcharcode|"
        r"\bsrcdoc\s*=|\bexpression\s*\("
    ),
    # traversal_sequence
    re.compile(r"\.\.[\\/]|[\\/]\.\."),
    # sensitive_path
    re.compile(
        r"/etc/(?:passwd|shadow|hosts|group|issue)|win\.ini|boot\.ini|system32|/proc/self|web-inf|"
        r"\.htaccess|\.htpasswd|/bin/(?:sh|bash)|\.ssh/|id_rsa"
    ),
    # shell_command
    re.compile(
        r"(?:;|\||&&|\|\||`|\$\(|\n)\s*(?:cat|ls|id|whoami|uname|wget|curl|nc|ncat|netcat|ping|sleep|bash|sh|"
        r"cmd(?:\.exe)?|powershell|echo|nslookup|dir|type|rm|chmod|python\d?|perl|php|ifconfig|ipconfig|"
        r"net\s+user|timeout)\b"
    ),
    # shell_substitution
    re.compile(r"`[^`\n]{1,120}`|\$\([^)\n]{1,120}\)"),
    # template_marker
    re.compile(r"\{\{|\}\}|\{%|%\}|\$\{|#\{|<%=?|\[\[|\]\]"),
    # url_scheme
    re.compile(r"\b(?:https?|ftp|file|gopher|dict|ldap|php|jar|netdoc|expect|data)://"),
    # internal_host
    re.compile(
        r"(?:localhost|127\.\d{1,3}\.\d{1,3}\.\d{1,3}|0\.0\.0\.0|169\.254\.169\.254|\[::1?\]|"
        r"metadata\.google\.internal|\b10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3})"
    ),
    # code_exec_call
    re.compile(
        r"\b(?:phpinfo|system|exec|shell_exec|passthru|popen|proc_open|eval|assert|base64_decode|"
        r"__import__|getruntime|processbuilder|require|include|file_get_contents|unserialize)\s*\("
    ),
    # xml_entity
    re.compile(r"<!entity|<!doctype|<\?xml"),
)
_V2_CHARS: tuple[str, ...] = (
    "'", '"', "<", ">", ";", "|", "&", "$", "..", "/", "\\", "%", "(", ")", "{", "}", "=", "`", "#",
)


def _decode_layers(text: str) -> tuple[str, int]:
    """URL-decode up to three times (stopping when stable), then HTML-unescape once."""

    layers = 0
    current = text
    for _ in range(_MAX_DECODE_LAYERS):
        decoded = unquote_plus(current, errors="replace")
        if decoded == current:
            break
        current = decoded
        layers += 1
    unescaped = html.unescape(current)
    if unescaped != current:
        layers += 1
    return unescaped, layers


def _extract_v2(request_text: str) -> np.ndarray:
    """Schema v2: log-scaled structure, decoded character counts and attack vocabulary counts."""

    request_text = request_text.replace("\r\n", "\n")
    v1 = _extract_v1(request_text)
    decoded, layers = _decode_layers(request_text)
    lowered = _LEADING_METHOD_RE.sub("", decoded.lower(), count=1)

    structure = np.log1p(v1[0:7])
    methods = v1[7:12]
    mix = (
        v1[12],
        v1[13],
        v1[14],
        math.log1p(v1[15]),
        math.log1p(v1[16]),
        v1[17],
        v1[18],
        float(layers),
    )
    chars = [math.log1p(decoded.count(token)) for token in _V2_CHARS]
    vocab_counts = [len(pattern.findall(lowered)) for pattern in _V2_PATTERNS]
    vocab = [math.log1p(count) for count in vocab_counts] + [math.log1p(sum(vocab_counts))]
    return np.concatenate((structure, methods, np.asarray(mix + tuple(chars) + tuple(vocab), dtype=np.float64)))


# ---------------------------------------------------------------------------------------------------------------
# Schema v3: same 54 names and order as v2, but the attack vocabulary is matched on the request's payload surface
# (target, body, cookies and free-form header values) rather than on the whole text, and the comment, template and
# URL patterns need paired or well-placed syntax. Header grammar such as ``Accept: */*`` or ``Referer: http://h/``
# is therefore no longer evidence. Structure, character-mix and character-count features are unchanged.
# ---------------------------------------------------------------------------------------------------------------

FEATURE_NAMES_V3: tuple[str, ...] = FEATURE_NAMES_V2

_TOKEN = r"[a-z0-9.+_*-]+"
_ACCEPT_ELEMENT = rf"{_TOKEN}(?:/{_TOKEN})?(?:\s*;\s*{_TOKEN}=(?:{_TOKEN}|\"[a-z0-9 .+_*/-]*\"))*"
_ACCEPT_RE = re.compile(rf"(?!.*--)\s*{_ACCEPT_ELEMENT}(?:\s*,\s*{_ACCEPT_ELEMENT})*\s*", re.IGNORECASE)
_HOST_RE = re.compile(r"(?:[a-z0-9.-]+|\[[0-9a-f:.]+\])(?::\d{1,5})?", re.IGNORECASE)
_ORIGIN_RE = re.compile(
    r"[a-z][a-z0-9+.-]*://(?:[a-z0-9.-]+|\[[0-9a-f:.]+\])(?::\d{1,5})?(?P<rest>[/?#].*)?", re.IGNORECASE | re.DOTALL,
)
_BOUNDARY_RE = re.compile(r"boundary=\"?([^;\s\"]{1,70})", re.IGNORECASE)
_SURFACE_SEPARATOR = "\n"

_BLOCK_COMMENT_RE = re.compile(r"/\*.{0,200}?\*/")
_VERSIONED_COMMENT_RE = re.compile(r"/\*!\d*(.{0,200}?)\*/")

_V3_SQL_COMMENT = re.compile(
    r"(?<=[^\s-])--(?=\s|$|['\")+])|(?<=\s)--(?!-)[\s+-]*(?=$|[&;'\")\n])|['\")]\s*--|;\s*--|['\")]\s*#|"
    r"/\*.{0,200}?\*/|['\")]\s*/\*", re.MULTILINE,
)
_V3_TEMPLATE_MARKER = re.compile(
    r"\{\{.{0,120}?\}\}|\$\{.{0,120}?\}|\{%.{0,120}?%\}|<%.{0,120}?%>|#\{.{0,120}?\}|<#(?:assign|if|list|include)\b|"
    r"\[\[[^\]\n]{0,120}?(?:\$\{|\*\{|[*+]|\.\w+\()[^\]\n]{0,120}?\]\]"
)
_V3_URL_SCHEME = re.compile(
    r"\b(?:https?|ftp|file|gopher|dict|ldap|php|jar|netdoc|expect|data)://|(?<=[=\"'?&])//[a-z0-9.\[-]"
)
_V3_INTERNAL_HOST = re.compile(
    _V2_PATTERNS[11].pattern[:-1] + r"|\b(?:2130706433|0x7f[0-9a-f]{6}|0177\.0+\.0+\.0*1)\b)"
)
assert _V2_PATTERNS[11].pattern.endswith(")")
# Command names that are unambiguous after a separator or at the start of a line, and names that are also ordinary
# words or cookie and parameter names, which only count after a symbolic separator and never before ``=`` or ``:``.
_SHELL_STRONG = (
    r"cat|ls|id|whoami|uname|wget|curl|nc|ncat|netcat|ping|sleep|bash|sh|cmd(?:\.exe)?|powershell|echo|nslookup|dir|type|"
    r"rm|chmod|python\d?|perl|php|ifconfig|ipconfig|net\s+user|timeout|"
    r"hostname|uptime|printenv|netstat|tasklist|systeminfo|lsof|nmap|telnet|certutil|bitsadmin|crontab|useradd|"
    r"traceroute|tracert|mshta|rundll32|regsvr32|wscript|cscript|killall"
)
_SHELL_LOOSE = (
    r"ps|env|pwd|ss|ip\s+(?:a|addr|route|link)|find|grep|head|tail|kill|date|df|du|mount|tar|more|less|ssh|scp|ftp|"
    r"mkdir|zip|unzip|xargs|awk|nl|tee|node|java|ruby|route|arp|base64"
)
_V3_SHELL_COMMAND = re.compile(
    rf"(?:;|\||&|`|\$\(|\n)\s*(?:{_SHELL_STRONG})\b(?![=:])|(?:;|\||&&|`|\$\()\s*(?:{_SHELL_LOOSE})\b(?![=:])"
)
# SQL keywords that need SQL structure, so prose such as "select a plan from the list where possible" does not count.
_V3_SQL_KEYWORD = re.compile(
    r"\bselect\s+(?:\*|distinct\b|top\s+\d|null\b|\d|@@|[\w.`\"]+\s*\(|[\w.`\"]+\s*,)|"
    r"\bunion\s+(?:all\s+)?select\b|\binsert\s+into\b|\bupdate\s+\w+\s+set\b|\bdelete\s+from\b|"
    r"\bdrop\s+(?:table|database)\b|\b(?:where|having)\s+[\w.'\"`()]+\s*(?:=|<|>|like\b|in\b|between\b|is\b)|"
    r"\border\s+by\s+\d|\bgroup\s+by\s+[\w,.]+\s+having\b|\b(?:sleep|benchmark|concat|extractvalue|updatexml)\s*\(|"
    r"\bwaitfor\s+delay\b|\bxmltype\b|\binformation_schema\b|\bload_file\b|\binto\s+outfile\b|\bpg_sleep\b|\bdual\b"
)
_V3_CODE_EXEC = re.compile(
    _V2_PATTERNS[12].pattern[:-6] + r"|create_function|call_user_func(?:_array)?|pcntl_exec|execfile|child_process)\s*\("
)
assert _V2_PATTERNS[12].pattern.endswith(r")\s*\(")

_V3_PATTERNS: tuple[re.Pattern[str], ...] = (
    _V3_SQL_KEYWORD, _V2_PATTERNS[1], _V3_SQL_COMMENT, _V2_PATTERNS[3], _V2_PATTERNS[4], _V2_PATTERNS[5],
    _V2_PATTERNS[6], _V3_SHELL_COMMAND, _V2_PATTERNS[8], _V3_TEMPLATE_MARKER, _V3_URL_SCHEME, _V3_INTERNAL_HOST,
    _V3_CODE_EXEC, _V2_PATTERNS[13],
)


def _header_value_for_surface(name: str, value: str, boundary: str | None) -> str | None:
    """The part of one header value that can carry payload text, or None when it is only header grammar."""

    lowered = name.lower()
    if lowered.startswith("accept") and _ACCEPT_RE.fullmatch(value):
        return None
    if lowered == "host" and _HOST_RE.fullmatch(value):
        return None
    if lowered in ("referer", "origin"):
        match = _ORIGIN_RE.fullmatch(value)
        if match is not None:
            return match.group("rest") or None
    return value


def _payload_surface(request_text: str) -> str:
    """Request target, body and header values with well-formed header grammar removed."""

    parsed = parse_http_request(request_text)
    if parsed.endpoint is None:
        return request_text
    boundary = None
    for name, value in parsed.headers:
        if name.lower() == "content-type":
            found = _BOUNDARY_RE.search(value)
            boundary = found.group(1) if found else None
    parts = [parsed.endpoint]
    for name, value in parsed.headers:
        kept = _header_value_for_surface(name, value, boundary)
        if kept:
            parts.append(kept)
    body = parsed.body
    if boundary:
        markers = (f"--{boundary}", f"--{boundary}--")
        body = "\n".join(line for line in body.split("\n") if line.rstrip("\r") not in markers)
    if body:
        parts.append(body)
    return _SURFACE_SEPARATOR.join(parts)


def _normalise_sql_comments(text: str) -> str:
    """Expose keywords hidden by inline comments: ``1/**/union/**/select`` and ``/*!50000select*/``."""

    return _BLOCK_COMMENT_RE.sub(" ", _VERSIONED_COMMENT_RE.sub(r" \1 ", text))


def _extract_v3(request_text: str) -> np.ndarray:
    """Schema v3: v2 structure and character features with vocabulary counted on the payload surface."""

    request_text = request_text.replace("\r\n", "\n")
    base = _extract_v2(request_text)
    surface, _ = _decode_layers(_payload_surface(request_text))
    lowered = surface.lower()
    keyword_text = _normalise_sql_comments(lowered)
    counts = []
    for index, pattern in enumerate(_V3_PATTERNS):
        counts.append(len(pattern.findall(lowered if index in (2, 9) else keyword_text)))
    vocab = [math.log1p(count) for count in counts] + [math.log1p(sum(counts))]
    first_vocab = FEATURE_NAMES_V2.index("log_sql_keyword")
    return np.concatenate((base[:first_vocab], np.asarray(vocab, dtype=np.float64)))


_FEATURE_SCHEMAS: dict[int, tuple[tuple[str, ...], Callable[[str], np.ndarray]]] = {
    1: (FEATURE_NAMES_V1, _extract_v1),
    2: (FEATURE_NAMES_V2, _extract_v2),
    3: (FEATURE_NAMES_V3, _extract_v3),
}
assert set(_FEATURE_SCHEMAS) == set(SUPPORTED_FEATURE_SCHEMA_VERSIONS)

# Names for the schema that new fits produce.
FEATURE_NAMES: tuple[str, ...] = _FEATURE_SCHEMAS[SUPPORTED_FEATURE_SCHEMA_VERSION][0]


def _schema(schema_version: int) -> tuple[tuple[str, ...], Callable[[str], np.ndarray]]:
    try:
        return _FEATURE_SCHEMAS[schema_version]
    except (KeyError, TypeError):
        raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Feature schema version is not supported.") from None


def feature_names_for(schema_version: int) -> tuple[str, ...]:
    """Ordered feature names of a supported feature schema version."""

    return _schema(schema_version)[0]


def extract_raw_features(request_text: str, *, schema_version: int = SUPPORTED_FEATURE_SCHEMA_VERSION) -> np.ndarray:
    """Extract the ordered float64 raw feature vector of length F from request_text."""

    names, extractor = _schema(schema_version)
    vector = extractor(request_text)
    if vector.shape != (len(names),):
        raise AssertionError("Feature extractor returned the wrong length.")
    return vector


def extract_raw_feature_matrix(
    request_texts: Sequence[str], *, schema_version: int = SUPPORTED_FEATURE_SCHEMA_VERSION,
) -> np.ndarray:
    """Extract a 2D float64 matrix of raw features with shape (M, F)."""

    names, extractor = _schema(schema_version)
    if not request_texts:
        return np.empty((0, len(names)), dtype=np.float64)
    return np.vstack([extractor(text) for text in request_texts])


def _validate_float_vector(raw: Any, length: int, *, positive_only: bool = False) -> np.ndarray:
    if not isinstance(raw, list) or len(raw) != length:
        raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor vectors must match feature_names length.")
    parsed: list[float] = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor parameters must be numeric.")
        value = float(item)
        if not math.isfinite(value):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor parameters must be finite.")
        if positive_only and value <= 0.0:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor standard deviations must be positive.")
        parsed.append(value)
    return np.asarray(parsed, dtype=np.float64)


# Columns that are already on a small fixed scale are not standardised from schema v3 on: a column whose values
# are all 0 or 1 (method one-hots) or that is nonzero in under 10% of training rows (rare vocabulary and character
# counts). Standardising them turns a single legitimate hit into a z-score of 50 to 160 whenever training barely
# saw it. The rule reads only training data, and the stored mean 0 and std 1 keep the bundle format unchanged.
_SPARSE_NONZERO_SHARE = 0.10


def _passthrough_columns(matrix: np.ndarray) -> np.ndarray:
    binary = np.all((matrix == 0.0) | (matrix == 1.0), axis=0)
    sparse = np.mean(matrix != 0.0, axis=0) < _SPARSE_NONZERO_SHARE
    return binary | sparse


@dataclass(frozen=True)
class Preprocessor:
    """Frozen feature extractor and z-score normalizer shared by training and runtime."""

    feature_schema_version: int
    feature_names: tuple[str, ...]
    mean: np.ndarray
    std: np.ndarray

    @classmethod
    def fit(
        cls, train_texts: Sequence[str], *, schema_version: int = SUPPORTED_FEATURE_SCHEMA_VERSION,
    ) -> Preprocessor:
        """Fit mean and std on training texts only, guarding zero-variance features."""

        if not train_texts:
            raise ValueError("train_texts must be non-empty")
        names = feature_names_for(schema_version)
        matrix = extract_raw_feature_matrix(train_texts, schema_version=schema_version)
        mean = matrix.mean(axis=0)
        std = matrix.std(axis=0)
        std = np.where((~np.isfinite(std)) | (std <= 1e-12), 1.0, std)
        if schema_version >= 3:
            passthrough = _passthrough_columns(matrix)
            mean = np.where(passthrough, 0.0, mean)
            std = np.where(passthrough, 1.0, std)
        return cls(
            feature_schema_version=schema_version,
            feature_names=names,
            mean=mean.astype(np.float64, copy=False),
            std=std.astype(np.float64, copy=False),
        )

    def transform_one(self, request_text: str) -> np.ndarray:
        """Transform a single validated request into a standardized float64 vector (F,)."""

        raw = extract_raw_features(request_text, schema_version=self.feature_schema_version)
        return ((raw - self.mean) / self.std).astype(np.float64, copy=False)

    def transform(self, request_texts: Sequence[str]) -> np.ndarray:
        """Transform a batch of requests into a standardized float64 matrix (M, F)."""

        matrix = extract_raw_feature_matrix(request_texts, schema_version=self.feature_schema_version)
        return ((matrix - self.mean) / self.std).astype(np.float64, copy=False)

    def to_dict(self) -> dict[str, Any]:
        return {
            "feature_schema_version": self.feature_schema_version,
            "feature_names": list(self.feature_names),
            "mean": [float(v) for v in self.mean],
            "std": [float(v) for v in self.std],
        }

    @classmethod
    def from_dict(cls, payload: Any) -> Preprocessor:
        if not isinstance(payload, Mapping):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor must be a JSON object.")
        version = payload.get("feature_schema_version")
        if not is_exact_int(version):
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Feature schema version must be an integer.")
        if version not in SUPPORTED_FEATURE_SCHEMA_VERSIONS:
            raise ArtifactValidationError("UNSUPPORTED_SCHEMA_VERSION", "Feature schema version is not supported.")
        names = feature_names_for(version)

        raw_names = payload.get("feature_names")
        if not isinstance(raw_names, list) or tuple(raw_names) != names:
            raise ArtifactValidationError("SHARED_ARTIFACT_INVALID", "Preprocessor feature_names do not match the frozen feature schema.")

        feature_count = len(names)
        mean = _validate_float_vector(payload.get("mean"), feature_count, positive_only=False)
        std = _validate_float_vector(payload.get("std"), feature_count, positive_only=True)
        return cls(
            feature_schema_version=version,
            feature_names=names,
            mean=mean,
            std=std,
        )
