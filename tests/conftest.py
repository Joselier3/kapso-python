"""Shared fixture loading.

Fixtures are JSON files `{"source": ..., "headers": {...}, "body": {...}}`:
- tests/fixtures/docs/: Kapso's documented example payloads (fictional values).
- tests/fixtures/public/: real captures, sanitized by scripts/sanitize_fixture.py.
- tests/fixtures/docs/fragments/: documented `message` objects for one type each.
Private raw captures (*.body, *.headers.json) stay gitignored.
"""

import copy
import json
from pathlib import Path
from typing import Any

FIXTURES = Path(__file__).parent / "fixtures"
DOCS = FIXTURES / "docs"
PUBLIC = FIXTURES / "public"


def load(path: Path) -> tuple[bytes, dict[str, str]]:
    """A fixture as a route sees it: raw body bytes and headers."""
    fixture = json.loads(path.read_text())
    return json.dumps(fixture["body"]).encode(), fixture["headers"]


def doc(name: str) -> tuple[bytes, dict[str, str]]:
    return load(DOCS / f"{name}.json")


def public(name: str) -> tuple[bytes, dict[str, str]]:
    return load(PUBLIC / f"{name}.json")


def received_body(message: dict[str, Any], **kapso: Any) -> dict[str, Any]:
    """Kapso's documented `whatsapp.message.received` body, with `message` merged in.

    Use it to test one message type from a documented fragment or a Meta example."""
    body = copy.deepcopy(json.loads((DOCS / "whatsapp.message.received.json").read_text())["body"])
    base = body["message"]
    for key in ("text",):  # the template is a text message: drop its content
        base.pop(key, None)
    base.update(copy.deepcopy({k: v for k, v in message.items() if k != "kapso"}))
    base["kapso"].update(message.get("kapso", {}), **kapso)
    return body


def received(message: dict[str, Any], **kapso: Any) -> tuple[bytes, str]:
    """`parse()` arguments for one received message: raw body and event name."""
    return json.dumps(received_body(message, **kapso)).encode(), "whatsapp.message.received"


def fragment(name: str) -> dict[str, Any]:
    return json.loads((DOCS / "fragments" / f"{name}.json").read_text())["message"]
