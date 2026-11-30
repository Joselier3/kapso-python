"""Turn private webhook captures into public test fixtures with no personal data.

    uv run python scripts/sanitize_fixture.py tests/fixtures/public tests/fixtures/*.body

Each capture is `<name>.body` plus `<name>.headers.json`, as the example receiver saves them.
The output is one `<event>-<shape>-<types>-<n>.json` per capture, in the fixture format
`{"source": "capture", "headers": {...}, "body": {...}}`.

It works as an allowlist: every string is rewritten unless its key is in SAFE_KEYS (enums,
message types, statuses, Meta's error texts) or it is a timestamp. Some keys get a shaped fake:
- people: phone numbers (strings or integers), user IDs (BSUIDs), usernames, names;
- media: every URL, Meta media IDs, checksums, filenames (the extension stays);
- IDs: each WAMID and UUID maps to one fake value across the whole run, so cross-references
  (a reaction's message_id, a status's id, batch_info.conversation_id) still line up;
- everything else (text, captions, addresses, emails, template variables, ...): "Test <key>".
Free-form `metadata` and `flow_response` objects become {}. Every key, type and nesting stays.
Only an allowlist of headers is kept
(ngrok adds the sender's IP). The same input always gives the same output.

Read the output before committing it: the privacy test (tests/test_privacy.py) is a second check,
not a guarantee.
"""

import json
import re
import sys
from pathlib import Path
from typing import Any

KEEP_HEADERS = (
    "content-type",
    "x-webhook-event",
    "x-idempotency-key",
    "x-webhook-payload-version",
    "x-webhook-batch",
    "x-batch-size",
)

PHONE_KEYS = {"from", "to", "wa_id", "phone_number", "phone", "recipient_id"}
USER_ID_KEYS = {
    "from_user_id",
    "to_user_id",
    "recipient_user_id",
    "business_scoped_user_id",
}
PARENT_USER_ID_KEYS = {
    "from_parent_user_id",
    "to_parent_user_id",
    "recipient_parent_user_id",
    "parent_business_scoped_user_id",
}
NAME_KEYS = {"contact_name", "profile_name", "display_name", "formatted_name", "first_name", "last_name"}
URL_KEYS = {"url", "link", "media_url", "source_url", "image_url", "video_url", "thumbnail_url"}
MEDIA_PARENTS = {"image", "video", "audio", "document", "sticker"}
BUSINESS_ID_KEYS = {"phone_number_id"}

# Values under these keys are kept as they are: enums and labels, never personal data.
SAFE_KEYS = {
    "type", "status", "previous_status", "direction", "origin", "processing_status", "kind",
    "mime_type", "content_type", "messaging_product", "recipient_type", "last_message_type",
    "ownership", "owner_role", "previous_ownership", "previous_owner_role", "source",
    "category", "pricing_model", "subtype", "raw_type", "emoji", "code",
}  # fmt: skip
# IDs and titles the app itself defined (reply buttons, list rows) are kept; other IDs get fakes.
APP_DEFINED_PARENTS = {"button_reply", "list_reply", "reply", "rows", "sections"}
ERROR_TEXT_KEYS = {"title", "message", "details", "href"}  # kept only inside Meta's `errors`


def is_safe(path: tuple[str, ...], value: str) -> bool:
    """True when a value can be published as it is. The privacy test uses the same rule."""
    key = path[-1] if path else ""
    parent = path[-2] if len(path) > 1 else ""
    if key in SAFE_KEYS or TIMESTAMP_RE.match(value):
        return True
    if key in {"id", "title", "description"} and parent in APP_DEFINED_PARENTS:
        return True
    return key in ERROR_TEXT_KEYS and "errors" in path


TIMESTAMP_RE = re.compile(r"^(\d{10}|\d{4}-\d\d-\d\dT[\d:.]+(Z|[+-]\d\d:\d\d)?)$")
FREE_FORM_KEYS = {"metadata", "flow_response"}

UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.I)


