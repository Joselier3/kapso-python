# Changelog

All notable changes to this project are documented here.
The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/). Before 1.0, minor versions may include breaking changes.

## [Unreleased]

## [0.1.0a4] - 2026-11-30

### Added
- Send every common message type: `send_image`, `send_video`, `send_audio` (with `voice=True` for
  voice notes), `send_document`, `send_sticker`, `send_location`, `send_contacts`, `send_reaction`,
  `send_buttons`, `send_list`, `send_cta_url`, `send_location_request`, `send_flow`,
  `send_template`, plus `send_raw` for anything else.
- `mark_read(..., typing=True)` and `reply_text(msg, body, quote=...)`.
- Send to a BSUID or straight to `msg.sender`: a BSUID goes in Meta's `recipient` field, and a
  `Sender` sends both its phone number and its BSUID.
- `reply_to=` on every send except reactions and templates: the message shows as a reply to an
  earlier one.
- `client.media.upload()`: bytes, a path (streamed) or an open file, MIME type guessed from the name.
- `client.media.download(..., timeout=120)`: a longer default timeout for large files.
- `KapsoSyncClient`: the same API without async, generated from the async client.
- Input models for interactive messages and contact cards: `Button`, `ListRow`, `ListSection`,
  `MediaHeader`, `ContactCard`, `ContactPhone`. They check WhatsApp's limits on creation.
- Requests send a `User-Agent: kapso-python/<version>` header.

### Changed
- **Breaking:** `send_text()` returns a `SendResult` (`message_id`, `status`, `wa_id`, `user_id`)
  instead of the WAMID string. Use `result.message_id`.
- **Breaking:** invalid input (an empty or too-long text, a 4th button, ...) raises `ValueError`
  before any request instead of an API error.
- Media downloads send no custom headers set on an injected `httpx` client, so they can't follow a
  redirect to another host.
- Sent messages include `"recipient_type": "individual"`, as in Kapso's examples.
- The example receiver marks messages read and replies with `reply_text` (so BSUID-only senders get
  an answer too). Failed calls log the message ID, status, code and request ID, not the provider's
  message text.

## [0.1.0a3] - 2026-11-30

### Added
- `parse_event()`: every Kapso WhatsApp webhook event as a typed object (`MessagesReceived`,
  `StatusUpdate`, `ConversationEvent`, `ConversationInactive`, `ContactIdentityChanged`,
  `MarketingPreferenceChanged`, `ThreadOwnershipChanged`, `ThreadStandby`, `UnknownEvent`), and
  `WebhookHeaders` to read Kapso's headers case-insensitively.
- Typed message content: `InboundMessage.content` is `Text`, `MediaMessage`, `Location`, `Contacts`,
  `InteractiveReply`, `FlowReply`, `QuickReply`, `Reaction` or `Unknown`.
- `InboundMessage.sender`, `reply_to`, `forwarded`, `referral`, `is_new_conversation` and `dedup_key`.
- `client.media.download()` with a size cap, SHA-256 check and a fallback download URL;
  `MediaTooLarge` and `MediaChecksumMismatch`.
- `UnsupportedPayloadVersion` for webhooks still on payload v1.
- `KapsoError.request_id`: Kapso's `x-request-id`, to quote when asking Kapso support.

### Changed
- Wire models accept every payload Kapso documents: fields Kapso can omit are optional, and
  unknown keys are kept in `model_extra` instead of dropped.
- `InboundMessage.text` is the voice-note transcript for audio, and the option's title for
  button and list replies.
- `parse()` also drops passive messages (handled by another app on Meta Business Agent numbers).
- `InboundMessage.sender_phone`, `sender_user_id` and `contact_name` are now read-only properties
  over `sender` (still in `model_dump()`); construct with `sender=Sender(...)` instead.
- `repr()` of `InboundMessage` no longer shows `text`.
- `KapsoError.status_code` is `None` for errors raised on the client side. Network errors now
  raise `KapsoError` instead of raw `httpx` exceptions.
- API error messages redact the API key if a server echoes it, and `{"errors": ...}` responses
  are read too. IDs passed to the client are escaped in URL paths.
- Validation errors no longer echo the payload (`hide_input_in_errors`), so logging one can't leak
  phone numbers or message text.
- Internals of `kapso.webhooks.parse` moved: `to_text` and `to_media` now live in
  `kapso.webhooks.content` and take a `Content` and a wire `Message`; `normalize` was removed.
  Import from `kapso` instead: the module layout is not public API.
- `InboundMessage(...)` requires `content=` and `sender=` when built by hand.

## [0.1.0a2] - 2026-11-30

### Fixed
- Cap dependencies at their current major versions (`httpx<1`, `pydantic<3`). With pre-releases
  allowed (e.g. `uv add --prerelease=allow`), 0.1.0a1 could resolve httpx `1.0.devN`, which has no
  `httpx.AsyncClient`, and fail on import.

### Changed
- Smaller source distribution: only the package, tests and docs.

## [0.1.0a1] - 2026-11-30

First alpha.

### Added
- `verify()`: constant-time check of Kapso's `X-Webhook-Signature` (HMAC-SHA256 of the raw body),
  safe on missing or malformed headers.
- Pydantic models for `whatsapp.message.*` webhook payloads, single and batched (buffering on),
  including image, document, audio and video media.
- `parse()`: turns a verified delivery into a flat `list[InboundMessage]`, ignoring status events,
  outbound messages and imported history.
- `KapsoClient` (async, httpx) with `client.messages.send_text(...)`, returning the new message's WAMID.
- `KapsoError` with `status_code`, `code` and Kapso's message for every API error shape.
- Example FastAPI receiver that verifies, parses and replies from a background task.
