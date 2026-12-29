"""Local speech-to-text via faster-whisper (CTranslate2)."""

from __future__ import annotations

import gc
import logging
import os
import sys
import threading
import time

from . import netutil
from .audio import SAMPLE_RATE
from .cloud_providers import is_cloud
from .cpuinfo import resolve_cpu_threads
from .hallucination import segment_drop_reason, strip_foreign_runs
from .prompt_window import PROMPT_TOKEN_BUDGET, estimate_prompt_tokens, prompt_tail

log = logging.getLogger(__name__)

# The live preview only transcribes the most recent part of the recording so
# each pass stays cheap even for long recordings.
_PREVIEW_WINDOW_SECONDS = 30

# The temperatures a window that fails faster-whisper's quality gates is
# re-decoded with (#293). Its default ladder runs to 1.0, and sampling above
# ~0.5 is where Whisper emits random multilingual tokens — the `結, 那个, 这 果`
# tail in the issue — while a window no rung passes keeps its best failed
# attempt, garbage included. Capped here, that attempt is a low-temperature one.
_TEMPERATURE_FALLBACK = (0.0, 0.2, 0.4)

# When a segment looks hallucinated, faster-whisper skips silent stretches
# longer than this many seconds around it instead of decoding them (#293).
# It needs word timestamps — an extra alignment pass per segment — so only
# the final transcription pays for it, never the previews.
_HALLUCINATION_SILENCE_S = 2.0

# Substrings that mark the NVIDIA CUDA GPU being unusable — a missing/unloadable
# library (cuBLAS / cuDNN / the CUDA runtime), a driver mismatch or no device —
# e.g. the classic "Library cublas64_12.dll is not found or cannot be loaded".
# Matched case-insensitively; "cuda" also covers "cudart" and "CUDA-capable".
_CUDA_ERROR_MARKERS = ("cublas", "cudnn", "cuda")

# Transient GPU runtime failures that are NOT a permanent "GPU unavailable"
# condition: out-of-memory just means this run didn't fit. Falling back to the
# CPU for the whole session (and claiming the libraries are missing) would be
# wrong, so these are excluded even though they mention CUDA.
_CUDA_TRANSIENT_MARKERS = ("out of memory", "outofmemory")

# Compute types that only exist on a GPU: CTranslate2 refuses to load a model
# with them on any CPU. Wherever a load ends up on the CPU they are relaxed to
# "auto" — by resolve_runtime(), and by the session fallback's reload key.
_GPU_ONLY_COMPUTE = ("float16", "int8_float16")

# What "auto" means for the compute type, best candidate first, per device.
# Neither of CTranslate2's own answers fits a dictation app: its "auto" picks
# the *fastest* supported type (int8_float16 on a GPU — a precision loss the
# GPU has no need for), and faster-whisper's default, "default", keeps the
# *converted* type — float16 for every Systran/distil preset, which no CPU can
# run, so CTranslate2 silently widens it to float32, the slowest CPU path of
# all. That was this app's "auto" until 2026-09: every default installation
# without an NVIDIA GPU transcribed in float32. On the CPU int8 is 2–4× faster
# at a WER difference below noise; on a GPU float16 keeps the full accuracy.
# The candidates are checked against what the installed CTranslate2 reports
# as supported (float16 needs compute capability ≥ 7.0, int8 needs an
# instruction set the CPU has), never assumed.
_AUTO_COMPUTE_PREFERENCE = {
    "cpu": ("int8", "int8_float32", "float32"),
    "cuda": ("float16", "int8_float16", "int8", "float32"),
}


