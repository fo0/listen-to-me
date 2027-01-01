"""Configuration handling: JSON file in the platform config directory."""

from __future__ import annotations

import copy
import json
import logging
import math
import os
import sys
import tempfile
import time
from pathlib import Path

from . import sounds
from .choices import default_mute_targets

log = logging.getLogger(__name__)

DEFAULT_ASSISTANT_PROMPT = """\
You are a dictation post-processor. You receive the raw output of a \
speech-to-text engine.

Your job:
- Fix punctuation, capitalization and obvious transcription mistakes.
- Remove filler words and false starts (uh, um, "you know", "äh", "ähm") \
unless they carry meaning.
- Apply formatting the speaker explicitly dictates (e.g. "new paragraph", \
"bullet list", "quote ... end quote").
- Keep the language of the input text. Never translate.
- Do not add, summarize or omit content.

Return ONLY the cleaned text — no explanations, no quotes, no markdown fences.\
"""

DEFAULT_FILLER_PHRASES = """\
# Phrases Whisper invents for a take that contains no speech, one per line
# ("#" comments and blank lines are ignored). Matching is case-insensitive and
# ignores surrounding punctuation and whitespace, and a phrase only counts when
# it is the WHOLE transcript — so the base form is enough, no need for both
# "Vielen Dank" and "Vielen Dank!". Brackets and parentheses are part of the
# comparison — that is what tells the annotation "[Musik]" from somebody
# dictating the word "Musik" — so each bracketing style needs its own line.
Vielen Dank
Vielen Dank für Ihre Aufmerksamkeit
Untertitel von Stephanie Geiges
Untertitelung des ZDF, 2020
Untertitel im Auftrag des ZDF, 2021
Copyright WDR
Thank you
Thanks for watching
Thank you for watching
Subtitles by the Amara.org community
[Musik]
[Music]
(Musik)
(Music)
[Applaus]
[Applause]
[Gelächter]
[Laughter]\
"""

# A starting point, meant to be replaced with the user's own flow (minutes,
# a summary, a translation) — this one only cleans the transcript up.
DEFAULT_SYSTEM_AUDIO_PROMPT = """\
You are a transcript editor. You receive the raw output of a speech-to-text \
engine that recorded computer audio — a call, a meeting or a video, not a \
dictation.

Your job:
- Fix punctuation, capitalization and obvious transcription mistakes.
- Keep speaker turns readable where the transcript shows them: one turn per \
line, speaker labels kept as they are.
- Keep the language of the input text. Never translate.
- Do not summarize, comment on or add content unless this prompt says so.

Return ONLY the cleaned text — no explanations, no quotes, no markdown fences.\
"""

