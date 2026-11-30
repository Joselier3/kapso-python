"""No personal data in committed fixtures, and the sanitizer that produces them is deterministic."""

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from conftest import DOCS, PUBLIC

sys.path.insert(0, str(Path(__file__).parents[1] / "scripts"))
from sanitize_fixture import KEEP_HEADERS, is_safe, sanitize_all  # noqa: E402

PERSON_KEYS = {"from", "to", "wa_id", "phone_number", "phone", "recipient_id"}
NAME_KEYS = {"contact_name", "profile_name", "display_name", "formatted_name"}
URL_KEYS = {"url", "link", "media_url"}
ALLOWED_HOSTS = {"media.example", "api.kapso.ai"}
ALLOWED_NAMES = {"Test User", "John Doe"}
FICTIONAL_PHONE = re.compile(r"\+?1?(\d{3})?555\d{4,7}")
# Every other string in a public fixture must look like one of the sanitizer's fakes.
SANITIZED = re.compile(
    r"wamid\.TEST\.\d+|00000000-0000-4000-8000-\d{12}|1000000000\d{5}|1555000\d{4}|US\.(ENT\.)?0+\d+"
    r"|@testuser\d+|https://media\.example/\d+|MEDIA\.TEST\.\d+|ID\.TEST\.\d+|dGVzdA==|file(\.\w+)?|\{\}"
    r"|BEGIN:VCARD\nVERSION:3\.0\nFN:Test User\nEND:VCARD"
)


def problems(value: Any, *, public: bool, path: tuple[str, ...] = ()) -> list[str]:
    """Every value that looks like personal data, as 'key.path: reason'. Values are never echoed."""
    if isinstance(value, dict):
        return [p for k, v in value.items() for p in problems(v, public=public, path=(*path, k))]
    if isinstance(value, list):
        return [p for v in value for p in problems(v, public=public, path=path)]
    key, where = path[-1] if path else "", ".".join(path)
    if isinstance(value, int) and not isinstance(value, bool) and key in PERSON_KEYS:
        value = str(value)  # a phone number sent as a number is still a phone number
    if not isinstance(value, str) or not value:
        return []
    digits = re.sub(r"\D", "", value)
    if key in PERSON_KEYS and len(digits) >= 7 and not FICTIONAL_PHONE.fullmatch(value):
        return [f"{where}: phone number outside the fictional 555 range"]
    if key in NAME_KEYS and value not in ALLOWED_NAMES:
        return [f"{where}: a name other than the test names"]
    if key in URL_KEYS:
        host = re.sub(r"^https?://([^/:?]+).*", r"\1", value)
        if host not in ALLOWED_HOSTS:
            return [f"{where}: media URL host not in {sorted(ALLOWED_HOSTS)}"]
    if public and value.startswith("wamid.") and not value.startswith("wamid.TEST."):
        return [f"{where}: a WAMID that isn't wamid.TEST.*"]
    placeholder = value in {f"Test {key}", "Test User", "Test Place", "Test transcript"}
    if public and not is_safe(path, value) and not placeholder and not SANITIZED.fullmatch(value):
        return [f"{where}: a value the sanitizer didn't rewrite"]
    return []


def fixture_files() -> list[tuple[Path, bool]]:
    return [(p, True) for p in sorted(PUBLIC.glob("*.json"))] + [(p, False) for p in sorted(DOCS.rglob("*.json"))]


@pytest.mark.parametrize(("path", "is_public"), fixture_files(), ids=lambda v: v.name if isinstance(v, Path) else "")
def test_fixture_has_no_personal_data(path, is_public):
    fixture = json.loads(path.read_text())
    assert set(fixture.get("headers", {})) <= set(KEEP_HEADERS)  # no signature, no proxy headers (sender IP)
    body = fixture["body"] if "body" in fixture else fixture["message"]  # fragments hold one message
    assert problems(body, public=is_public) == []


def test_scanner_catches_a_real_looking_phone_number():
    body = {"message": {"from": "19992340123"}}  # area code 999 is unassigned, but it isn't in the 555 range
    assert problems(body, public=True) == ["message.from: phone number outside the fictional 555 range"]


