# ADR-0016: A hosted engine may send a take while it still runs

- **Status:** Accepted — supersedes ADR-0015 in part: only "nothing is sent while a recording still runs", the trade-off "no live preview with a hosted engine" and, for Google's live connection, which has no such field, `"store": false`. Everything else in ADR-0015 stays in force.
- **Date:** 2026-12-29
- **Decider(s):** user (owner request, #569) / agent (the design)
- **Tags:** privacy, transcription, network, preview

## Context

With an engine on this PC the text can appear in the bubble while the user speaks. ADR-0015 ruled that out for hosted engines, because every look at the running recording would be another paid request. The owner asked for live text there too, as a real stream where the provider has one, and decided that nobody shall pay twice for it.

The app can use such a stream with two models, `gpt-live-transcribe` (OpenAI, or a LiteLLM proxy that offers it under that very name) and `gemini-transcribe-live-1` (Google). To all others it sends finished pieces of audio.

## Decision

We will send audio to the selected provider while a recording still runs, but only while the user has switched on `overlay.live_preview` (default off). The model decides how: one with a stream gets the audio over one WebSocket per take, whose transcript is the result (**full stream**); any other gets a phrase at a time, and the phrases joined are the result (**partial stream**). Switched off while a recording runs, or with another engine, server, key or model selected, no further audio of it is sent before its end.

The phrases follow each other without a gap; only what is silent by the measure of the microphone test is left out. A phrase ends in a clear pause (0.8 s) once five seconds are recorded, in a short one (0.5 s) from 15 seconds on, and after 25 seconds at the quietest spot of the last ten. At the end of the take only the rest is sent, also after a phrase has failed, and not at all when it is nothing but the noise of the room behind a pause. A take that is over before the first cut is sent as without live text.

With `cloud_final_pass` (default off) the phrases are for the preview only and the whole recording is sent again at the end.

## Consequences

### Positive

- Live text works with every hosted model, in the same bubble and behind the same switch as with a local engine.
- Every second of a recording is paid for once, with either kind: live text costs no more than the model does without it.
- A broken stream, or a session refused in the middle, costs no recording: the whole take is sent again over a new connection, then auto retry and the fallback engine follow as before. A provider that hangs is not waited for a second time: they follow at once. A phrase that fails ends the preview of that take, and what was understood before is kept.
- No new dependency: `PySide6.QtWebSockets` is part of Qt.

### Negative / Trade-offs

- With the switch on, a take that is cancelled has already been sent in part.
- The model hears each phrase of a partial stream on its own. The text can be worse where two of them meet, and with the language on automatic a short phrase can be taken for another language. `cloud_final_pass` avoids both and costs double.
- What a model makes up for a noise between the last word and the hotkey, a cough or some typing, stays in the text: the app looks for that in a piece only when nobody seems to speak in it, else in the whole text alone.
- A proxy that asks for the login of the Windows user gets it from Qt, unlike with `requests`. It is the proxy the system names, and a browser does the same; a server never gets it.
- Every phrase counts towards the provider's limit on requests (Google's free tier: 30 a minute, 300 a day). The five seconds keep to the first, nothing to the second.
- A stream that breaks, and a take whose phrases or rest fail for good, is sent again as a whole, so that part of it is paid for twice.
- A full stream is no gain in quality. OpenAI's costs almost four times as much as `gpt-transcribe` for a slightly higher word error rate; Google's costs twice as much as `gemini-transcribe-1`.
- ADR-0015's `"store": false` goes out with every Google request that has the field; the live connection has none. Session resumption, which would keep the audio for up to 24 hours, is therefore never switched on. OpenAI keeps abuse-monitoring logs of its realtime endpoint for up to 30 days, of its transcription endpoint none ("Your data" page, read 2026-12-29).
- **Unverified:** neither live connection was tested with a real API key.

### Neutral

- A full-stream model uses the same connection after the recording when the switch is off, for a retried recording and for an audio file.
- Live typing at the cursor stays off with a hosted engine.

## Alternatives Considered

- **Poll the running recording, as the local engines do** — rejected: up to twelve times the price.
- **Only the partial stream** — rejected: the owner wants a real stream where there is one.
- **The `websockets` package or the providers' SDKs** — rejected: a new runtime dependency for what Qt already brings.
- **Always send the whole recording again at the end, for the best text** — rejected by the owner: it is paid for twice. It is the option `cloud_final_pass`.
- **Hand the text so far to the next phrase as its prompt** — not done: untested with these models, and a model that repeats its prompt would write it into the user's text.

## References

- `cloud_stream.py`, `cloud_socket.py`, `cloud_dialects.py`, `cloud_live.py`, `speech_pauses.py`, `cloud_providers.RATINGS`; `agent_docs/key-patterns.md` → _Hosted engines_; prices and word error rates: `docs/guide/settings.md` → _Live text while you speak_.