DEFAULTS: dict = {
    # Global hotkey in pynput format, e.g. "<ctrl>+<alt>+<space>".
    "hotkey": "<ctrl>+<alt>+<space>",
    # "toggle": press once to start, again to stop. A modifier-only combo
    # (e.g. "<ctrl>+<alt>") fires on its release instead, and only if no other
    # key went down meanwhile (hotkeys.Hotkeys._tap_release).
    # "hold": true push-to-talk — record only while the keys are held down.
    "hotkey_mode": "toggle",
    # The key that discards the running microphone take, like "Cancel recording"
    # in the tray menu, in the same format, e.g. "<esc>" (cancel_key.CancelKey).
    # Empty = off. Never a system-audio take: a meeting is recorded while the
    # user works in other windows, where the key has its uses.
    "cancel_hotkey": "",
    # The key that inserts the newest transcript of the history once more, in the
    # same format, e.g. "<f8>" (insert_last.InsertLast). Empty = off.
    "insert_last_hotkey": "",
    # Whisper language code ("auto" = detect automatically).
    "language": "auto",
    # Whisper model: preset name (tiny/base/small/…) or any CTranslate2
    # model id from Hugging Face. Downloaded automatically on first use.
    "model": "small",
    # Where downloaded models are stored. null = the Hugging Face default
    # cache (~/.cache/huggingface/hub). A full path, or one below the home
    # folder as "~/…" (see expand_model_dir).
    "model_dir": None,
    # Transcription backend: "faster-whisper" (NVIDIA CUDA / CPU, default),
    # "openvino" (Intel CPU / GPU / NPU — needs the optional openvino-genai
    # package: pip install openvino-genai, or the [openvino] extra) or
    # "parakeet" (NVIDIA Parakeet TDT via ONNX, fastest — needs the
    # [parakeet] extra). See choices.BACKENDS / transcriber.create_transcriber.
    "backend": "faster-whisper",
    # Device for the faster-whisper and parakeet backends: auto / cpu / cuda.
    # (The openvino backend has its own openvino_device below.)
    "device": "auto",
    # CTranslate2 compute type: auto / int8 / int8_float16 / float16 / float32.
    # "auto" = int8 on the CPU, float16 on a GPU that supports it — resolved
    # against the installed CTranslate2 (transcriber.resolve_runtime), never
    # CTranslate2's "default", which runs the float16 presets as float32 on
    # a CPU. The two float16 types exist only on a GPU: on the CPU they count
    # as "auto".
    "compute_type": "auto",
    # OpenVINO device (openvino backend): auto / cpu / gpu / npu.
    # "auto" prefers the GPU, then the NPU, then the CPU.
    "openvino_device": "auto",
    # Precision of the pre-converted OpenVINO model to download: int8 (small +
    # fast, recommended), fp16 (most accurate) or int4 (smallest).
    "openvino_precision": "int8",
    # Which ONNX variant of the Parakeet model to download (parakeet backend):
    # int8 (small + fast on CPU, recommended) or fp32 (most accurate, GPU).
    "parakeet_quantization": "int8",
    # Which Parakeet model the parakeet backend runs: "parakeet-tdt-0.6b-v3"
    # (NVIDIA's multilingual original, 25 languages), "parakeet-primeline-de"
    # (primeline's German fine-tune — more accurate for German, German only)
    # or "fluid-speech-pro" (FluidVoice's fine-tune — more accurate in all 25
    # languages, about half as fast on a CPU).
    # An unknown value runs the default with a log line — see
    # parakeet_models.MODELS / parakeet_model().
    "parakeet_model": "parakeet-tdt-0.6b-v3",
    # Which device class Settings → Engine → "Auto-configure for this PC"
    # optimizes for ("Optimize for:"): auto (the full recommendation order) /
    # cpu / gpu / npu. Steers the next recommendation only — the engine keys
    # above change when one is accepted and saved. An unknown value counts as
    # auto (autoconfig.normalize_target); the setup wizard always uses auto.
    "autoconfig_target": "auto",
    # How that recommendation weighs accuracy against speed ("Focus:"):
    # quality / balanced / speed. Steers the next recommendation only, like
    # autoconfig_target; an unknown value counts as balanced
    # (autoconfig.normalize_focus). The setup wizard always uses balanced.
    "autoconfig_focus": "balanced",
    # The model of a hosted engine (`backend` openai / google / litellm); empty =
    # the provider's recommended one (cloud_providers.default_model).
    "cloud_model": "",
    # Live text with a model that has no stream: the joined phrases are the final
    # text. True sends the whole recording again at the end instead, which gives
    # better text where two phrases meet and doubles the cost. Nothing without
    # overlay.live_preview, or with a model that has a stream.
    "cloud_final_pass": False,
    # The connections to the hosted providers (ADR-0015), shared by the main and
    # the fallback engine. A recording is sent to the provider a `backend` key
    # names, and to nobody else. The keys are stored in plain text, like
    # assistant.api_key.
    "cloud": {
        "openai": {"api_key": ""},
        "google": {"api_key": ""},
        # The address of the proxy, with or without "/v1"; any other server with
        # OpenAI's /v1/audio/transcriptions works as well.
        "litellm": {"base_url": "", "api_key": ""},
    },
    # A second engine for the time the one above cannot be used: a local main
    # engine while the graphics card's memory (VRAM) is nearly full (#524) — its
    # model is then unloaded, so its memory goes to whichever program filled the
    # card — and a hosted one while the provider does not answer (#567). See
    # engine_fallback.py and cloud_outage.py. The section keeps the name it had
    # before the second reason.
    "vram_fallback": {
        "enabled": False,
        # VRAM usage of the card in percent, the app's own model included, at
        # which the fallback engine takes over (10–99). The app returns once
        # the usage — with the primary model counted back in — has stayed a
        # few points below it for several readings.
        "threshold_percent": 70,
        # Seconds between two readings (1–600).
        "interval_seconds": 5,
        # Seconds a hosted engine may stay silent before it counts as
        # unreachable (3–120); a long recording gets more, and without a fallback
        # engine it is at least 30.
        "cloud_timeout_seconds": 10,
        # Seconds between two questions whether it answers again (10–3600),
        # asked only while it did not.
        "cloud_retry_seconds": 60,
        # The fallback engine: the same keys, with the same values, as the
        # engine keys above. Everything else (language, prompt, beam size,
        # model folder, CPU threads) is shared with the primary engine.
        "backend": "faster-whisper",
        "model": "small",
        "device": "cpu",
        "compute_type": "auto",
        "openvino_device": "npu",
        "openvino_precision": "int8",
        "parakeet_model": "parakeet-tdt-0.6b-v3",
        "parakeet_quantization": "int8",
        "cloud_model": "",
    },
    # PortAudio input device index, null = system default.
    "input_device": None,
    # The name `input_device` had when it was picked; the two are written
    # together. Indices are positional, so the name is what the pick goes by
    # (device_picks): the microphone is used wherever it is listed now, and a
    # stranger at its index is not. "" (a config from before this key; empty it
    # when editing the index by hand) = the index alone, until a take or a
    # re-scan resolves it and fills the name in.
    "input_device_name": "",
    # Hard cap for a single recording.
    "max_seconds": 300,
    # Toggle-mode microphone takes only: stop the recording by itself once the
    # microphone has stayed quiet for this many seconds after speech was heard
    # (diagnostics.SilenceWatch). 0 = off — the take runs until the hotkey is
    # pressed again. Never for hold mode (releasing the key ends the take) or
    # for system audio (a pause in a meeting is not the end of it).
    "auto_stop_silence": 0,
    # A second global hotkey that records what the computer PLAYS (a meeting,
    # a video) instead of the microphone, through a loopback/monitor input
    # device the OS provides ("Monitor of …" on Linux, "Stereo Mix" or a
    # virtual cable on Windows). An empty hotkey means this second recording
    # source is off entirely. When it contains the microphone's hotkey, or the
    # other way round, the larger combination wins (hotkeys.Hotkeys.register).
    "system_audio": {
        "hotkey": "",
        "hotkey_mode": "toggle",
        # PortAudio *input* device index of the loopback/monitor capture
        # device — an input, not the output device it mirrors. null =
        # auto-pick the best detected candidate. Like input_device the null
        # default carries no type information, so _coerce passes whatever is
        # stored here through unchanged and it is resolved later.
        "device": None,
        # The name `device` had when it was picked, exactly as
        # `input_device_name` above. The pick is recorded from — whatever it is
        # called — while a device of that name is listed; with "" only a device
        # whose name looks like a loopback capture is accepted at the index,
        # and only such a one is given its name without being picked again.
        # Emptied again when one of several devices of this name is gone and
        # nothing in the name says loopback: which one was picked can no longer
        # be told, and it may be a microphone in the room.
        "device_name": "",
        # A longer cap than max_seconds above: a recorded meeting is not a
        # dictation.
        "max_seconds": 900,
        # Where the transcript of such a take goes. true (default): inserted
        # at the cursor, like a dictation. false: copied to the clipboard
        # instead (and kept in the history as always), for a recorded meeting
        # whose transcript arrives minutes later, when the cursor is in
        # whatever window the user has moved on to — the persistent form of
        # "Don't insert this transcript". An explicit choice of destination, so
        # it copies even when clipboard_copy is "off"; a copy that fails falls
        # back to the history, or to the cursor when the history did not keep
        # it (App._copy_system_transcript).
        "insert_at_cursor": True,
        # ESCAPE HATCH, not a feature switch. The frozen Windows build ships
        # its own portaudio.dll (#194, ADR-0010) because the one in the
        # sounddevice wheel enumerates no WASAPI loopback device; once ours is
        # loaded, nothing reverts to the wheel's. A DLL that loads but fails
        # Pa_Initialize would therefore break ALL audio — microphone dictation
        # included — with no recovery until a new release is dispatched, and
        # nothing in CI captures audio with it (the release runner has no audio
        # hardware). Setting this to false makes `portaudio.prepare_library_path`
        # leave PATH alone, so sounddevice loads its own copy exactly as a
        # source install does: it costs loopback capture on Windows and nothing
        # else. Deliberately NOT in the Settings UI — it is a lever a support
        # instruction names, and the README settings table is where a user
        # finds it. Ignored everywhere but a frozen build that carries the DLL.
        "bundled_portaudio": True,
    },
    # How to insert text at the cursor: "paste" (clipboard + Ctrl+V) or "type".
    "injection_mode": "paste",
    # Add one space after every inserted transcript, so the next dictation
    # into the same field does not stick to the end of this one ("…the
    # report.Next sentence"). Off by default: a single-line field (a search
    # box, a file name) would otherwise end in a space nobody asked for.
    # Applies to both injection modes and to the end of live typing; never to
    # the history or a transcript copied to the clipboard for recovery.
    "append_space": False,
    # Leave out the period Whisper ends a transcript with, so a dictated chat
    # message or search term does not end in one ("see you at noon."). Only a
    # single final "." goes — an ellipsis, "?" and "!" stay. Off by default.
    # Same reach as append_space: what reaches the cursor (both injection
    # modes and the end of live typing), never the history or a recovery copy.
    "drop_final_period": False,
    # Experimental: type already-stable parts of the transcript at the cursor
    # WHILE recording instead of waiting for the end. Append-only (never
    # deletes or corrects), always simulated typing (never paste) and plain
    # text only: control characters are stripped and typing pauses while
    # Ctrl/Alt/Shift/Win is physically held, so no accidental key combination
    # can fire. Skips the assistant post-processing (it rewrites the whole
    # text, but typed text can't be taken back). faster-whisper backend only;
    # in hold mode only for hotkeys without modifiers (e.g. <f9>).
    "live_typing": False,
    # Whether a finished transcript also goes to the clipboard:
    # "on_failure" (default) = only when it could not be inserted at the cursor,
    # so it can be pasted manually instead of being fetched from the history;
    # "always" = every transcript stays on the clipboard (this suppresses
    # restore_clipboard — putting the old content back would undo it);
    # "off" = never touch the clipboard beyond what paste mode needs.
    "clipboard_copy": "on_failure",
    # Paste mode only: put the previous clipboard content back after the
    # Ctrl+V (injector._paste); clipboard_copy = "always" suppresses it.
    "restore_clipboard": True,
    # Desktop notifications (tray.py) and the audible start/stop cue — the
    # cue is Windows only (winsound, see App._beep / sounds.play).
    "notifications": True,
    "beep": True,
    # Which cue plays: a key of sounds.STYLES, or sounds.CLASSIC for the old
    # 880/520 Hz winsound.Beep. Anything else plays the default (beep_cue).
    # sounds.py owns the style keys, so the default is read from there.
    "beep_sound": sounds.DEFAULT_STYLE,
    # Cue volume in percent, 0-100 (clamped by beep_cue); the classic beep
    # has a fixed volume and ignores it.
    "beep_volume": sounds.DEFAULT_VOLUME,
    # When the stop cue plays: "stop" (the recording stops) or "text" (its
    # text is ready); choices.STOP_CUE_TIMES.
    "beep_stop_at": "stop",
    # Start with the OS: registry Run key / LaunchAgent / XDG autostart entry
    # (autostart.py).
    "autostart": False,
    # When true the app starts silently into the tray; when false (default)
    # the settings window opens on launch so the app is visibly running.
    "start_in_tray": False,
    # Floating always-on-top status icon.
    "overlay": {
        "enabled": True,
        # Keep the icon above every other window and re-apply that continuously.
        # Windows strips WS_EX_TOPMOST behind Qt's back (an explorer restart
        # does it to every topmost window, fullscreen apps take the band for
        # themselves), and Qt's raise_() never puts it back — the icon is then
        # still there but buried, which reads as "it vanished". Off leaves it an
        # ordinary window that other windows may cover.
        "always_on_top": True,
        # How big the floating icon is drawn: "small" (48 px), "normal"
        # (64 px, the size it always had) or "large" (96 px). Anything else
        # degrades to "normal" (see overlay.icon_size): the default is a
        # string, so _coerce lets every string through.
        "size": "normal",
        # How the icon is drawn: "standard", "classic", "modern" or "fancy"
        # (icon_styles.ICON_STYLES). Anything else degrades to "standard".
        "style": "standard",
        # Its outline: "round", or a bar with text in it, "line" with one line
        # and "card" with two (icon_shapes.ICON_SHAPES). Anything else degrades
        # to "round".
        "shape": "round",
        # Whether a bar shows the live text and the finished one itself. Off, it
        # has only the animation, and they appear in the bubble as with "round".
        "icon_transcript": True,
        # How fast text runs through a bar, in percent of the usual speed, 50-300
        # (clamped by icon_text.icon_text).
        "icon_text_speed": 100,
        # Paint the icon faded (overlay.IDLE_OPACITY) while the app is idle, so
        # it no longer sits as a solid spot over the window underneath; it
        # turns solid for a take, a transcription, a transcript in it, a download
        # and while the pointer is on it. Off by default — the icon every install
        # knows.
        "fade_when_idle": False,
        # Briefly show the transcribed text after a recording, in a bubble or in
        # a bar; overlay.preview_anchor below decides where a bubble appears.
        "show_preview": True,
        # Experimental: transcribe in the background *while* recording and show
        # a rolling live preview of what was understood so far, in the same
        # bubble. Costs CPU; a hosted engine is sent the audio for it (ADR-0016).
        "live_preview": False,
        # Whether the one notification about that was shown (cloud_live).
        "live_preview_cloud_told": False,
        # How long the finished transcript stays visible (seconds).
        "preview_seconds": 6,
        # Where both previews above are drawn: "icon" (default) next to the
        # floating icon, wherever it was dragged; "cursor" below-right of the
        # mouse pointer, so the text appears on the monitor — and beside the
        # window — actually being dictated into (#196). Anything else here
        # degrades to "icon": this key's default is a string, so _coerce lets
        # every string through, and an unknown value must not leave the bubble
        # unplaced (see overlay.preview_anchor).
        "preview_anchor": "icon",
        # Saved position of the floating icon (null = bottom right): of the
        # round one, whatever `shape` is (icon_shapes.window_at). "x"/"y"
        # are desktop coordinates; "screen" identifies the monitor the icon was
        # left on (EDID identity, else the device name) and "rel_x"/"rel_y" are
        # the position inside that monitor. The monitor anchor is what survives
        # a reboot: desktop coordinates move whenever the arrangement, a
        # resolution or the primary screen changes — see overlay_place._screen_key.
        "x": None,
        "y": None,
        "screen": None,
        "rel_x": None,
        "rel_y": None,
    },
    # Optional Whisper initial prompt (domain vocabulary hint, not an instruction).
    "initial_prompt": "",
    # Deterministic find/replace rules applied to every finished transcript,
    # one "find => replace" per line (blank lines and "#" comments allowed).
    # Matching is case-insensitive and on whole words; the replacement is
    # inserted verbatim, "<newline>" in it as a line break. Where initial_prompt
    # only biases recognition, this fixes what the recognizer got wrong anyway —
    # see replacements.apply_replacements.
    # Not applied to live typing (that text is already at the cursor).
    "replacements": "",
    # Drop a transcript that is nothing but a phrase Whisper made up for
    # silence. Its training data is subtitle-heavy, so a take with no speech
    # comes back as a closing phrase ("Vielen Dank.", "Thank you.") or a
    # subtitle credit, and the app inserts a sentence nobody spoke. Neither
    # vad_filter nor faster-whisper's no_speech_threshold catches it: the
    # hallucination is high-confidence, so avg_logprob stays good and the
    # segment survives every quality gate. Only a match against the WHOLE
    # transcript drops a take — the same phrase inside a longer text was
    # really spoken. Skipped for live typing: that text is already at the
    # cursor and cannot be taken back. The list lives in filler_phrases, one
    # phrase per line with "#" comments and blank lines allowed, exactly like
    # replacements above — see DEFAULT_FILLER_PHRASES for the matching rules.
    "filler_filter": True,
    "filler_phrases": DEFAULT_FILLER_PHRASES,
    # Voice-activity filter that skips silence before decoding (faster-whisper
    # backend only; openvino and parakeet ignore it).
    "vad_filter": True,
    # Decoding beam size (faster-whisper backend only): 5 = best accuracy
    # (default), 1 = greedy — roughly 1.5-2x faster at slightly lower accuracy.
    "beam_size": 5,
    # CPU threads faster-whisper decodes with when it runs on the CPU (ignored
    # on CUDA). 0 = automatic: the performance cores, at least 4 (CTranslate2's
    # fixed default, which ignores the core count) and at most 8. Held to 1-64 and to the logical
    # processor count at the point of use (cpuinfo.resolve_cpu_threads).
    "cpu_threads": 0,
    # Keep a local history of transcribed text so a lost transcript can be
    # recovered from Settings → History. Stored in history.json next to this
    # config file. While this is on, the audio of every take is kept as well,
    # for recording_retention_days, in failed_takes_dir() (machine-local, see
    # there) — so a take can be transcribed again. Off stores neither.
    "history_enabled": True,
    # How many days the recording of a take is kept before it is deleted
    # (1-7, held to that range at the point of use). Purged at startup, hourly
    # while the app runs, and whenever the recordings are listed.
    "recording_retention_days": 1,
    # Try a transcription that failed once more, automatically, before the
    # take is reported as failed (the model is unloaded in between).
    "transcription_auto_retry": True,
    # How many of the most recent transcripts to keep. Applied when a
    # transcript is added and when the settings are saved.
    "history_max": 200,
    # Delete transcripts older than this many days (0 = keep them until
    # history_max trims them). Applied when a transcript is added, when the
    # settings are saved, at startup and hourly while the app runs.
    "history_days": 0,
    # In-app updater (checks the GitHub Releases of this repo).
    "update_check_on_start": True,
    "include_prereleases": False,
    # Install a found update without a click (#508, ADR-0014): checks on
    # startup and every 4 hours, downloads and verifies the stable release in
    # the background and swaps it in once the app is idle. Only on the frozen
    # Windows build, and never while insecure_ssl is on. While it runs, its
    # own checks stand in for update_check_on_start.
    "auto_update": True,
    # Skip TLS certificate verification for every outbound HTTPS connection:
    # the Whisper model downloads, the assistant and the updater — including
    # the exe download that replaces the running program file (ADR-0006,
    # superseding ADR-0002; see netutil.py). Only for corporate proxies that
    # intercept HTTPS with a self-signed certificate — insecure, leave off
    # otherwise.
    "insecure_ssl": False,
    # Optional LLM post-processing via an OpenAI-compatible API (e.g. Ollama).
    "assistant": {
        # Post-process microphone transcripts (the microphone profile).
        "enabled": False,
        # Any OpenAI-compatible endpoint; the default is a local Ollama.
        "base_url": "http://localhost:11434/v1",
        # Sent as a Bearer token when set; empty for Ollama. A secret: stays
        # in this local file, never logged.
        "api_key": "",
        "model": "llama3.2",
        "system_prompt": DEFAULT_ASSISTANT_PROMPT,
        # Held to 0.0-2.0 and 5-600 seconds where they take effect
        # (assistant._TEMPERATURE_RANGE / _TIMEOUT_RANGE).
        "temperature": 0.2,
        "timeout": 120,
        # Second profile, for the transcript of recorded system audio (see
        # the system_audio section above): a dictation wants punctuation and
        # filler removal, a recorded meeting minutes or a summary. The
        # connection is shared (base_url, api_key, temperature, timeout),
        # only the switch, the model and the prompt are separate. "enabled"
        # and "system_prompt" above keep their meaning — they ARE the
        # microphone profile, deliberately not renamed so no existing
        # config.json needs a migration.
        "system_audio": {
            "enabled": False,
            # Empty = use the shared "model" above.
            "model": "",
            "system_prompt": DEFAULT_SYSTEM_AUDIO_PROMPT,
        },
    },
    # Mute other applications (Discord, Teams, …) while a recording runs, so the
    # dictation isn't transmitted into a voice call. Each target sends a global
    # mute keybind — configure the SAME combination here and in that app.
    "integrations": {
        # Master switch — off by default; turn it on (Settings → Integrations)
        # when you dictate during voice calls. Individual targets are enabled
        # below.
        "mute_while_recording": False,
        # Each target: name, whether it's enabled, the keybind (pynput format)
        # and the mode. "hold" = push-to-mute (key held while recording),
        # "toggle" = toggle-mute (tapped once at start and once at stop).
        # The presets carry each app's documented mute keybind so it doesn't
        # have to be looked up, and all ship disabled — see
        # choices.MUTE_PRESETS, which is the single source of truth and also
        # holds the per-app setup note the Settings page shows. A stored list
        # replaces this one wholesale (_merge/_coerce), so an existing config
        # keeps its targets on upgrade and reaches the presets through the
        # Integrations page's "Add app" menu instead.
        "targets": default_mute_targets(),
    },
}