def test_scanner_catches_meta_media_url_and_unsanitized_text():
    body = {"image": {"url": "https://lookaside.fbsbx.com/x"}, "text": {"body": "hola"}}
    assert len(problems(body, public=True)) == 2


def test_scanner_catches_integer_phone_numbers_and_text_after_the_placeholder():
    assert problems({"message": {"from": 19992340123}}, public=True)
    assert problems({"text": {"body": "Test Ana Pérez"}}, public=True)


def test_scanner_catches_values_under_keys_it_has_never_seen():
    body = {"template": {"components": [{"parameters": [{"type": "text", "text": "Ana"}]}]}, "emails": ["a@b.c"]}
    assert len(problems(body, public=True)) == 2


# --- the sanitizer -----------------------------------------------------------------------------


def write_capture(directory: Path, name: str, body: dict, headers: dict) -> Path:
    (directory / f"{name}.headers.json").write_text(json.dumps(headers))
    path = directory / f"{name}.body"
    path.write_text(json.dumps(body))
    return path


@pytest.fixture
def captures(tmp_path: Path) -> list[Path]:
    src = tmp_path / "src"
    src.mkdir()
    wamid = "wamid.HBgLMTgwOTIzNDAxMjMVAgASGBQzQUY1"
    conversation = {
        "id": "7f9c2ba4-e88f-4c9a-9c67-1d1b1b8f0a11",
        "phone_number": "19992340123",
        "contact_name": "Ana Pérez",
        "metadata": {"crm_id": "secret-123"},
        "business_scoped_user_id": "US.13491208655302741918",
    }
    message = {
        "id": wamid,
        "from": "19992340123",
        "type": "image",
        "timestamp": "1730092800",
        "image": {"id": "1234567890", "sha256": "abc=", "url": "https://lookaside.fbsbx.com/x", "caption": ""},
        "kapso": {"direction": "inbound", "content": "foto de mi receta", "media_url": "https://api.kapso.ai/m/1"},
    }
    status = {
        "id": wamid,
        "type": "text",
        "timestamp": "1730092801",
        "to": "19992340123",
        "context": {"id": wamid},
        "template": {"name": "promo", "components": [{"parameters": [{"type": "text", "text": "Ana"}]}]},
        "kapso": {"statuses": [{"id": wamid, "status": "sent", "timestamp": "1", "recipient_id": "19992340123"}]},
    }
    headers = {"x-webhook-event": "whatsapp.message.received", "x-webhook-signature": "s", "x-forwarded-for": "1.2.3.4"}
    return [
        write_capture(
            src, "a", {"message": message, "conversation": conversation, "phone_number_id": "647015955153740"}, headers
        ),
        write_capture(
            src,
            "b",
            {"message": status, "conversation": conversation, "phone_number_id": "647015955153740"},
            {**headers, "x-webhook-event": "whatsapp.message.sent"},
        ),
    ]


def test_sanitizer_output_is_clean_and_keeps_cross_references(tmp_path, captures):
    written = sanitize_all(tmp_path / "out", captures)
    fixtures = [json.loads(p.read_text()) for p in written]
    for fixture in fixtures:
        assert problems(fixture["body"], public=True) == []
        assert set(fixture["headers"]) == {"x-webhook-event"}  # signature and proxy headers dropped
    received, sent = fixtures
    assert received["body"]["message"]["id"] == sent["body"]["message"]["id"] == "wamid.TEST.1"
    assert sent["body"]["message"]["context"]["id"] == "wamid.TEST.1"
    assert received["body"]["message"]["image"]["caption"] == ""  # empty stays empty
    assert "Ana" not in json.dumps(fixtures, ensure_ascii=False)
    assert "secret-123" not in json.dumps(fixtures)
    assert received["body"]["conversation"]["metadata"] == {}
    assert "19992340123" not in json.dumps(fixtures)


def test_sanitizer_is_deterministic(tmp_path, captures):
    first = [p.read_bytes() for p in sanitize_all(tmp_path / "one", captures)]
    second = [p.read_bytes() for p in sanitize_all(tmp_path / "two", captures)]
    assert first == second