def resolve_runtime(device: str, compute_type: str) -> tuple[str, str]:
    """The (device, compute_type) pair actually handed to CTranslate2.

    ``device="auto"`` becomes ``"cuda"`` when CTranslate2 sees a CUDA GPU,
    else ``"cpu"``; ``compute_type="auto"`` becomes the first entry of
    _AUTO_COMPUTE_PREFERENCE that device supports. Explicit choices pass
    through untouched, except a GPU-only type on the CPU, which counts as
    "auto": it is what "auto" finding no GPU, or the "Device = CPU" the help
    recommends, leaves behind, and CTranslate2 would fail every take on it.
    Whenever CTranslate2 cannot be asked — not installed,
    a CUDA runtime that throws on the probe — the pair is handed on as
    ``"auto"`` / ``"default"``, i.e. CTranslate2's own resolution (the old
    behaviour), so a failed probe can never prevent a load that would have
    worked. Never raises.
    """
    passthrough = "default" if compute_type == "auto" else compute_type
    try:
        import ctranslate2
    except Exception:
        log.debug("ctranslate2 unavailable for the runtime probe", exc_info=True)
        return device, passthrough
    if device == "auto":
        try:
            count = int(ctranslate2.get_cuda_device_count())
            # Worth a line in the log: "no GPU" and "GPU present but cuBLAS
            # missing" look identical to the user, and this is what tells
            # them apart when the CUDA fallback fires later.
            log.info("ctranslate2 sees %d CUDA device(s)", count)
            device = "cuda" if count > 0 else "cpu"
        except Exception:
            log.debug("CUDA device probe failed — leaving the device to CTranslate2", exc_info=True)
            return "auto", passthrough
    if device == "cpu" and compute_type in _GPU_ONLY_COMPUTE:
        log.info("compute type %s needs a GPU — the CPU runs its automatic choice", compute_type)
        compute_type = "auto"
    if compute_type != "auto":
        return device, compute_type
    try:
        supported = set(ctranslate2.get_supported_compute_types(device))
    except Exception:
        log.debug("compute type probe failed on %s — using CTranslate2's default", device, exc_info=True)
        return device, "default"
    for candidate in _AUTO_COMPUTE_PREFERENCE.get(device, ()):
        if candidate in supported:
            return device, candidate
    return device, "default"


def is_cuda_library_error(exc) -> bool:
    """Whether `exc` means the NVIDIA CUDA GPU is unavailable (missing/unloadable
    library, driver mismatch, no device) rather than a transient runtime error.

    Used to turn the cryptic raw error into an automatic CPU fallback and an
    actionable, user-facing message instead of forwarding the DLL name verbatim.
    Transient failures such as out-of-memory are deliberately excluded so a
    one-off error doesn't permanently downgrade the session to the CPU.
    """
    text = str(exc).lower()
    if not any(marker in text for marker in _CUDA_ERROR_MARKERS):
        return False
    return not any(marker in text for marker in _CUDA_TRANSIENT_MARKERS)


def _model_is_cached(model_name: str, model_dir) -> bool:
    """Whether the model is already on disk, so loading it won't download.

    A local directory is a ready-to-use model. Otherwise probe the Hugging Face
    cache offline (``local_files_only=True`` never touches the network): a
    complete snapshot resolves to a path, a missing or partial one raises. Any
    uncertainty counts as "not cached" so we fall back to the normal,
    download-capable load path — never a false "already downloaded".
    """
    try:
        if os.path.isdir(model_name):
            return True
        from faster_whisper.utils import download_model

        download_model(
            model_name,
            local_files_only=True,
            cache_dir=str(model_dir) if model_dir else None,
        )
        return True
    except Exception:
        return False


def hub_repo_id(model_name: str) -> str | None:
    """The Hugging Face repo a model preset resolves to — the one
    faster-whisper would download from.

    None for a local directory (nothing is fetched) and whenever the preset
    table cannot be read, which costs the download only its progress display.
    The table is faster-whisper's own and private, so it is reached defensively
    rather than mirrored here, where it would silently rot out of date.
    """
    if not model_name or os.path.isdir(model_name):
        return None
    if "/" in model_name:
        return model_name  # an explicit repo id, used verbatim
    try:
        from faster_whisper.utils import _MODELS

        return _MODELS.get(model_name)
    except Exception:
        log.debug("could not resolve the hub repo of %r", model_name, exc_info=True)
        return None


