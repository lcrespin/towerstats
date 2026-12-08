"""HMAC-SHA256 request signature of the ingest contract (docs/ingest-contract.md, §4)."""

import hashlib
import hmac
import re

SIGNATURE_VERSION = "TS1"
SIGNED_METHOD = "POST"
SIGNED_PATH = "/api/snapshots"
TIMESTAMP_TOLERANCE_SECONDS = 300
NONCE_RETENTION_SECONDS = 900

_NONCE_RE = re.compile(r"^[0-9a-f]{32}$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_TIMESTAMP_RE = re.compile(r"^[0-9]{1,12}$")


def body_sha256(body: bytes) -> str:
    return hashlib.sha256(body).hexdigest()


def string_to_sign(timestamp: str, nonce: str, body: bytes) -> str:
    """Signed string: lines joined by '\\n', no trailing newline. Path is the fixed contract path."""
    return "\n".join([SIGNATURE_VERSION, timestamp, nonce, SIGNED_METHOD, SIGNED_PATH, body_sha256(body)])


def sign(secret: str, timestamp: str, nonce: str, body: bytes) -> str:
    message = string_to_sign(timestamp, nonce, body).encode("utf-8")
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def signature_matches(secret: str, timestamp: str, nonce: str, body: bytes, signature: str) -> bool:
    """Constant-time comparison of the expected and given signatures."""
    expected = sign(secret, timestamp, nonce, body)
    return hmac.compare_digest(expected.encode("ascii"), (signature or "").encode("ascii", "replace"))


def well_formed_nonce(nonce: str) -> bool:
    return bool(nonce) and bool(_NONCE_RE.match(nonce))


def well_formed_signature(signature: str) -> bool:
    return bool(signature) and bool(_HEX64_RE.match(signature))


def timestamp_in_window(timestamp: str, now_epoch: float) -> bool:
    if not timestamp or not _TIMESTAMP_RE.match(timestamp):
        return False
    return abs(int(timestamp) - now_epoch) <= TIMESTAMP_TOLERANCE_SECONDS
