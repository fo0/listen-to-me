# API Reference

Listen To Me is a desktop GUI app — it exposes **no served HTTP API**. This file documents the interfaces it _does_ have: a small CLI, the config schema, and the two external HTTP services it _consumes_.

## Command-Line Interface

Entry point: `listen_to_me.app:main` (console scripts `listen-to-me` / `listen-to-me-gui`; also `python -m listen_to_me`).

| Flag          | Effect                                                                                                                                                                                                                                                                                                                                                           |
| ------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--version`   | Print `Listen To Me <version>` and exit `0`. Does **not** import Qt.                                                                                                                                                                                                                                                                                             |
| `--selftest`  | Run the packaging self-test (`selftest.run`); writes `<tempdir>/listen-to-me-selftest.log`, exits non-zero on failure. Used by CI after the PyInstaller build.                                                                                                                                                                                                   |
| `-h`/`--help` | Print `app._usage()` (the flag list + where the config lives) and exit `0`. Imports no Qt. A function, not a module constant, so the config dir is resolved per run instead of at import time.                                                                                                                                                                   |
| _(unknown)_   | Any argument that is not one of the above: names it on stderr, adds `Did you mean <flag>?` when one is close (`app._closest_flag`: case-insensitive, `difflib` cutoff 0.6, plus `-v`/`-?`/`/?`), points at `--help` and exits `2`. Checked **before** the known flags, so a typo next to a valid flag is not masked. Guarded by the `CLI flags` self-test check. |
| _(none)_      | Launch the tray app. A single-instance guard (named mutex on Windows, `flock()`-ed `instance.lock` in the config dir on POSIX) makes a second launch exit quietly after pinging the running instance to show itself over loopback port `52697`.                                                                                                                  |

Own flags are stripped before Qt sees `sys.argv` (`sys.argv[:1]`), so they never clash with Qt options.

## Configuration Schema

Config is a JSON file in the platform config dir (`config.py → config_dir()`):

- Windows: `%APPDATA%\ListenToMe\config.json`
- Linux: `~/.config/listen-to-me/config.json`
- macOS: `~/Library/Application Support/ListenToMe/config.json`

The authoritative schema is `DEFAULTS` in `src/listen_to_me/config.py` (deep-merged over the stored file, so new keys appear automatically on upgrade). Top-level groups: hotkey/model/device settings, `system_audio` (the second recording source: its own hotkey, hotkey mode, loopback device, length cap and the `bundled_portaudio` escape hatch), `overlay`, `assistant` (with a nested `assistant.system_audio` profile for that source's transcripts), `integrations`, `cloud` (key and address per hosted provider, shared by both engines), `vram_fallback` (the second engine for the time the main one cannot be used: `enabled`, `threshold_percent` / `interval_seconds` for a local main engine, `cloud_timeout_seconds` / `cloud_retry_seconds` for a hosted one, and the engine keys `backend` … `cloud_model`; everything else is shared with the main engine), plus `history_*`, `update_*` flags. When adding a key: update `DEFAULTS`, wire it into `settings_ui.py` (exceptions: `system_audio.bundled_portaudio`, a support lever deliberately kept out of the Settings UI, and the `overlay.x` / `y` / `screen` / `rel_x` / `rel_y` position the floating icon saves itself), and reflect it in the settings table in `docs/guide/settings.md` (`## config.json reference`).

`history.json` (next to the config) stores recent transcript **text only**. The audio lives in a separate store: `config.failed_takes_dir()` — machine-local, deliberately not the roaming config dir: `%LOCALAPPDATA%\ListenToMe\failed-takes`, `$XDG_STATE_HOME`/`~/.local/state/listen-to-me/failed-takes`, `~/Library/Caches/ListenToMe/failed-takes` — keeps the audio of every take — `<id>.wav` + `<id>.json` (`time`, `source`, `seconds`, `error`, `status`: `pending` / `ok` / `empty` / `failed`) — for `recording_retention_days` (1–7, default 1) so Settings → History can play it (`playback.py`) and transcribe it again, and only while `history_enabled` is on (`failed_takes.py`). A transcript and its recording share the take's `time`, which is how the History page joins them. `transcription_auto_retry` (default `true`) tries a failed transcription once more before it is reported.

## Consumed External Services

### Hosted engines — OpenAI, LiteLLM, Google Gemini (`cloud_client.py`, optional, ADR-0015)

- **Endpoints:** OpenAI and LiteLLM `POST /v1/audio/transcriptions` (multipart); Google `POST /v1beta/interactions` (JSON, the WAV as base64). Model lists: `GET /v1/models`, LiteLLM `GET /model/info` first (what a model does and what is behind an alias), Google `GET /v1beta/models`.
- **Auth:** `Authorization: Bearer <key>`, Google `x-goog-api-key: <key>`, from `cfg["cloud"][provider]`. Never in a URL, a log line or an error message (`netutil.redact`; a `CloudError` carries no chained exception, whose text a traceback would log).
- **Request:** the take as 16 kHz mono WAV in pieces of at most five minutes, the language and the initial prompt. `gpt-transcribe` takes `languages[]` instead of `language`; Google takes `language_codes` with a region, `custom_vocabulary` instead of a prompt, and always `"store": false` (its default keeps the interaction for weeks). A model that answers 400/422 is asked once more without the hints, and from then on without them. The whole exchange runs under a wall clock (`_in_time`), since the timeouts of `requests` cover single waits only.
- **Failure mode:** every failure is a `CloudError` with a `kind`: `unreachable` and `busy` (an outage that ends by itself), `key`, `rejected`. A wrong Google key is an HTTP 400 with the reason `API_KEY_INVALID`. What follows: `agent_docs/key-patterns.md → Hosted engines`.

