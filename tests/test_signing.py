import os

from src import signing

VECTOR_BODY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "ingest-test-vector-body.json")
SECRET = "test-secret-NOT-for-production-0123456789"
TIMESTAMP = "1796760000"
NONCE = "0f1e2d3c4b5a69788796a5b4c3d2e1f0"


def _body():
    with open(VECTOR_BODY, "rb") as f:
        return f.read()


def test_vector_body_is_the_contract_file():
    body = _body()
    assert len(body) == 535
    assert signing.body_sha256(body) == "1c8b1685dbec70eb4ca57ad4de0c618fd2732c0beda94d735030eef2a062be33"


def test_vector_signature_matches_contract():
    assert signing.sign(SECRET, TIMESTAMP, NONCE, _body()) == (
        "a689f1b138504bd4550572e0702db6901683d385ce21bc6826f7d9d73c9f685d"
    )


def test_string_to_sign_has_no_trailing_newline():
    text = signing.string_to_sign(TIMESTAMP, NONCE, b"{}")
    assert text.split("\n")[:5] == ["TS1", TIMESTAMP, NONCE, "POST", "/api/snapshots"]
    assert not text.endswith("\n")


def test_wrong_signature_secret_or_body_is_refused():
    body = _body()
    good = signing.sign(SECRET, TIMESTAMP, NONCE, body)
    assert signing.signature_matches(SECRET, TIMESTAMP, NONCE, body, good)
    assert not signing.signature_matches("other-secret", TIMESTAMP, NONCE, body, good)
    assert not signing.signature_matches(SECRET, TIMESTAMP, NONCE, body + b" ", good)
    assert not signing.signature_matches(SECRET, TIMESTAMP, NONCE, body, "0" * 64)


def test_timestamp_window_and_formats():
    assert signing.timestamp_in_window("1000", 1300)
    assert not signing.timestamp_in_window("1000", 1301)
    assert not signing.timestamp_in_window("-5", 0)
    assert not signing.timestamp_in_window("12a", 12)
    assert signing.well_formed_nonce(NONCE)
    assert not signing.well_formed_nonce(NONCE.upper())
    assert not signing.well_formed_nonce(NONCE[:-1])