def open_path(path: str | os.PathLike[str]) -> bool:
    """Open a folder (or file) in the platform's file manager. User-invoked.

    Returns whether the handler was launched, so a caller that promised to
    show something can say it could not — a click that logs and then does
    nothing visible is indistinguishable from a dead menu entry. Callers that
    have nothing to add ignore it and keep the log line as the only report.
    """
    path = str(path)
    try:
        if sys.platform == "win32":
            os.startfile(path)  # noqa: S606 — user-invoked
            return True
        import subprocess

        cmd = ["open", path] if sys.platform == "darwin" else ["xdg-open", path]
        subprocess.Popen(cmd)
        return True
    except Exception:
        log.exception("could not open %s", path)
        return False


def default_model_dir() -> Path:
    """The Hugging Face hub cache faster-whisper downloads models into
    when no custom model folder is configured (mirrors huggingface_hub, which
    expands ``~`` and variables in both of its own)."""

    def expanded(value: str) -> Path:
        return Path(os.path.expandvars(os.path.expanduser(value)))

    hub_cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if hub_cache:
        return expanded(hub_cache)
    hf_home = os.environ.get("HF_HOME")
    if hf_home:
        return expanded(hf_home) / "hub"
    return Path.home() / ".cache" / "huggingface" / "hub"


