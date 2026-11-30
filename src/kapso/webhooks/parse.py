"""Turn a verified Kapso webhook delivery into typed objects.

parse_event(raw_body, headers) -> WebhookEvent
  1. headers     -> event name, delivery ID, payload version (v2 only)
  2. registry    -> the wire model for the event (payloads.wire_model_for); unknown -> UnknownEvent
  3. validate    -> Kapso's wire shape (lenient: extra keys kept, few required fields)
  4. build       -> the domain event (one builder per event family)

parse(raw_body, event) -> list[InboundMessage]
  The common case: only the messages a user just sent. [] for every other event.
"""

import json
from collections.abc import Callable, Mapping
from typing import Any

from kapso.types import InboundMessage, Referral, Sender
from kapso.webhooks.content import to_content, to_text
from kapso.webhooks.events import (
    BatchInfo,
    ContactIdentityChanged,
    ConversationEvent,
    ConversationInactive,
    MarketingPreferenceChanged,
    MessagesReceived,
    StatusError,
    StatusUpdate,
    ThreadOwnershipChanged,
    ThreadStandby,
    UnknownEvent,
    WebhookEvent,
)
from kapso.webhooks.headers import UnsupportedPayloadVersion, WebhookHeaders
from kapso.webhooks.payloads import (
    MESSAGE_RECEIVED,
    STATUS_EVENTS,
    ContactIdentityPayload,
    ConversationInactivePayload,
    ConversationPayload,
    MarketingPreferencePayload,
    MessageEvent,
    MessageReceivedBatch,
    MessageStatus,
    ThreadOwnershipPayload,
    ThreadStandbyPayload,
    wire_model_for,
)

RECEIVED = MESSAGE_RECEIVED  # kept: 0.1.0a2 exported this name from this module


# --- messages ------------------------------------------------------------------------------


def is_actionable(event: MessageEvent) -> bool:
    """Only messages a user just sent. Outbound echoes, imported history (`history_sync`: old chats
    copied in when a number connects) and passive messages (another app handles them) must not
    trigger a reply."""
    kapso = event.message.kapso
    if kapso is None:  # the event name already says it was received
        return True
    return kapso.direction != "outbound" and kapso.origin != "history_sync" and not kapso.passive


def to_inbound(event: MessageEvent) -> InboundMessage:
    message, conversation = event.message, event.conversation
    content = to_content(message)
    context = message.context
    referral = message.referral
    return InboundMessage(
        message_id=message.id,
        timestamp=message.timestamp,
        type=message.type,
        conversation_id=conversation.id,
        phone_number_id=event.phone_number_id,
        sender=Sender(
            phone=message.from_,
            user_id=message.from_user_id or conversation.business_scoped_user_id,
            parent_user_id=message.from_parent_user_id or conversation.parent_business_scoped_user_id,
            username=message.username or conversation.username,
            name=conversation.contact_name,
        ),
        content=content,
        text=to_text(content),
        media=getattr(content, "media", None),
        reply_to=context.id if context else None,
        forwarded=bool(context and (context.forwarded or context.frequently_forwarded)),
        referral=Referral(
            source_type=referral.source_type,
            source_id=referral.source_id,
            source_url=referral.source_url,
            headline=referral.headline,
            body=referral.body,
            ctwa_clid=referral.ctwa_clid,
        )
        if referral
        else None,
        is_new_conversation=bool(event.is_new_conversation),
        raw=event,
    )


# --- one builder per event family -----------------------------------------------------------


def _base(h: WebhookHeaders, phone_number_id: str | None, raw: Any = None) -> dict[str, Any]:
    return {"name": h.event, "delivery_id": h.delivery_id, "phone_number_id": phone_number_id, "raw": raw}