class Sanitizer:
    """One instance per run: its maps make fake values consistent across every file."""

    def __init__(self) -> None:
        self.maps: dict[str, dict[str, str]] = {}

    def fake(self, kind: str, value: str, template: str) -> str:
        table = self.maps.setdefault(kind, {})
        if value not in table:
            table[value] = template.format(n=len(table) + 1)
        return table[value]

    def string(self, path: tuple[str, ...], value: str) -> str:
        key = path[-1] if path else ""
        parent = path[-2] if len(path) > 1 else ""

        if value.startswith("wamid."):
            return self.fake("wamid", value, "wamid.TEST.{n}")
        if UUID_RE.match(value):
            return self.fake("uuid", value, "00000000-0000-4000-8000-{n:012d}")
        if key in BUSINESS_ID_KEYS:
            return self.fake("business", value, "1000000000{n:05d}")
        if key in PHONE_KEYS and value:
            return self.fake("phone", value, "1555000{n:04d}")
        if key in USER_ID_KEYS:
            return self.fake("bsuid", value, "US.0000000000000000{n:04d}")
        if key in PARENT_USER_ID_KEYS:
            return self.fake("parent_bsuid", value, "US.ENT.0000000000{n:04d}")
        if key == "username":
            return self.fake("username", value, "@testuser{n}")
        if key in NAME_KEYS or (key == "name" and parent in {"location", "name"}):
            return "Test User" if key != "name" else "Test Place"
        if key in URL_KEYS:
            return self.fake("url", value, "https://media.example/{n}")
        if key == "id" and parent in MEDIA_PARENTS:
            return self.fake("media_id", value, "MEDIA.TEST.{n}")
        if key == "sha256":
            return "dGVzdA=="  # base64 of "test"
        if key == "filename":
            suffix = Path(value).suffix
            return f"file{suffix}" if suffix else "file"
        if key == "vcard":
            return "BEGIN:VCARD\nVERSION:3.0\nFN:Test User\nEND:VCARD"
        if key == "response_json":
            return "{}"
        if is_safe(path, value):
            return value
        if key in {"id", "event_id", "customer_id"}:
            return self.fake("id", value, "ID.TEST.{n}")
        if not value:
            return value  # keep "" so empty captions stay empty
        if key == "text" and parent == "transcript":
            return "Test transcript"
        return f"Test {key}"

    def walk(self, value: Any, path: tuple[str, ...] = ()) -> Any:
        if isinstance(value, dict):
            out = {}
            for k, v in value.items():
                if k in FREE_FORM_KEYS and isinstance(v, dict):
                    out[k] = {}  # arbitrary user or app data
                elif k in {"latitude", "longitude"} and isinstance(v, (int, float)):
                    out[k] = 37.0 if k == "latitude" else -122.0
                elif k in PHONE_KEYS and isinstance(v, int) and not isinstance(v, bool):
                    out[k] = int(self.fake("phone", str(v), "1555000{n:04d}"))
                else:
                    out[k] = self.walk(v, (*path, k))
            return out
        if isinstance(value, list):
            return [self.walk(v, path) for v in value]
        if isinstance(value, str):
            return self.string(path, value)
        return value

    def fixture(self, body: Any, headers: dict[str, str]) -> dict[str, Any]:
        kept = {k: headers[k] for k in KEEP_HEADERS if k in headers}
        if "x-idempotency-key" in kept:
            kept["x-idempotency-key"] = self.fake("uuid", kept["x-idempotency-key"], "00000000-0000-4000-8000-{n:012d}")
        return {"source": "capture", "headers": kept, "body": self.walk(body)}


def fixture_name(fixture: dict[str, Any]) -> str:
    event = fixture["headers"].get("x-webhook-event", "unknown").removeprefix("whatsapp.").replace(".", "-")
    body = fixture["body"]
    if isinstance(body, dict) and body.get("batch") is True:
        items, shape = body.get("data", []), f"batch{len(body.get('data', []))}"
    else:
        items, shape = [body], "single"
    types = sorted({i.get("message", {}).get("type", "none") for i in items if isinstance(i, dict)})
    return f"{event}-{shape}-{'+'.join(types)}"


def sanitize_all(out_dir: Path, bodies: list[Path]) -> list[Path]:
    sanitizer, counts, written = Sanitizer(), {}, []
    out_dir.mkdir(parents=True, exist_ok=True)
    for body_path in sorted(bodies):
        headers_path = body_path.with_name(body_path.name.removesuffix(".body") + ".headers.json")
        fixture = sanitizer.fixture(json.loads(body_path.read_bytes()), json.loads(headers_path.read_text()))
        base = fixture_name(fixture)
        counts[base] = counts.get(base, 0) + 1
        path = out_dir / f"{base}-{counts[base]:02d}.json"
        path.write_text(json.dumps(fixture, indent=2, ensure_ascii=False) + "\n")
        written.append(path)
    return written


if __name__ == "__main__":
    if len(sys.argv) < 3:
        sys.exit(__doc__)
    for p in sanitize_all(Path(sys.argv[1]), [Path(a) for a in sys.argv[2:]]):
        print(p)