def expand_model_dir(value):
    """The model folder as stored or typed, a leading ``~`` replaced by the
    home folder. The libraries take the path literally: ``~/models`` became a
    folder named ``~`` in whatever directory the app was started from (#534).
    Applied where the value enters — `Config.load` and the Settings field — so
    every engine gets the same folder. Anything but text passes unchanged,
    like in `_coerce`."""
    return os.path.expanduser(value) if isinstance(value, str) else value


def _stored_model_dir(value):
    """`expand_model_dir` for the value of config.json, where a relative path
    counts as not set: it named another folder on every start from another
    directory, and Settings refuses one for that reason."""
    folder = expand_model_dir(value)
    if folder and isinstance(folder, str) and not Path(folder).is_absolute():
        log.warning("model_dir %r is not a full path — using the default folder", value)
        return DEFAULTS["model_dir"]
    return folder


def config_dir() -> Path:
    # `or`, not a .get() default: a set-but-empty variable must count as unset
    # (the XDG spec says so explicitly) — Path("") is the current directory,
    # which would scatter config/history/lock files across launch locations.
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming"))
        return base / "ListenToMe"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / "ListenToMe"
    base = Path(os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config"))
    return base / "listen-to-me"


FAILED_TAKES_DIR_NAME = "failed-takes"


def failed_takes_dir() -> Path:
    """Where the audio of every take is kept for "recording_retention_days",
    so it can be transcribed again (#363, #506, `failed_takes.py`) —
    deliberately NOT beside the config.

    `config_dir()` is ``%APPDATA%``, the *roaming* profile on Windows: in a
    corporate domain, roaming profiles and folder redirection copy it to a
    file server at every logoff, and up to a gigabyte of voice recordings
    would end up there, outliving the purge, Delete… and "Clear
    history…" on this machine. So each platform gets the place that stays
    local and is skipped by backups:

    - Windows: ``%LOCALAPPDATA%`` (machine-local, never roamed) — beside the
      config only when the variable is unset, which a real logon never is;
    - macOS: ``~/Library/Caches`` (Time Machine skips it);
    - Linux and the rest: ``$XDG_STATE_HOME`` or ``~/.local/state`` (the XDG
      home for state that is not worth carrying to another machine).

    Same app folder name as `config_dir`, and the same rule that a set but
    empty variable counts as unset.
    """
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA")
        base = Path(local) / "ListenToMe" if local else config_dir()
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches" / "ListenToMe"
    else:
        state = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
        base = Path(state) / "listen-to-me"
    return base / FAILED_TAKES_DIR_NAME


# The rotating log file `app._setup_logging` writes, beside the config it
# belongs to. Named here rather than only at the handler, because a dozen
# notifications end in "see the log file" and the surfaces that offer to open
# it must not each spell the name themselves.
LOG_FILE_NAME = "listen-to-me.log"


def log_path() -> Path:
    return config_dir() / LOG_FILE_NAME


def _finite_number(default, value):
    """``type(default)(value)``, or None when that is not a usable number.

    ``json.load`` accepts the ``NaN``/``Infinity`` literals, and ``int()`` of
    those raises (ValueError/OverflowError) — unguarded, one such hand-edited
    key once cost the whole config, not just the broken value. Non-finite
    floats are rejected too: a ``NaN`` max_seconds or temperature fails much
    later, where nothing can report it.
    """
    try:
        coerced = type(default)(value)
    except (ValueError, OverflowError):
        return None
    if isinstance(coerced, float) and not math.isfinite(coerced):
        return None
    return coerced


# Name fragments of config keys whose value must never reach the log: the
# assistant API key and a base URL with "user:password@" in it today, and
# whatever a later option calls its credential.
_SENSITIVE_KEY_MARKERS = ("api_key", "base_url", "token", "secret", "password")


def _is_sensitive_key(key: str) -> bool:
    lowered = str(key).lower()
    return any(marker in lowered for marker in _SENSITIVE_KEY_MARKERS)


def inserts_system_audio(cfg) -> bool:
    """Whether a system-audio transcript goes to the cursor (the default) or
    only to the clipboard — `system_audio.insert_at_cursor`. Anything but an
    explicit off counts as on: the menus read this to name what their Stop
    entry does, and an unreadable config must not turn either into a lie
    about the default."""
    try:
        return cfg["system_audio"]["insert_at_cursor"] is not False
    except Exception:
        return True


def _coerce(key: str, default, value):
    """`value` narrowed to the type its default implies — or `default` when the
    stored value cannot be used at all.

    Same reasoning as the section guard in `_merge`, one level down: a scalar of
    the wrong type slips through the merge just as far and fails much later,
    where nothing can report it. ``"history_max": "many"`` raises inside
    ``App.__init__`` — before the tray, the overlay or any window exists — so
    the app simply never appears and only the log file says why. Repairing the
    plausible hand-edits (a quoted number) and falling back to the default for
    everything else keeps a broken value to the one option it belongs to.

    A default of ``None`` carries no type information (``model_dir``,
    ``input_device``, ``overlay.x/y`` accept null *and* a value), so anything
    stored under such a key is passed through unchanged.
    """
    if default is None:
        return value
    if isinstance(default, bool):
        if isinstance(value, bool):
            return value
        # 0/1 from a hand-edit is unambiguous; nothing else is.
        if isinstance(value, int) and value in (0, 1):
            return bool(value)
    elif isinstance(default, (int, float)):
        # bool is an int subclass — `true` where a number belongs is a mistake,
        # not a 1, so it must not sneak through the isinstance checks below.
        if isinstance(value, bool):
            pass
        elif isinstance(value, (int, float)):
            coerced = _finite_number(default, value)
            if coerced is not None:
                return coerced
        elif isinstance(value, str):
            # "300" instead of 300 is the classic hand-edit; keep the value.
            coerced = _finite_number(default, value.strip())
            if coerced is not None:
                return coerced
    elif isinstance(value, type(default)):
        return value
    if _is_sensitive_key(key):
        # The value is the secret (or a mangled attempt at one): type and
        # length say what is wrong without copying it into the log file.
        log.warning(
            "config key %r holds an unusable %s value (%d chars), expected %s — "
            "keeping the default",
            key, type(value).__name__, len(str(value)), type(default).__name__,
        )
        return default
    log.warning(
        "config key %r holds unusable %s value %.60r, expected %s — keeping the default %r",
        key, type(value).__name__, value, type(default).__name__, default,
    )
    return default


def bundled_portaudio_enabled() -> bool:
    """Whether a frozen build may load the `portaudio.dll` it ships
    (`system_audio.bundled_portaudio`) — read straight off `config.json`,
    without building a :class:`Config`.

    For the one caller that runs before there is anything to build one with:
    `portaudio.prepare_library_path()` is `app.main()`'s first statement, ahead
    of `_setup_logging()`, of Qt, and of the `--version` / `--help` answers.
    A `Config` there would be wrong three times over — it writes the defaults
    file when none exists, it sweeps stale temp files, and it would put that
    work in front of `--version`. So this opens the file, reads one key, and
    keeps the DEFAULTS answer for everything else.

    **Anything unreadable means "on"**, the shipped default: no config file
    (first run), broken JSON, a truncated write, a missing section, a value of
    the wrong type. The escape hatch exists to recover a broken audio stack,
    and a config the app cannot parse must never be what costs the app its
    start — nor the feature that a hand-edit was not even about. `_coerce`
    supplies the type rule so this answers exactly what a normal load would
    (a bool, or the `0`/`1` of a plausible hand-edit; a string "false" is not
    one — it keeps the default and `Config` warns about it later).

    Never raises. Stdlib-only, and no `Config`, no logging setup, no Qt.
    """
    # The literal is the last-resort answer if the section is ever renamed:
    # "on" is the shipped behaviour, and this function may not raise to say so.
    default = bool(DEFAULTS.get("system_audio", {}).get("bundled_portaudio", True))
    try:
        path = config_dir() / "config.json"
        with open(path, encoding="utf-8-sig") as fh:  # as Config.load reads it
            stored = json.load(fh)
        section = stored.get("system_audio")
        if not isinstance(section, dict) or "bundled_portaudio" not in section:
            return default
        value = _coerce("bundled_portaudio", default, section["bundled_portaudio"])
        return value if isinstance(value, bool) else default
    except Exception:
        # Deliberately not log.exception: there is no logging configured yet at
        # the one call site, and a missing config.json is the normal first run.
        return default


# Keys clamp_setting() / beep_cue() have already warned about in this process.
_clamp_warned: set[str] = set()


def clamp_setting(key: str, value, low, high):
    """`value` held to the [low, high] range the Settings page offers for `key`.

    ``_coerce`` fixes the *type* of a stored scalar, not its range: a
    hand-edited ``"max_seconds": 1e9`` is a perfectly good number that lets the
    recorder's chunk list grow for eleven days, and ``"timeout": 0`` raises
    inside urllib3 on every dictation. The consumer clamps at the point of
    use, so the value is fixed where it would fail — and says so once per key
    and process, because most consumers read their key on every take.

    A value that cannot be compared (a type ``_coerce`` let through for a
    key whose default carries none) is returned untouched: the consumer's own
    conversion is what reports that case.
    """
    try:
        if value < low:
            clamped = low
        elif value > high:
            clamped = high
        else:
            return value
    except TypeError:
        return value
    if key not in _clamp_warned:
        _clamp_warned.add(key)
        log.warning(
            "config key %r is %r, outside the %s–%s range — using %r",
            key, value, low, high, clamped,
        )
    return clamped


def beep_cue(cfg) -> tuple[str, int]:
    """The recording cue's ``(style, volume)``: `beep_sound` narrowed to a
    style `sounds.play` knows, `beep_volume` held to 0–100.

    Same split as everywhere else in this file: `_coerce` has already fixed
    the types at load, the range and the choice are fixed here at the point
    of use. A hand-edited or retired style name costs the setting, never the
    cue — it plays the default style, and says so once per process.
    """
    style = cfg["beep_sound"]
    if style not in {key for key, _ in sounds.CHOICES}:
        if "beep_sound" not in _clamp_warned:
            _clamp_warned.add("beep_sound")
            log.warning(
                "unknown beep_sound %.60r — playing %r", style, DEFAULTS["beep_sound"]
            )
        style = DEFAULTS["beep_sound"]
    return style, int(clamp_setting("beep_volume", cfg["beep_volume"], 0, 100))


def _merge(base: dict, override: dict) -> dict:
    """Deep-merge `override` into `base` (the defaults), so new keys appear on
    upgrade without touching what the user configured.

    A stored value that is NOT a dict where the default is one is dropped: it
    would replace a whole nested section (overlay/assistant/integrations) with
    a scalar, and code like ``cfg["overlay"]["enabled"]`` then raises during
    startup — before any UI exists to report it. A hand-edited or truncated
    config.json must cost at most the affected section, never the app. Scalars
    are type-checked against their default by `_coerce` for the same reason.
    """
    for key, value in override.items():
        if isinstance(base.get(key), dict):
            if isinstance(value, dict):
                _merge(base[key], value)
            else:
                log.warning(
                    "config key %r is %s, expected an object — keeping the defaults",
                    key, type(value).__name__,
                )
        elif key in base:
            base[key] = _coerce(key, base[key], value)
        else:
            # A key the defaults don't know (an option of an older build, or a
            # typo): kept verbatim — there is no type to check it against, and
            # nothing reads it.
            base[key] = value
    return base


def _restrict_to_owner(path: Path) -> None:
    """Take group and other off a file's mode (0600 on POSIX), best effort.

    Everything written through :func:`atomic_write_json` is private to the
    user: config.json carries the assistant API key in clear text, and
    history.json every transcript that was ever dictated. The default umask
    leaves both world-readable (0644), so on a shared machine any other local
    account can read the key and the dictation history straight out of the
    config dir.

    Applied to the temp file before the replace, so the target never exists
    with the wider mode even briefly. On Windows os.chmod only toggles the
    read-only bit — harmless here (0600 keeps the file writable), and access
    control comes from the per-user profile directory instead. A filesystem
    that cannot represent the mode (FAT, some network shares) must never cost
    the write itself, hence the catch.
    """
    try:
        os.chmod(path, 0o600)
    except OSError:
        log.debug("could not restrict the permissions of %s", path, exc_info=True)


def _sync_directory(directory: Path) -> None:
    """Best-effort fsync of `directory` itself, so a rename into it survives a
    power loss the way the renamed file's contents already do.

    `os.fsync` on the temp file flushes its *data*; on POSIX the new directory
    entry created by `os.replace` is separate metadata and can still be lost,
    leaving the previous file in place. Integrity is never at stake either way
    (the old file is intact, never truncated) — this is the durability of the
    last write only.

    Windows, the primary target, exposes no directory handle to sync, so the
    open is expected to fail there. A write that already succeeded must never
    be reported as failed over that, hence the two catches and the debug-level
    log: nothing here is actionable for a user.
    """
    try:
        fd = os.open(directory, os.O_RDONLY)
    except OSError:
        log.debug("could not open %s to flush its directory entry", directory, exc_info=True)
        return
    try:
        os.fsync(fd)
    except OSError:
        log.debug("could not flush the directory entry in %s", directory, exc_info=True)
    finally:
        os.close(fd)


def atomic_write_json(path: Path, data) -> None:
    """Write `data` as pretty JSON to `path` atomically: a sibling temp file is
    written and then `os.replace`d over the target, so a crash mid-write never
    leaves a truncated file. The parent directory is created if needed.

    The temp file is fsync'd before the replace. Closing it only hands the
    bytes to the OS cache; without the flush a power loss or OS crash can land
    the rename ahead of the data and leave a zero-length config.json /
    history.json — the very outcome this helper exists to prevent.

    The parent directory is flushed after the replace for the same reason one
    step up — see :func:`_sync_directory`.

    The file is restricted to its owner before the replace — see
    :func:`_restrict_to_owner` for why that matters here.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # A unique temp name per writer: two processes saving the same file (the
    # accepted old-build/new-build coexistence, or an unguarded fallback run)
    # would otherwise truncate each other's temp file mid-write and rename the
    # mangled result into place — the exact corruption this helper prevents.
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        _restrict_to_owner(tmp)
        os.replace(tmp, path)
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    # Outside the try on purpose: the replace has happened, so the write is
    # done and there is no temp file left to clean up — a failure to flush the
    # directory must not enter the cleanup path.
    _sync_directory(path.parent)


def sweep_stale_tmp(directory: Path, max_age_s: float = 3600.0) -> None:
    """Best-effort removal of orphaned atomic-write temp files.

    mkstemp gives every writer a unique name, so a hard kill between write
    and replace leaves ``<file>.<random>.tmp`` behind forever (the old fixed
    temp name at least overwrote itself). Age-gated so a concurrent writer's
    in-flight temp file is never touched.
    """
    cutoff = time.time() - max_age_s
    try:
        for tmp in Path(directory).glob("*.tmp"):
            try:
                if tmp.stat().st_mtime < cutoff:
                    tmp.unlink()
                    log.info("removed stale temp file %s", tmp)
            except OSError:
                pass
    except OSError:
        pass


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path if path is not None else config_dir() / "config.json"
        # The config dir collects our own atomic-write leftovers (config and
        # history share it); sweep them once per process start.
        sweep_stale_tmp(self.path.parent)
        # Captured before load(), which writes the defaults when the file is
        # missing. True only on the very first launch — drives the one-time
        # onboarding wizard.
        self.first_run = not self.path.exists()
        # True while the file on disk could not be read: the in-memory data is
        # just the defaults then, and save() must not overwrite what may still
        # be an intact config (e.g. an AV/indexer holding the file at logon).
        # App replaces the defaults that would delete something stored (see
        # app._keep_everything_stored).
        self.load_failed = False
        self.data: dict = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self) -> None:
        try:
            if self.path.exists():
                # -sig: an editor may write a byte order mark (older Notepad
                # does), which json refuses — an intact file, not a corrupt one.
                with open(self.path, encoding="utf-8-sig") as fh:
                    stored = json.load(fh)
                from .cancel_key import migrate

                migrate(stored)
                self.data = _merge(copy.deepcopy(DEFAULTS), stored)
                self.data["model_dir"] = _stored_model_dir(self.data["model_dir"])
            else:
                self.save()
            self.load_failed = False
        except Exception:
            log.exception("could not read %s — using defaults", self.path)
            self.data = copy.deepcopy(DEFAULTS)
            self.load_failed = True

    def save(self) -> bool:
        """Write the config to disk; True when it arrived there.

        Never raises: every caller sits at a UI or worker boundary where an
        unhandled OSError (disk full, read-only dir) would either crash the
        app or — in a --windowed build — vanish into a devnull stderr. The
        False return is the caller's cue to tell the user.

        A config whose *read* failed is preserved, not overwritten: the
        in-memory data is only the defaults, so saving would turn a transient
        read failure into permanent loss of every setting. The unreadable
        file is moved aside once (config.json.bad, replacing any older .bad —
        the newest casualty is the one worth keeping) so later saves work and
        the original stays recoverable; if even that fails, the save is
        refused. A write that fails after the move puts the file back: without
        a config.json the next start would be a first run.
        """
        bad = self.path.with_name(self.path.name + ".bad")
        moved = False
        if self.load_failed:
            try:
                os.replace(self.path, bad)
            except FileNotFoundError:
                pass  # nothing left on disk to preserve
            except OSError:
                log.warning(
                    "not saving %s — the file could not be read at startup and "
                    "may still be intact",
                    self.path,
                )
                return False
            else:
                moved = True
                log.warning("moved the unreadable config aside to %s", bad)
        try:
            atomic_write_json(self.path, self.data)
        except Exception:
            log.exception("could not save %s", self.path)
            if moved:
                try:
                    os.replace(bad, self.path)
                except OSError:
                    log.warning("could not move %s back", bad, exc_info=True)
            return False
        # Only now: until the values are on disk, the file there is still the
        # one that could not be read.
        self.load_failed = False
        return True

    def reset(self) -> bool:
        """Restore every setting to DEFAULTS and write them out. True when they
        arrived on disk (same contract as save()).

        The in-memory data is reset either way, so the running app applies the
        defaults even if the file could not be written — the caller surfaces
        the False. `load_failed` is deliberately left alone: its handling in
        save() moves an unreadable config.json aside to .bad instead of
        overwriting it, which is exactly as useful here (the user gets the
        defaults, the file they could not load stays recoverable).
        """
        log.info("resetting %s to the factory defaults", self.path)
        self.data = copy.deepcopy(DEFAULTS)
        return self.save()

    def __getitem__(self, key: str):
        return self.data[key]

    def __setitem__(self, key: str, value) -> None:
        self.data[key] = value