def _received(h: WebhookHeaders, payload: MessageEvent | MessageReceivedBatch) -> MessagesReceived:
    if isinstance(payload, MessageReceivedBatch):
        items, info = payload.data, payload.batch_info
        phone_number_id = items[0].phone_number_id if items else None
        batch_info = BatchInfo(**info.model_dump(include=set(BatchInfo.model_fields))) if info else None
        return MessagesReceived(
            **_base(h, phone_number_id, payload),
            messages=[to_inbound(e) for e in items if is_actionable(e)],
            batch=True,
            batch_info=batch_info,
        )
    return MessagesReceived(
        **_base(h, payload.phone_number_id, payload),
        messages=[to_inbound(payload)] if is_actionable(payload) else [],
        batch=h.batch,
    )


def _status_entry(statuses: list[MessageStatus], status: str) -> MessageStatus | None:
    """The raw Meta status matching this event, latest first. Kapso can omit `statuses` on `sent`."""
    return next((s for s in reversed(statuses) if s.status == status), None)


def _status(h: WebhookHeaders, payload: MessageEvent) -> StatusUpdate:
    message, kapso = payload.message, payload.message.kapso
    status = (h.event or "").rsplit(".", 1)[-1]  # registered only for whatsapp.message.<status>
    entry = _status_entry(kapso.statuses if kapso else [], status)
    pricing = entry.pricing if entry else None
    return StatusUpdate(
        **_base(h, payload.phone_number_id, payload),
        status=status,
        message_id=message.id,
        message_type=message.type,
        conversation_id=payload.conversation.id,
        timestamp=(entry.timestamp if entry else None) or message.timestamp,
        recipient_phone=(entry.recipient_id if entry else None) or message.to,
        recipient_user_id=(entry.recipient_user_id if entry else None) or message.to_user_id,
        errors=[
            StatusError(
                code=e.code,
                title=e.title,
                message=e.message,
                details=(e.error_data or {}).get("details"),
            )
            for e in ((entry.errors if entry else None) or message.errors)  # Meta can put them on the message
        ],
        billable=pricing.billable if pricing else None,
        pricing_category=pricing.category if pricing else None,
    )


def _conversation_fields(payload: ConversationPayload) -> dict[str, Any]:
    c = payload.conversation
    return {
        "conversation_id": c.id,
        "status": c.status,
        "contact_name": c.contact_name,
        "phone": c.phone_number,
        "user_id": c.business_scoped_user_id,
        "messages_count": c.kapso.messages_count if c.kapso else None,
        "created_at": c.created_at,
        "updated_at": c.updated_at,
    }


def _conversation(h: WebhookHeaders, payload: ConversationPayload) -> ConversationEvent:
    return ConversationEvent(**_base(h, payload.phone_number_id, payload), **_conversation_fields(payload))


def _inactive(h: WebhookHeaders, payload: ConversationInactivePayload) -> ConversationInactive:
    since = payload.since_message
    return ConversationInactive(
        **_base(h, payload.phone_number_id, payload),
        **_conversation_fields(payload),
        inactive_minutes=payload.inactivity.minutes if payload.inactivity else None,
        since_message_id=since.whatsapp_message_id if since else None,
    )


def _identity(h: WebhookHeaders, payload: ContactIdentityPayload) -> ContactIdentityChanged:
    c, prev = payload.contact, payload.previous
    return ContactIdentityChanged(
        **_base(h, payload.phone_number_id, payload),
        contact_id=c.id,
        phone=c.wa_id,
        user_id=c.business_scoped_user_id,
        parent_user_id=c.parent_business_scoped_user_id,
        username=c.username,
        previous_user_id=prev.business_scoped_user_id if prev else None,
        previous_parent_user_id=prev.parent_business_scoped_user_id if prev else None,
    )


def _marketing(h: WebhookHeaders, payload: MarketingPreferencePayload) -> MarketingPreferenceChanged:
    c, pref = payload.contact, payload.marketing_preference
    return MarketingPreferenceChanged(
        **_base(h, payload.phone_number_id, payload),
        contact_id=c.id,
        phone=c.wa_id,
        status=pref.status,
        previous_status=pref.previous_status,
        detail=pref.detail,
        occurred_at=pref.occurred_at,
        sequence=pref.sequence,
    )