def _download_watcher(model_name: str, model_dir, progress):
    """A DownloadWatcher over the cache folder `model_name` downloads into.

    Falls back to a watcher with no directory (which reports nothing) when the
    repo cannot be resolved — a model download must never fail because its
    progress display could not be set up.
    """
    from .progress import (
        DownloadWatcher,
        drop_cut_off_downloads,
        hub_cache_dir,
        hub_repo_size,
    )

    repo = hub_repo_id(model_name)
    folder = hub_cache_dir(repo, model_dir) if repo else None
    drop_cut_off_downloads(folder)
    total = hub_repo_size(repo) if repo else None
    return DownloadWatcher(folder, total, progress, label=f"Downloading model {model_name}")


def _trim_heap() -> None:
    """Have glibc hand freed memory back to the system. It keeps the arenas of
    a freed model: every load and unload of a Parakeet one left about 650 MB
    more in the process (BACKLOG 99)."""
    if sys.platform != "linux":
        return
    try:
        import ctypes

        ctypes.CDLL(None).malloc_trim(0)
    except (AttributeError, OSError):  # another libc, such as musl
        log.debug("malloc_trim is not available", exc_info=True)


def unload_model(backend, logger, model_attr: str, *cleared: str) -> str:
    """The `unload()` of every backend: drop `backend`'s loaded model (its
    `model_attr`, then each of `cleared`, set to None) so its memory goes back
    to the system. `logger` is the backend module's own.

    Returns "unloaded", "not_loaded" or "busy". Never waits: a load or a
    transcription in flight holds its lock for as long as it runs, and the
    caller is the UI thread. The next `ensure_loaded` loads the model again
    from the local cache — the take after an unload pays that load once.
    """
    if not backend._lock.acquire(blocking=False):
        return "busy"
    try:
        if not backend._use_lock.acquire(blocking=False):
            return "busy"
        try:
            if getattr(backend, model_attr) is None:
                return "not_loaded"
            for name in (model_attr, *cleared):
                setattr(backend, name, None)
        finally:
            backend._use_lock.release()
    finally:
        backend._lock.release()
    # The native model is freed when its last reference goes; a cycle
    # would otherwise keep gigabytes alive until some later collection.
    gc.collect()
    _trim_heap()
    logger.info("transcription model unloaded on request")
    return "unloaded"


def cpu_notice_words(cfg, field: str = "Device") -> tuple[str, str]:
    """(what happened, the setting to change) for a backend's notice that its
    device failed and the CPU took over. The VRAM fallback engine is not handed
    back to the main one, whose memory is what the switch freed, and its device
    is a field of its own on the Engine page (`FallbackConfig`, #534)."""
    if getattr(cfg, "is_fallback", False):
        return "the fallback engine runs on the CPU", "Fallback device"
    return "switched to CPU", field


def create_transcriber(cfg):
    """Build the transcription backend selected by cfg["backend"].

    "faster-whisper" (the default) covers NVIDIA CUDA and the CPU; "openvino"
    covers Intel CPUs/GPUs/NPUs via OpenVINO GenAI; "parakeet" runs NVIDIA's
    Parakeet TDT model via onnx-asr (fastest, not a Whisper model); the ids of
    `cloud_providers` send the recording to a hosted one. All classes
    expose the same surface (ensure_loaded / transcribe / preview / loaded /
    backend), so App never needs to know which one it holds."""
    if cfg["backend"] == "openvino":
        from .transcriber_openvino import OpenVinoTranscriber

        return OpenVinoTranscriber(cfg)
    if cfg["backend"] == "parakeet":
        from .transcriber_parakeet import ParakeetTranscriber

        return ParakeetTranscriber(cfg)
    if is_cloud(cfg["backend"]):
        from .transcriber_cloud import CloudTranscriber

        return CloudTranscriber(cfg)
    return Transcriber(cfg)


