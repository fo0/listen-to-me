# ADR-0015: Hosted engines are a choice of the user, never a default

- **Status:** Accepted — supersedes ADR-0008; partly superseded — "nothing is sent while a recording still runs", the trade-off "no live preview" and `"store": false` for Google's live connection by ADR-0016
- **Date:** 2026-12-28
- **Decider(s):** user (owner request, #567) / agent (the design)
- **Tags:** privacy, transcription, network, fallback

## Context

The owner asked for hosted speech-to-text beside the local engines: OpenAI, Google Gemini and LiteLLM, with an API key, and with the fallback engine taking over when a provider cannot be reached. ADR-0008 allowed no transcription request to leave the machine, ruled out a cloud fallback altogether and set the terms for a hosted engine: opt-in, named as such where it is chosen, never the default.

What it protected still counts: the hotkey records whatever is said at the desk, so where that goes must be one deliberate decision, not a side effect.

## Decision

We will offer hosted engines as further values of `backend`, and send a recording to a provider only while the user has selected that provider, as the main or as the fallback engine, and entered what it needs. A new installation, the setup wizard, _Auto-configure_ and _Recommend a fallback_ select engines on this PC only, and the Engine page names the server the recordings go to. Every request to Google carries `"store": false` _(its live connection has no such field: ADR-0016)_, no request follows a redirect, and nothing is sent while a recording still runs _(superseded by ADR-0016)_.

## Consequences

### Positive

- Without a selected provider the app is what it was: no account, no key, no transcription request.
- A provider that does not answer, is at its limit or refuses the key costs no recording: the take that finds out is transcribed by the other engine, and the app returns by itself (`cloud_outage.py`).
- One key per provider serves the main and the fallback engine.

### Negative / Trade-offs

- "Nothing you say leaves this PC" is now true per configuration, not for the app as such.
- The API keys lie in plain text in `config.json`, like the assistant's.
- No live typing and no live preview _(superseded by ADR-0016)_ with a hosted engine: each look at the running recording would be another paid request.
- The model ratings and prices in `cloud_providers.RATINGS` are a snapshot and have to be kept up by hand.

### Neutral

- Anthropic is not offered: its API takes no audio (checked 2026-12-28).
- `vram_fallback` keeps its name, although it now covers both reasons to switch.

## Alternatives Considered

- **Fall back to a hosted engine by itself when the local one fails** — rejected: ADR-0008's objection to an unasked upload stands. A hosted fallback runs only if the user picks one.
- **A page of its own for providers, or one ordered list of engines** — rejected by the owner in favour of the existing engine dropdown.
- **The providers' SDKs** — rejected: `requests` is in the build already, and three small dialects do not justify new runtime dependencies.
- **Signing in with a ChatGPT or Gemini subscription** — left out for now by the owner; API keys only.

## References

- `cloud_providers.py`, `cloud_client.py`, `transcriber_cloud.py`, `cloud_outage.py`, `engine_fallback.py`; `agent_docs/key-patterns.md` → _Hosted engines_.
- [OpenAI: speech to text](https://developers.openai.com/api/docs/guides/speech-to-text), [Google: audio](https://ai.google.dev/gemini-api/docs/audio), [LiteLLM: audio transcription](https://docs.litellm.ai/docs/audio_transcription).
