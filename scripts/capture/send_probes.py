"""Send the interactive messages a capture session needs, so the phone can answer them.

    uv run python scripts/capture/send_probes.py [--to PHONE] [--phone-number-id ID] [PROBE ...]

Probes: buttons, list, contact, location, broken_image (default: all).
--to and --phone-number-id default to the sender and business number of the latest received
capture in tests/fixtures, so text the number once first. Prints message IDs only.
Each payload is the matching example from Kapso's OpenAPI spec (send-message examples).
"""

import argparse
import asyncio
import json
import os
from pathlib import Path

from dotenv import load_dotenv

from kapso import KapsoClient, KapsoError

FIXTURES = Path(__file__).resolve().parents[2] / "tests" / "fixtures"

PROBES = {
    "buttons": {
        "type": "interactive",
        "interactive": {
            "type": "button",
            "body": {"text": "Probe: tap a button"},
            "action": {
                "buttons": [
                    {"type": "reply", "reply": {"id": "probe_yes", "title": "Yes"}},
                    {"type": "reply", "reply": {"id": "probe_no", "title": "No"}},
                ]
            },
        },
    },
    "list": {
        "type": "interactive",
        "interactive": {
            "type": "list",
            "body": {"text": "Probe: pick a row"},
            "action": {
                "button": "View options",
                "sections": [
                    {
                        "title": "Shipping",
                        "rows": [
                            {"id": "express", "title": "Express", "description": "1-2 days"},
                            {"id": "standard", "title": "Standard", "description": "5-7 days"},
                        ],
                    }
                ],
            },
        },
    },
    "contact": {
        "type": "interactive",
        "interactive": {
            "type": "request_contact_info",
            "body": {"text": "Probe: share your phone number"},
            "action": {"name": "request_contact_info"},
        },
    },
    "location": {
        "type": "interactive",
        "interactive": {
            "type": "location_request_message",
            "body": {"text": "Probe: send a location (a pin far from home, never your current one)"},
            "action": {"name": "send_location"},
        },
    },
    # A link that can't be fetched: Meta accepts the send, then reports `failed`.
    "broken_image": {"type": "image", "image": {"link": "https://media.example/does-not-exist.jpg"}},
}


def latest_received() -> tuple[str | None, str | None]:
    for body_path in sorted(FIXTURES.glob("*.body"), reverse=True):
        headers = json.loads(body_path.with_name(body_path.name.removesuffix(".body") + ".headers.json").read_text())
        if headers.get("x-webhook-event") != "whatsapp.message.received":
            continue
        body = json.loads(body_path.read_bytes())
        item = body["data"][0] if body.get("batch") else body
        sender = item["message"].get("from") or item.get("conversation", {}).get("phone_number")
        return sender, item["phone_number_id"]
    return None, None


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("probes", nargs="*", metavar="PROBE", help="one of: " + ", ".join(PROBES))
    parser.add_argument("--to")
    parser.add_argument("--phone-number-id")
    args = parser.parse_args()
    unknown = set(args.probes) - set(PROBES)
    if unknown:
        parser.error(f"unknown probe(s): {sorted(unknown)}")

    load_dotenv()
    found_to, found_pnid = latest_received()
    to, pnid = args.to or found_to, args.phone_number_id or found_pnid
    if not (to and pnid):
        raise SystemExit("No received capture found: text the number once, or pass --to and --phone-number-id.")

    async with KapsoClient(os.environ["KAPSO_API_KEY"]) as client:
        for name in args.probes or PROBES:
            body = {"messaging_product": "whatsapp", "recipient_type": "individual", "to": to, **PROBES[name]}
            try:
                res = await client._meta_request("POST", f"/{pnid}/messages", json=body)
                print(f"{name}: sent {res['messages'][0]['id']}")
            except KapsoError as e:
                print(f"{name}: failed status={e.status_code} code={e.code}: {e.message}")


if __name__ == "__main__":
    asyncio.run(main())
