"""Keep provider credentials out of serialized results and evidence."""
import re
import math
from urllib.parse import quote, quote_plus, urlsplit, urlunsplit

from mergemind.guard import SECRET_PATTERNS, _encoded_variants, _env_secrets

REDACTED = "[redacted]"
_FIELD = re.compile(
    r"(?:authorization|auth|.*token[s]?|.*secret[s]?|.*credential[s]?|.*password[s]?|"
    r"(?:.*api|private|access|signing|ssh)key[s]?|key[s]?|(?:set)?cookie[s]?|"
    r"headers|env|environmentvariables|buildenv|dsn|connectionstring)"
)
_LABEL = re.compile(
    r"""(?i)(\b(?:api[_ -]?key|access[_ -]?token|token|password|passwd|secret|authorization|cookie)"""
    r"""["']?\s*[:=]\s*)(?:"[^"]*"|'[^']*'|(?:bearer|basic)\s+[^\s,;}]+|[^\s,;}]+)"""
)
_AUTH = re.compile(r"(?i)\b(?:bearer|basic)\s+[a-z0-9._~+/=-]+")
_URL = re.compile(r"""\bhttps?://[^\s<>"']+""", re.IGNORECASE)


def credential_field(name: str) -> bool:
    return bool(_FIELD.fullmatch(re.sub(r"[^a-z0-9]", "", name.casefold())))


def _sanitize_url(match: re.Match) -> str:
    try:
        url = urlsplit(match[0])
        if url.username or url.password:
            return REDACTED
        return urlunsplit((url.scheme, url.netloc, url.path, "", ""))
    except ValueError:
        return REDACTED


class Redactor:
    def __init__(self, key: str | None):
        secrets = set(_env_secrets())
        if key:
            secrets.add(key)
        variants = {value for secret in secrets for value in (
            secret, quote(secret, safe=""), quote_plus(secret), *_encoded_variants(secret)
        )}
        self._secrets = sorted(variants, key=len, reverse=True)

    def text(self, value: str) -> str:
        for secret in self._secrets:
            value = value.replace(secret, REDACTED)
        if "PRIVATE KEY-----" in value:
            return REDACTED
        value = _URL.sub(_sanitize_url, value)
        value = _LABEL.sub(lambda m: m[1] + REDACTED, value)
        value = _AUTH.sub(REDACTED, value)
        for pattern in SECRET_PATTERNS:
            value = pattern.sub(REDACTED, value)
        return value

    def json(self, value, depth: int = 0):
        if depth >= 48:
            return REDACTED
        if isinstance(value, str):
            return self.text(value)
        if isinstance(value, list):
            if len(value) == 2 and isinstance(value[0], str) and credential_field(value[0]):
                return [self.text(value[0]), REDACTED]
            return [self.json(item, depth + 1) for item in value]
        if isinstance(value, dict):
            return {
                self.text(key): REDACTED if credential_field(key) else self.json(item, depth + 1)
                for key, item in value.items()
            }
        if isinstance(value, float) and not math.isfinite(value):
            return None
        return value