class Transcriber:
    backend = "faster-whisper"

    def __init__(self, cfg):
        self.cfg = cfg
        self._model = None
        self._key = None
        self._lock = threading.Lock()  # protects model loading
        self._use_lock = threading.Lock()  # serializes transcription runs
        # When a CUDA/GPU library failure forces the CPU, we record the exact
        # (device, compute_type) config it happened for. The fallback stays
        # active only while the config still asks for that same GPU setup, so
        # changing the device or compute type in Settings automatically retries
        # it — with no re-notify on unrelated saves. Not persisted; a restart
        # clears it too.
        self._cpu_fallback_for: tuple | None = None
        # (device, compute_type) the loaded model actually runs with — the
        # config's "auto" values resolved by resolve_runtime(). None until a
        # model is loaded; reset whenever the model is dropped.
        self._runtime: tuple[str, str] | None = None
        # ((prompt, model key), tail) of the last _initial_prompt() answer:
        # the prompt is tokenised once per edit or model, never once per take.
        self._prompt_memo: tuple | None = None

    @property
    def runtime(self) -> tuple[str, str] | None:
        """(device, compute_type) of the currently loaded model, e.g.
        ("cpu", "int8") for the default config on a machine without a GPU —
        what "auto" resolved to. None while nothing is loaded."""
        return self._runtime if self.loaded else None

    @property
    def _forced_cpu(self) -> bool:
        """Whether the session CPU fallback currently applies. True only while
        the configured device/compute still match the setup that failed on the
        GPU; editing either in Settings makes this False again (a fresh retry)."""
        return self._cpu_fallback_for == (self.cfg["device"], self.cfg["compute_type"])

    def _effective_device(self) -> str:
        """The device to actually load on: the configured one, unless a GPU
        library failure this session forced a fallback to the CPU."""
        return "cpu" if self._forced_cpu else self.cfg["device"]

    def _current_key(self):
        # Evaluate the fallback once so the device and compute type stay mutually
        # consistent even if the config is edited concurrently (no torn key).
        forced = self._forced_cpu
        device = "cpu" if forced else self.cfg["device"]
        compute_type = self.cfg["compute_type"]
        if forced and compute_type in _GPU_ONLY_COMPUTE:
            compute_type = "auto"  # a GPU-only precision can't run on the CPU
        # cpu_threads last, so the indices above stay put. Part of the key
        # because CTranslate2 fixes the thread count when the model is built:
        # a changed value only takes effect through a reload. (On CUDA that
        # reload is for nothing — a rare save, not worth a key per device.)
        return (
            self.cfg["model"],
            device,
            compute_type,
            self.cfg["model_dir"],
            self.cfg["cpu_threads"],
        )

    @property
    def loaded(self) -> bool:
        return self._model is not None and self._key == self._current_key()

    def unload(self) -> str:
        """Drop the loaded model so its memory goes back to the system:
        "unloaded", "not_loaded" or "busy" — see `transcriber.unload_model`."""
        return unload_model(self, log, "_model", "_key", "_runtime", "_prompt_memo")

    def ensure_loaded(self, notify=None, progress=None) -> None:
        """Load the Whisper model, reloading if the settings changed.

        The model is fetched from Hugging Face on first use and cached locally
        (in cfg["model_dir"] if set, otherwise the Hugging Face cache). Every
        later run — including every app restart — only reloads it from that
        cache; there is no second download. The notification reflects which of
        the two is happening instead of always warning about a download.

        `progress(label, fraction, done, total)` — optional — is called from a
        background thread while a download runs, and once with ``label=None``
        when it is over (see progress.DownloadWatcher). It never fires for a
        load from cache, which is the case that needs no progress bar.

        If loading on the GPU fails because the CUDA libraries are missing, it
        automatically falls back to the CPU for this session (see
        _maybe_force_cpu) and retries, so transcription keeps working.
        """
        with self._lock:
            self._ensure_loaded_locked(notify, progress)

    def _ensure_loaded_locked(self, notify=None, progress=None) -> None:
        """Load/reload the model. Caller must hold self._lock."""
        if self._cpu_fallback_for is not None and not self._forced_cpu:
            # The config moved away from the setup that failed: drop the
            # marker so a later RETURN to that GPU setup retries it instead
            # of silently re-forcing the CPU (an explicit re-selection is a
            # retry request).
            self._cpu_fallback_for = None
        key = self._current_key()
        if self._model is not None and key == self._key:
            return
        began = time.monotonic()
        model_name, device, compute_type, model_dir, cpu_threads = key
        # Resolved once per load, right here, so the log line below and the
        # `runtime` property describe the pair the model really runs with.
        run_device, run_compute = resolve_runtime(device, compute_type)
        # Only a CPU load gets an explicit thread count: on CUDA the CPU
        # threads barely matter and faster-whisper's default stays. An "auto"
        # the probe could not resolve leaves the choice to CTranslate2 too.
        # The session CPU fallback reloads through here with device "cpu",
        # so it gets the threads as well.
        threads = resolve_cpu_threads(cpu_threads) if run_device == "cpu" else None
        cached = _model_is_cached(model_name, model_dir)
        if notify is not None:
            if cached:
                notify(f"Loading Whisper model '{model_name}'…")
            else:
                notify(
                    f"Downloading Whisper model '{model_name}' — "
                    "one-time setup, this can take a few minutes."
                )
        if not cached:
            netutil.bound_hub_requests()
        from faster_whisper import WhisperModel

        extra = {} if threads is None else {"cpu_threads": threads}

        def load():
            return WhisperModel(
                model_name,
                device=run_device,
                compute_type=run_compute,
                download_root=str(model_dir) if model_dir else None,
                # Already cached → load straight from disk, skipping the network
                # revision check so restarts are fast and work fully offline.
                local_files_only=cached,
                **extra,
            )

        try:
            if cached or progress is None:
                self._model = load()
            else:
                # Only the downloading load is watched: WhisperModel does the
                # fetching itself, so the bytes are counted where they land.
                with _download_watcher(model_name, model_dir, progress):
                    self._model = load()
        except Exception as exc:
            # Judged by the device the load really went to: a load that
            # resolve_runtime() already placed on the CPU must not be
            # re-labelled a GPU failure because its error text says "cuda".
            if self._maybe_force_cpu(run_device if run_device != "auto" else device, exc, notify):
                # Retry on the CPU. notify=None: _maybe_force_cpu already told the
                # user we switched, so don't repeat the "Loading model…" toast.
                # No progress either — the model is on disk by now.
                self._ensure_loaded_locked(None)
                return
            raise
        self._key = key
        self._runtime = (run_device, run_compute)
        log.info(
            "whisper model %s: %s / %s / %s (dir=%s) — running on %s as %s%s in %.1f s",
            "loaded from cache" if cached else "downloaded",
            model_name,
            device,
            compute_type,
            model_dir,
            run_device,
            run_compute,
            (
                ""
                if threads is None
                else f" with {threads} CPU thread(s) (cpu_threads={cpu_threads!r})"
            ),
            time.monotonic() - began,
        )

    def _maybe_force_cpu(self, device: str, exc: Exception, notify) -> bool:
        """Handle a model load/inference failure.

        If the NVIDIA CUDA GPU is unavailable (missing libraries, driver mismatch
        or no device) and we aren't already on the CPU, switch to the CPU for the
        rest of this session, drop the failed model, notify the user once and
        return True so the caller retries. Otherwise return False — the caller
        should re-raise.
        """
        if self._forced_cpu or device == "cpu" or not is_cuda_library_error(exc):
            return False
        log.warning("GPU transcription unavailable (%s) — using the CPU this session", exc)
        self._cpu_fallback_for = (self.cfg["device"], self.cfg["compute_type"])
        self._model = None
        self._key = None
        self._runtime = None
        if notify is not None:
            now, field = cpu_notice_words(self.cfg)
            notify(
                f"GPU acceleration unavailable — {now} for this "
                "session. Open the tray menu → Help to enable your GPU, or set "
                f"{field} = CPU in Settings → Engine.",
                True,  # force: important even when notifications are off
            )
        return True

    def _decode_segments(self, audio, *, beam_size: int, final: bool = False):
        """Run the model on `audio` and return ([(end_seconds, text), …], info),
        or None when no model is loaded. Caller holds _use_lock. `final` marks
        the transcription that reaches the cursor — only it pays for the word
        timestamps the silence check needs. Every segment passes the #293
        guards of hallucination.py: dropped whole, or stripped of foreign runs."""
        # Snapshot the model: a concurrent CPU fallback (which holds only _lock,
        # not _use_lock) may null self._model between preview()'s loaded-check and
        # here. Bind it once so we never dereference None mid-decode. Returning
        # None instead of raising keeps that transient race a skipped preview
        # tick — transcribe() turns it into an error, its only correct meaning
        # there.
        model = self._model
        if model is None:
            return None
        language = self.cfg["language"]
        configured = None if language in ("", "auto") else language
        extra = {}
        if final:
            extra["word_timestamps"] = True
            extra["hallucination_silence_threshold"] = _HALLUCINATION_SILENCE_S
        segments, info = model.transcribe(
            audio,
            language=configured,
            # Only the tail Whisper reads — and, with the reset below, only
            # for the first 30-s window of the take.
            initial_prompt=self._initial_prompt(model),
            vad_filter=bool(self.cfg["vad_filter"]),
            beam_size=beam_size,
            # Never: a window decoded into garbage would be fed to the next one
            # as its context and seed the same garbage there (#293). The cost
            # is that faster-whisper then resets the prompt after every window,
            # so the initial prompt only conditions the first 30 s of a take.
            condition_on_previous_text=False,
            temperature=_TEMPERATURE_FALLBACK,
            **extra,
        )
        # The language actually decoded: the configured one, or under "auto"
        # the detected one — a take detected as German is judged as German.
        script = configured or getattr(info, "language", None)
        # Previews repeat every tick: their drops go to debug, not one INFO
        # line per tick for the same garbage.
        level = logging.INFO if final else logging.DEBUG
        kept = []
        for segment in segments:
            text = segment.text.strip()
            temperature = getattr(segment, "temperature", 0.0)
            ratio = getattr(segment, "compression_ratio", 0.0)
            reason = segment_drop_reason(
                text, language=script, temperature=temperature, compression_ratio=ratio
            )
            if reason:
                log.log(
                    level,
                    "segment dropped (%s; window temperature=%s, compression_ratio=%s): %.60r",
                    reason,
                    temperature,
                    ratio,
                    text,
                )
                continue
            cleaned = strip_foreign_runs(text, script)
            if cleaned != text:
                log.log(level, "foreign-script run stripped from a segment: %.60r", text)
            kept.append((float(segment.end), cleaned))
        return kept, info

    def _initial_prompt(self, model) -> str | None:
        """What of cfg["initial_prompt"] to hand `model`, None for nothing.

        faster-whisper keeps only the last 223 prompt tokens and cuts wherever
        that falls, usually through a term (#293); `prompt_tail` hands it that
        tail starting on a whole term, counted with the model's own tokenizer
        — the character estimate when it has none or it fails. The prompt
        conditions only the first 30-s window of a take: with
        condition_on_previous_text off, faster-whisper resets it after every
        window. Memoised per prompt and model (caller holds _use_lock), so the
        cut is tokenised and logged once, not once per take."""
        prompt = self.cfg["initial_prompt"] or ""
        key = (prompt, self._key)
        if self._prompt_memo is not None and self._prompt_memo[0] == key:
            return self._prompt_memo[1]
        tokenizer = getattr(model, "hf_tokenizer", None)
        counts: list[int] = []

        def encode(text):
            # The ids faster-whisper itself builds: it encodes " " + prompt.
            ids = tokenizer.encode(" " + text, add_special_tokens=False).ids
            counts.append(len(ids))
            return ids

        tail = prompt_tail(
            prompt,
            encode=encode if tokenizer is not None else None,
            decode=getattr(tokenizer, "decode", None),
        )
        if tail != prompt.strip():
            log.info(
                "initial prompt is %s%d tokens — only the last %d reach the model",
                "" if counts else "about ",
                counts[0] if counts else estimate_prompt_tokens(prompt),
                PROMPT_TOKEN_BUDGET,
            )
        self._prompt_memo = (key, tail or None)
        return tail or None

    def _decode(self, audio, *, beam_size: int, final: bool = False):
        """Run the model on `audio` and return (text, info), or None when no
        model is loaded. Caller holds _use_lock."""
        decoded = self._decode_segments(audio, beam_size=beam_size, final=final)
        if decoded is None:
            return None
        segments, info = decoded
        text = " ".join(part for _end, part in segments if part).strip()
        return text, info

    def transcribe(self, audio, notify=None, progress=None) -> str:
        self.ensure_loaded(notify=notify, progress=progress)
        # Clamp instead of trusting the config file: beam_size 0/negative would
        # crash faster-whisper mid-recording.
        beam_size = max(1, int(self.cfg["beam_size"] or 5))
        try:
            with self._use_lock:
                decoded = self._decode(audio, beam_size=beam_size, final=True)
            if decoded is None:
                raise RuntimeError("Whisper model is not loaded")
            text, info = decoded
        except Exception as exc:
            # The CUDA libraries are often only touched at inference time, so the
            # cuBLAS/cuDNN failure can surface here rather than at load. Fall back
            # to the CPU and retry once instead of failing the transcription.
            if not self._recover_on_cpu(exc, notify):
                raise
            with self._use_lock:
                decoded = self._decode(audio, beam_size=beam_size, final=True)
            if decoded is None:
                # `from exc`: without it the traceback reads as if this retry
                # were an error raised while handling the GPU failure, which
                # buries the cause the user actually needs to see in the log.
                raise RuntimeError("Whisper model is not loaded") from exc
            text, info = decoded
        log.info(
            "transcribed %.1fs -> %d chars (language=%s)",
            len(audio) / SAMPLE_RATE,
            len(text),
            getattr(info, "language", "?"),
        )
        return text

    def _recover_on_cpu(self, exc: Exception, notify) -> bool:
        """After an inference failure, force the CPU and reload there if the
        cause was the missing CUDA libraries. Returns True when the caller should
        retry, False when it should re-raise."""
        with self._lock:
            # The loaded model's resolved device when known — see the load path.
            device = self._runtime[0] if self._runtime else self._effective_device()
            if not self._maybe_force_cpu(device, exc, notify):
                return False
            self._ensure_loaded_locked(notify)
        return True

    def preview(self, audio) -> str | None:
        """Fast, low-quality transcription of the tail of an ongoing recording.

        Returns None when the model isn't loaded yet (the preview must never
        trigger a silent download — that's the real transcribe()'s job, with a
        notification) or when another transcription is already running (previews
        are skipped rather than queued). Uses greedy decoding to stay cheap.
        """
        if not self.loaded:
            return None
        if not self._use_lock.acquire(blocking=False):
            return None
        try:
            audio = audio[-_PREVIEW_WINDOW_SECONDS * SAMPLE_RATE :]
            decoded = self._decode(audio, beam_size=1)
            if decoded is None:
                return None  # concurrent CPU fallback mid-reload — skip this tick
            text, _info = decoded
            return text
        finally:
            self._use_lock.release()

    def preview_segments(self, audio) -> list[tuple[float, str]] | None:
        """Like preview(), but per segment: [(end_seconds, text), …] with the
        end timestamps relative to the start of `audio`. Drives the live-typing
        agreement policy (livetype.py), which needs to know *where* a stable
        segment ends so it can advance its committed-audio offset. The audio is
        deliberately not windowed here — the caller controls the window, and a
        hidden cut would shift every timestamp. Same None contract as preview().
        """
        if not self.loaded:
            return None
        if not self._use_lock.acquire(blocking=False):
            return None
        try:
            decoded = self._decode_segments(audio, beam_size=1)
            if decoded is None:
                return None  # concurrent CPU fallback mid-reload — skip this tick
            segments, _info = decoded
            return [(end, text) for end, text in segments if text]
        finally:
            self._use_lock.release()
