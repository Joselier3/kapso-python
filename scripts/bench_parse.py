"""Benchmark and replay check for webhook parsing.

    uv run python scripts/bench_parse.py            # median µs per delivery, by event
    uv run python scripts/bench_parse.py --check    # replay every fixture, assert content kinds

Corpus: tests/fixtures/docs, tests/fixtures/public, and private captures in tests/fixtures
(*.body + *.headers.json) when they exist on this machine.
"""

import json
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path

from kapso import MessagesReceived, UnknownEvent, parse_event
from kapso.webhooks.payloads import wire_model_for

FIXTURES = Path(__file__).resolve().parents[1] / "tests" / "fixtures"

# message type -> (content kind, whether `text` is None), from the inbound table
EXPECTED = {
    "text": ("text", False),
    "image": ("image", None),  # None: depends on the caption
    "video": ("video", None),
    "document": ("document", None),
    "audio": ("audio", None),  # transcript when Kapso made one
    "sticker": ("sticker", True),
    "location": ("location", True),
    "contacts": ("contacts", True),
    "reaction": ("reaction", True),
    "button": ("quick_reply", False),
    "unsupported": ("unknown", True),
}
INTERACTIVE = {
    "button_reply": ("button_reply", False),
    "list_reply": ("list_reply", False),
    "nfm_reply": ("flow_reply", True),
}


def corpus() -> list[tuple[str, bytes, dict[str, str]]]:
    items = []
    for path in sorted([*FIXTURES.glob("docs/*.json"), *FIXTURES.glob("public/*.json")]):
        fixture = json.loads(path.read_text())
        items.append((path.name, json.dumps(fixture["body"]).encode(), fixture["headers"]))
    for body in sorted(FIXTURES.glob("*.body")):
        headers = json.loads(body.with_name(body.name.removesuffix(".body") + ".headers.json").read_text())
        items.append((body.name, body.read_bytes(), headers))
    return items


def check() -> int:
    failures, kinds = 0, defaultdict(int)
    for name, raw, headers in corpus():
        try:
            event = parse_event(raw, headers)
        except Exception as e:  # report and keep going: one bad fixture shouldn't hide the others
            print(f"FAIL {name}: {type(e).__name__}")
            failures += 1
            continue
        if isinstance(event, UnknownEvent) and wire_model_for(headers.get("x-webhook-event")):
            print(f"FAIL {name}: known event parsed as UnknownEvent")
            failures += 1
        for msg in event.messages if isinstance(event, MessagesReceived) else []:
            sub = msg.raw.message.interactive.type if msg.raw.message.interactive else None
            expected = INTERACTIVE.get(sub) if msg.type == "interactive" else EXPECTED.get(msg.type)
            kinds[f"{msg.type}/{msg.content.kind}"] += 1
            if expected is None:
                continue
            kind, text_is_none = expected
            if msg.content.kind != kind or (text_is_none is not None and (msg.text is None) != text_is_none):
                print(f"FAIL {name}: {msg.type} -> {msg.content.kind}, text is None: {msg.text is None}")
                failures += 1
    print("kinds seen:", dict(sorted(kinds.items())))
    print("OK" if not failures else f"{failures} failures")
    return 1 if failures else 0


def bench(runs: int = 7, loops: int = 50) -> None:
    by_event: dict[str, list[tuple[bytes, dict[str, str]]]] = defaultdict(list)
    for _, raw, headers in corpus():
        by_event[headers.get("x-webhook-event") or "none"].append((raw, headers))
    for event, items in sorted(by_event.items()):
        samples = []
        for _ in range(runs):
            start = time.perf_counter()
            for _ in range(loops):
                for raw, headers in items:
                    parse_event(raw, headers)
            samples.append((time.perf_counter() - start) / (loops * len(items)) * 1e6)
        print(
            f"{event:48} {statistics.median(samples):7.1f} µs/delivery "
            f"(range {min(samples):.1f}-{max(samples):.1f}, {len(items)} bodies, {runs} runs)"
        )


if __name__ == "__main__":
    sys.exit(check()) if "--check" in sys.argv else bench()
