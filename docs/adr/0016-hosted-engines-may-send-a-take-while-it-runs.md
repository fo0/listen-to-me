# ADR-0016: A hosted engine may send a take while it still runs

- **Status:** Accepted — supersedes ADR-0015 in part: only "nothing is sent while a recording still runs", the trade-off "no live preview with a hosted engine" and, for Google's live connection, which has no such field, `"store": false`. Everything else in ADR-0015 stays in force.
- **Date:** 2026-12-29
- **Decider(s):** user (owner request, #569) / agent (the design)
- **Tags:** privacy, transcription, network, preview

## Context

With an engine on this PC the text can appear in the bubble while the user speaks. ADR-0015 ruled that out for hosted engines, because every look at the running recording would be another paid request. The owner asked for live text there too, as a real stream where the provider has one.

The app can use such a stream with two models, `gpt-live-transcribe` (OpenAI, or a LiteLLM proxy that offers it under that very name) and `gemini-transcribe-live-1` (Google). To all others it sends finished pieces of audio.

## Decision

We will send audio to the selected provider while a recording still runs, but only while the user has switched on `overlay.live_preview` (default off). The model decides how: one with a stream gets the audio over one WebSocket per take, whose transcript is the result (**full stream**); any other gets a phrase whenever the speaker pauses, at most one every five seconds, for the preview only, and the whole recording at the end for the text (**partial stream**). Switched off, or with another engine selected, while a recording runs, nothing more of it is sent before its end.

## Consequences

### Positive

- Live text works with every hosted model, in the same bubble and behind the same switch as with a local engine.
- A full stream is paid once: no second request for the final text.
- A broken stream, or a session refused in the middle, costs no recording: the whole take is sent again over a new connection, then auto retry and the fallback engine follow as before. A provider that hangs is not waited for a second time: they follow at once. A phrase that fails only ends the preview of that take.
- No new dependency: `PySide6.QtWebSockets` is part of Qt.

### Negative / Trade-offs

- With the switch on, a take that is cancelled has already been sent in part.
- A partial stream costs about twice the price of the model, and every phrase counts towards the provider's limit on requests (Google's free tier: 30 a minute, 300 a day).
- A full stream is no gain in quality. OpenAI's costs almost four times as much as `gpt-transcribe` for a slightly higher word error rate; Google's costs what its partial stream does.
- ADR-0015's `"store": false` goes out with every Google request that has the field; the live connection has none. Session resumption, which would keep the audio for up to 24 hours, is therefore never switched on. OpenAI keeps abuse-monitoring logs of its realtime endpoint for up to 30 days, of its transcription endpoint none ("Your data" page, read 2026-12-29).
- **Unverified:** neither live connection was tested with a real API key.

### Neutral

- A full-stream model uses the same connection after the recording when the switch is off, for a retried recording and for an audio file.
- Live typing at the cursor stays off with a hosted engine.

## Alternatives Considered

- **Poll the running recording, as the local engines do** — rejected: up to twelve times the price.
- **Only the partial stream** — rejected: the owner wants a real stream where there is one.
- **The `websockets` package or the providers' SDKs** — rejected: a new runtime dependency for what Qt already brings.
- **Join the phrases instead of sending the recording again** — rejected: half the price, but worse text at the seams.

## References

- `cloud_stream.py`, `cloud_dialects.py`, `cloud_live.py`, `cloud_providers.RATINGS`; `agent_docs/key-patterns.md` → _Hosted engines_; prices and word error rates: `docs/guide/settings.md` → _Live text while you speak_.
