# Memory — Long-Term

Stable project knowledge. **Read at session start.** Rules: `agent_docs/memory_process.md`.

Only what has no other guard lives here. A gotcha whose fix a `selftest` check locks in, or whose rule an on-demand doc already carries, sits in `agent_docs/memory_archive/` — see _Archive_ at the bottom and **grep there before re-deriving anything.**

## Architecture Decisions

Structured decisions live in `docs/adr/`. Grep there before contradicting one, and reverse one only with a new ADR that supersedes it — never by editing the accepted one.

- **ADR-0005** — merging and releasing need an explicit user command, but an owner-authorized routine counts as one (non-destructive change sets with green verification only). Supersedes ADR-0004. (#21)
- **ADR-0006** — `insecure_ssl` covers every connection, the updater's exe download included. Supersedes ADR-0002. **Don't re-add a `verify=True` to `updater.py`.** (#20)
- **ADR-0007** — PySide6 (Qt 6) is the UI toolkit, and the app's one large dependency. Back-filled 2026-08-17.
- **ADR-0015** — a recording leaves the machine only for the hosted provider the user selected as main or fallback engine; nothing the app picks by itself (wizard, Auto-configure, recommended fallback) is hosted. Google gets `store: false` in **every** file request (its default keeps the audio), no redirect is followed. Supersedes ADR-0008; in part superseded by ADR-0016. (#567)
- **ADR-0016** — with `overlay.live_preview` on (default off) a hosted engine gets audio **while the recording runs**: a full-stream model over one WebSocket whose transcript is the result, any other a phrase per pause, and the phrases joined are the result: every second is paid for once. Sending the whole take again at the end is the option `cloud_final_pass` (default off, twice the price). **Never switch on Google's session resumption** (keeps the audio up to 24 h). Supersedes ADR-0015 **in part**. (#569)
- **ADR-0009** — system audio is captured through an OS-provided loopback/monitor **input** device, never a WASAPI loopback stream; no candidate = **refuse the take**, never fall back to the default input (that is a microphone). (#191)
- **ADR-0014** — updates install automatically (`auto_update`, default on) on the frozen Windows build only, only verifiable stable releases, only when `idle_blocker` is clear, **never while `insecure_ssl` is on**; `auto-update.json` is the loop guard — don't retry a tag the running build failed to reach. (#508)
- **ADR-0010** — the Windows release **builds and ships its own `portaudio.dll`** (WASAPI loopback, pinned by commit SHA), so every output device has a `… [Loopback]` input and no `Stereo Mix` is needed; a source install keeps the wheel's binary. Supersedes ADR-0009 **in part** — only its rejected "ship a newer DLL" alternative; the capture path is unchanged. Cost: that binary answers for _all_ audio in the exe. (#192 decided, #194, #195)

## Gotchas & Pitfalls

- **A factory reset is an App operation, not a settings-window one.** Half of what "back to defaults" means lives outside `config.json`: the global hotkey has to be re-registered, the OS autostart entry actually removed, the transcriber rebuilt for the default backend, the floating icon placed where a fresh install puts it. So Settings only confirms and posts `factory_reset`; `App._factory_reset` resets the config, calls `apply_settings()` and only _then_ runs the wizard — the order matters, because the wizard can be cancelled and what keeps running must be the reset app, not the configuration the user just discarded. The icon uses `Overlay.reapply_position()` (re-reads the config), never `reset_position()` — that one _saves_, which would write coordinates into a config that is supposed to be factory-clean. `_resetting` guards the wizard's nested event loop against a second reset being drained into it. (#111, 2026-08-17)

## Failed Approaches

_(none recorded yet — superseded designs live in the archive: the TCP-port single-instance lock, the editable model combo, `is_enabled()`-only autostart, caret probing to detect an unfocused paste.)_

## External Dependencies

- **faster-whisper / CTranslate2** — models download from Hugging Face on first use into the HF hub cache (or `model_dir`); later loads are offline (`local_files_only`). GPU needs the NVIDIA CUDA 12 libraries or it falls back to CPU. (2026-07-19)
- **pynput** — global hotkey + synthetic keypress behavior differs per OS (X11 auto-repeat, macOS/Windows send no release on hold). Imported lazily; needs an X display on Linux only when actually used. Two traps that cost real debugging — the 1.8 `HotKey.parse` change and Shift-uppercasing turning a synthetic chord into text — are in the 2026-08 archive; read it before touching `keymap.py` or `integrations.py`. (2026-07-19)
- **sounddevice / PortAudio** — mono float32 @ 16 kHz (what Whisper expects); device index from settings, `None` = system default. A loopback/monitor input usually refuses that format, so `Recorder` opens it at the device's own rate and converts in the callback — **what the recorder stores is 16 kHz mono whatever the stream ran at** (`Recorder.resampling` says whether it converted; `stream_format` reports the stream, not the buffers). PortAudio itself never resamples. The frozen Windows build talks to the `portaudio.dll` it bundles, not the wheel's (ADR-0010). (2026-07-19, extended 2026-09-10)

## User Preferences

- **Trusted dependencies stay unpinned; no Hugging Face account.** Lower-bound pins only, so updates arrive automatically — don't propose caps "for safety"; the release `--selftest` is the guard. Model conversions we would host need another home than Hugging Face (e.g. a GitHub Release asset). (2026-10-06)
- **No new tooling without approval** — there is intentionally no linter/formatter/type-checker/test-framework. Don't add ruff/black/mypy/pytest to make a check pass; match style by hand. (2026-07-19)
- **Windows-first**, Linux/macOS paths kept coherent. (2026-07-19)
- **Every agent-config rule is stated in exactly one place; the others point at it.** Three that were pruned back and should not be rebuilt: reviews run **on demand** via the `basic-review` skill — don't re-add "every implementation triggers a review" to `agent_docs/review_process.md`; Dependabot PRs route like any other PR — don't re-add a separate dep-bot PR workflow to the `pr` skill, `/pr merge` already covers them; the `gh` → `mcp__github__*` fallback is stated once in `agent_docs/mcp_catalog.md` — skills link to it instead of each restating a different variant. (2026-08-02)
- **`permissions.allow` holds one `mcp__<server>__*` glob per spelling and nothing a glob already covers.** 16 redundant per-tool entries were pruned on 2026-08-02; they granted nothing the globs didn't. Self-heal by _appending_ a missing glob, never per-tool names, and never a `deny`/`ask` entry. The two `mcp__github__(un)subscribe_pr_activity` entries stay only because there is deliberately no `mcp__github__*` glob. (2026-08-02)

## Archive

- `agent_docs/memory_archive/2026-12.md` — the floating icon's position anchored to a monitor identity, the overlay watchdog's probes and repair ladder, hold mode vs. a synthesized mute tap, why a PortAudio version string never tells our DLL from the wheel's, `SO_REUSEADDR` on Windows, no guessable path in the shared temp dir, OpenVINO's `CACHE_DIR` and the CUDA 12 / 13 split — each locked in by a self-test (archived 2026-12-29)
- `agent_docs/memory_archive/2026-07.md` — Qt/Windows UI traps locked in by `gui_smoke` checks (QSS `:disabled` specificity, ghost widgets, combo/label minimum width, theme-switch repaint, untrusted history values, overlay watchdog), autostart + single-instance design history, Parakeet/huggingface_hub dependency quirks (archived 2026-07-30)
- `agent_docs/memory_archive/2026-09.md` — the two invariants `CLAUDE.md → Key Patterns` now carries verbatim (never touch Qt from a worker, keep heavy imports lazy — **both still in force**), CTranslate2's `"default"` compute type vs. `"auto"` (locked in by the "compute type resolution" selftest), why no model download hands out a progress callback (`progress.DownloadWatcher`'s byte counting), which model presets have no OpenVINO conversion (`OPENVINO_UNSUPPORTED_MODELS`, selftest-guarded), the `--windowed` `sys.stdout is None` trap (also in `development_notes.md`), and the full measurement of the `sounddevice` wheel's PortAudio (no `PaWasapi_IsLoopback` export, no `[Loopback]` string — superseded in part by ADR-0010, still true from source) (archived 2026-09-10)
- `agent_docs/memory_archive/2026-08.md` — the CUDA→CPU fallback at inference time, mute-keybind behaviour of Discord/Zoom/Slack/Teams/OBS and the two pynput traps behind it, the injector's "a successful insertion proves nothing" + `sanitize_typed_text` rule, `Config.save()`'s preserve-the-unreadable-file contract, the wheel-event guard, the autostart-verifies-itself rule, the overlay bubble segfault, and the Qt-free / requirements-sync rules (archived 2026-08-17)
