import json
from pathlib import Path
from kapso_python.webhooks import verify
import os

import pytest

FIXTURES = Path(__file__).parent / "fixtures" 

from dotenv import load_dotenv
load_dotenv()

# Synthetic case: always runs, even on a fresh clone without captured fixtures.
# Known answer: HMAC-SHA256 hex of SYNTHETIC_BODY with SYNTHETIC_SECRET (format confirmed by the real fixture).
SYNTHETIC_BODY = b'{"message":{"id":"wamid.TEST","type":"text","text":{"body":"hola"}}}'
SYNTHETIC_SECRET = "test-secret"
SYNTHETIC_SIGNATURE = "72eb05b79b65a9399181ad94c9d5807d201e72ae2b0dd9fd68dccfee92b63d89"


def load_fixture(name: str) -> tuple[bytes, dict]:
    """A real captured delivery. Captures are gitignored (private), so skip when missing."""
    body_path = FIXTURES / f"{name}.body"
    if not body_path.exists():
        pytest.skip(f"fixture {name} not captured on this machine")
    return body_path.read_bytes(), json.loads((FIXTURES / f"{name}.headers.json").read_text())


REAL = "20261128-234941-659203"


def test_synthetic_valid_signature():
    assert verify(SYNTHETIC_BODY, SYNTHETIC_SIGNATURE, SYNTHETIC_SECRET) is True


def test_synthetic_tampered_body():
    assert verify(SYNTHETIC_BODY.replace(b"hola", b"hole"), SYNTHETIC_SIGNATURE, SYNTHETIC_SECRET) is False


@pytest.fixture
def secret():
    value = os.getenv("WEBHOOK_SECRET")
    if not value:
        pytest.skip("WEBHOOK_SECRET not set (add it to .env)")
    return value

@pytest.fixture
def bad_secret():
    return "123456789213456798"

def corrupt_bytes(raw_bytes: bytes):
    tmp = bytearray(raw_bytes)
    tmp[0] ^= 1
    return bytes(tmp)

def test_correct_case(secret):
    body, headers = load_fixture(REAL)
    signature_header = headers["x-webhook-signature"]

    assert verify(body, signature_header, secret) is True

def test_corrupt_fixture(secret):
    body, headers = load_fixture(REAL)
    corr_body = corrupt_bytes(body)

    signature_header = headers["x-webhook-signature"]

    assert verify(corr_body, signature_header, secret) is False

def test_bad_secret(bad_secret):
    body, headers = load_fixture(REAL)
    signature_header = headers["x-webhook-signature"]

    assert verify(body, signature_header, bad_secret) is False

def test_empty_headers(secret):
    body, _ = load_fixture(REAL)
    signature_header = None

    assert verify(body, signature_header, secret) is False

def test_non_ascii_headers(secret):
    body, _ = load_fixture(REAL)
    signature_header = "é" * 64  # same length as a real signature, but not ASCII

    assert verify(body, signature_header, secret) is False