### Assistant — OpenAI-compatible Chat Completions (`assistant.py`, optional)

- **Endpoint:** `POST {base_url}/chat/completions` (default `base_url` = `http://localhost:11434/v1`, i.e. local Ollama; works with LM Studio, llama.cpp, OpenWebUI, or a hosted API).
- **Auth:** `Authorization: Bearer <api_key>` when `assistant.api_key` is set (stored in the user's local config).
- **Request:** `model`, `messages` (system prompt + the raw transcript), `temperature`, `timeout` — all from `cfg["assistant"]`.
- **Use:** post-processes the transcript (punctuation, filler removal, dictated formatting). On any failure the raw transcript is inserted instead (fail-soft).

### Updater — GitHub Releases API (`updater.py`)

- **Endpoint:** GitHub Releases of `fo0/listen-to-me`.
- **Use:** the startup check notifies about releases newer than the running build; the Updates page lists the release history (newer, installed, older — one request, "Show more" pages through it locally) with changelogs, and on a frozen Windows build downloads a newer `.exe` and swaps it in on restart.
- **Automatic updates** (`autoupdate.py`, `autoupdate_rules.py`, ADR-0014): with `auto_update` on (default) and a frozen Windows build, checks on startup and every 4 hours (wall clock; 15 min backoff after a failure, doubling up to the interval — about 6 requests a day, under the unauthenticated 60/h limit), downloads the newest stable, size- and sha256-verifiable release to `<exe>.auto-update.exe` without the icon's progress display, and swaps it in through `apply_update_windows` once `autoupdate_rules.idle_blocker` is clear. Never while `insecure_ssl` is on. The attempt record (loop guard + quiet-restart marker + the failed-download backoff, `download_failed`) is `auto-update.json` next to `config.json`; one that exists but cannot be read installs nothing automatically for the session.
- **Failure mode:** best-effort — a network/API error is silent (startup check, automatic checks back off) or surfaced in the Updates page; an automatic download/verify/swap failure is a forced notification pointing at Updates, and that tag is not retried automatically.

### Model download — Hugging Face Hub

- Every backend fetches its model from Hugging Face on first use into the HF hub cache (or `model_dir`); later loads are fully offline (`local_files_only`). faster-whisper downloads its own, the OpenVINO and Parakeet backends call `huggingface_hub.snapshot_download` (`transcriber_openvino.py`, `parakeet_models.fetch_files`). No direct HTTP code in this repo — `netutil.bound_hub_requests()` sets the hub client's TLS switch and time limits.

## Internal Event Interface

`App.post(kind, payload)` is the thread-safe channel from any background thread to the main loop. Event kinds handled in `app.py → _handle`: `toggle`, `hotkey_press`, `hotkey_release`, `hotkey_shortcut`, `preview_text`, `flash_text`, `toggle_hotkey_pause`, `toggle_overlay`, `hide_overlay`, `set_language`, `set_input_device`, `toggle_assistant`, `reset_overlay_position`, `unload_model`, `cancel`, `escape`, `copy_last`, `copy_original`, `copy_text`, `auto_stop`, `stream_died`, `take_kept`, `done`, `retry_take`, `transcribe_file`, `playback_done`, `notify`, `progress`, `activate`, `settings`, `updates`, `update_check_result`, `help`, `history`, `open_config`, `open_log`, `notification_clicked`, `auto_update`, `engine_fallback`, `factory_reset`, `quit_request`. This is the app's real "API surface" for wiring new triggers.

Three of them carry a **take id** as their payload: `auto_stop` and `stream_died` are posted from PortAudio's callback thread, `escape` from the listener of `esc_cancel.py`, and all three are gated by `App._owns_take(payload)`, so an event that sat in the queue across a stop/start pair cannot end the wrong recording (a `None` payload keeps the old state-only behaviour). The rest ignore their payload except `toggle` / `hotkey_press` / `hotkey_release` / `hotkey_shortcut` (the recording source, read through `app.event_source`), `preview_text` / `flash_text` (the text to show), `notify` (the message, or a `(message, force)` tuple), `copy_text` (the transcript to put on the clipboard, posted by the "Recent transcripts" menus in `tray.py` / `overlay.py`), `set_language` (the language code the tray's "Dictation language" menu picked — a code outside `choices.LANGUAGES` is logged and dropped, never written to the config), `set_input_device` (the PortAudio input index the tray's "Microphone" menu picked, `None` for the system default — anything else is logged and dropped), `retry_take` (the `failed_takes` store id of the kept recording Settings → History retries — not a running take's id, so `_owns_take` does not gate it), `transcribe_file` (the path of the file Settings → History picked), `notification_clicked` (the clicked notification's message, which `app.notification_target` maps to the place to open), `take_kept` (none — a fresh take's recording is on disk, so an open History page shows its row), `playback_done` (the token of the playback that ended), `help` (the topic to open, empty for the start page), `update_check_result` (`(releases, checked_at, complete)` from the startup update check), `engine_fallback` (whether the fallback engine should be the active one), `auto_update` (a tuple from the automatic-update workers, handed to `AutoUpdater.handle`: `("checked", releases, checked_at, complete)`, `("check_failed",)`, `("downloaded", release, path)`, `("download_failed", release, message, lasting)`) and `progress` (`None` to clear the indicator, or a `(label, fraction, done, total)` tuple from `App.progress`). When adding a kind, wire it into `_handle` and add it to the list above.

<!-- Generated by claude-code-optimizer v1.51.1 -->