def _ownership(h: WebhookHeaders, payload: ThreadOwnershipPayload) -> ThreadOwnershipChanged:
    t = payload.thread
    return ThreadOwnershipChanged(
        **_base(h, payload.phone_number_id, payload),
        conversation_id=payload.conversation.id,
        thread_id=t.id,
        event_id=t.event_id,
        source=t.source,
        ownership=t.ownership,
        owner_role=t.owner_role,
        previous_ownership=t.previous_ownership,
        previous_owner_role=t.previous_owner_role,
        observed_at=t.observed_at,
    )


def _standby(h: WebhookHeaders, payload: ThreadStandbyPayload) -> ThreadStandby:
    return ThreadStandby(
        **_base(h, payload.phone_number_id, payload),
        kind=payload.standby.kind,
        status=payload.standby.status,
        message_id=payload.message.id,
        message_type=payload.message.type,
        conversation_id=payload.conversation.id,
    )


_BUILDERS: dict[str, Callable[[WebhookHeaders, Any], WebhookEvent]] = {
    MESSAGE_RECEIVED: _received,
    **dict.fromkeys(STATUS_EVENTS, _status),
    "whatsapp.conversation.created": _conversation,
    "whatsapp.conversation.ended": _conversation,
    "whatsapp.conversation.inactive": _inactive,
    "whatsapp.contact.identity_changed": _identity,
    "whatsapp.contact.marketing_preference_changed": _marketing,
    "whatsapp.thread.ownership_changed": _ownership,
    "whatsapp.thread.standby": _standby,
}


def _unknown(h: WebhookHeaders, raw_body: bytes) -> UnknownEvent:
    try:
        body = json.loads(raw_body)
    except ValueError:
        body = None
    phone_number_id = body.get("phone_number_id") if isinstance(body, dict) else None
    pnid = phone_number_id if isinstance(phone_number_id, str) else None
    return UnknownEvent(**_base(h, pnid, body), body=body)


# --- public API ------------------------------------------------------------------------------


def parse_event(raw_body: bytes | str, headers: Mapping[str, str] | WebhookHeaders) -> WebhookEvent:
    """Parse any Kapso WhatsApp webhook delivery into a typed event.

    `raw_body` must already have passed `verify()`. `headers` is the request's headers (any
    mapping, matched case-insensitively) or a `WebhookHeaders`.

    Raises `UnsupportedPayloadVersion` for a non-v2 webhook, and pydantic's `ValidationError`
    when a known event's body is malformed. After a valid signature, answer 200 even then:
    Kapso retries non-2xx deliveries and pauses webhooks that keep failing.
    """
    h = headers if isinstance(headers, WebhookHeaders) else WebhookHeaders.from_mapping(headers)
    if h.payload_version is not None and h.payload_version != "v2":
        raise UnsupportedPayloadVersion(h.payload_version)
    adapter = wire_model_for(h.event)
    if adapter is None or h.event not in _BUILDERS:
        return _unknown(h, raw_body if isinstance(raw_body, bytes) else raw_body.encode())
    return _BUILDERS[h.event](h, adapter.validate_json(raw_body))


def parse(raw_body: bytes, event: str | None) -> list[InboundMessage]:
    """The messages a user just sent, from a verified delivery. `event` is the `X-Webhook-Event`
    header: a single delivery doesn't carry its event type in the body.

    Returns [] for every other event, without reading the body. The route should still answer
    200 for those, or Kapso retries them. Use `parse_event` to handle statuses and the rest.
    """
    if event != MESSAGE_RECEIVED:
        return []
    received = parse_event(raw_body, WebhookHeaders(event=event, delivery_id=None))
    assert isinstance(received, MessagesReceived)
    return received.messages
