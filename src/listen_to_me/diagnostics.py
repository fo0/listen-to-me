"""Self-diagnosis actions for the Settings window: model download, microphone
test, end-to-end transcription test and the hardware/model status probes
behind the Engine page's status card.

Qt-free on purpose: everything here runs on a worker thread and reports back
through plain callables, which the Settings window marshals onto the Qt main
thread via signals (never touch Qt from here). Heavy deps (numpy, sounddevice,
faster-whisper/openvino) are imported lazily inside the functions, matching
the rest of the codebase.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from .audio import SAMPLE_RATE, Recorder
from .choices import SOURCE_MIC, SOURCE_SYSTEM
from .cloud_providers import is_cloud

log = logging.getLogger(__name__)

# Peak levels (float32 full scale = 1.0) separating "no signal at all" from a
# working-but-too-quiet microphone: ~-46 dBFS and ~-26 dBFS. Normal speech at
# a sane input volume peaks well above 0.05.
_SILENT_PEAK = 0.005
_QUIET_PEAK = 0.05

# How often the level callback fires / the cancel flag is polled while a test
# records.
_LEVEL_INTERVAL_S = 0.1


def probe_cuda() -> dict:
    """Whether an NVIDIA CUDA GPU is usable by the faster-whisper backend.

    Returns ``{"available": bool, "count": int, "error": str | None}``. Asks
    CTranslate2 (the engine that would actually run the model) instead of any
    other CUDA binding, so the answer matches what transcription will do. Never
    raises — a missing ctranslate2 or a broken driver is reported as an error
    string so the status card can show *why* nothing was found.
    """
    try:
        import ctranslate2

        count = int(ctranslate2.get_cuda_device_count())
        return {"available": count > 0, "count": count, "error": None}
    except Exception as exc:
        log.debug("CUDA probe failed", exc_info=True)
        return {"available": False, "count": 0, "error": str(exc)}


def probe_openvino() -> dict:
    """Whether the optional OpenVINO backend is installed and which Intel
    devices it sees.

    Returns ``{"installed": bool, "devices": list, "error": str | None}`` where
    each device is ``{"device": "GPU", "name": "Intel(R) Arc(TM) …"}``. The
    install check imports openvino_genai (what the backend actually needs, not
    just openvino); the device list comes from the OpenVINO core so the user
    can see whether their GPU/NPU driver is picked up. Never raises.
    """
    try:
        import openvino_genai  # noqa: F401 — presence check only
    except ImportError:
        return {"installed": False, "devices": [], "error": None}
    except Exception as exc:
        log.debug("openvino_genai probe failed", exc_info=True)
        return {"installed": False, "devices": [], "error": str(exc)}
    devices: list[dict] = []
    error: str | None = None
    try:
        import openvino

        core = openvino.Core()
        for dev in core.available_devices:
            try:
                name = str(core.get_property(dev, "FULL_DEVICE_NAME")).strip()
            except Exception:
                name = ""
            devices.append({"device": str(dev), "name": name})
    except Exception as exc:
        log.debug("OpenVINO device probe failed", exc_info=True)
        error = str(exc)
    return {"installed": True, "devices": devices, "error": error}


def probe_parakeet() -> dict:
    """Whether the optional Parakeet backend is installed: onnx-asr plus the
    ONNX Runtime it runs on (an extra of onnx-asr, so either can be missing).

    Returns ``{"installed": bool, "error": str | None}``. Asks the import
    system whether the modules are there (``find_spec``) instead of importing
    them — onnxruntime takes seconds to load, and loading it is the backend's
    job at the first recording. Never raises.
    """
    import importlib.util

    try:
        missing = [
            name for name in ("onnx_asr", "onnxruntime") if importlib.util.find_spec(name) is None
        ]
    except Exception as exc:  # a broken half-install can raise from find_spec
        log.debug("Parakeet probe failed", exc_info=True)
        return {"installed": False, "error": str(exc)}
    return {"installed": not missing, "error": None}


def probe_cpu() -> dict:
    """What the processor offers, for the engine recommendation.

    Returns ``{"physical_cores": int, "performance_cores": int, "logical":
    int, "avx2": bool | None, "x86": bool | None, "name": str | None,
    "error": str | None}`` — the cpuinfo probes, which answer in-process and
    degrade on their own. The core counts are 0 ("unknown") when the
    platform could not be asked: cpuinfo's logical-processor fallback counts
    hyper-threads and would overstate the processor. Never raises: should a
    probe fail anyway, the core counts stay at 0 and avx2/name at None, the
    answers that recommend the lightest engine.
    """
    from . import cpuinfo

    result = {
        "physical_cores": 0,
        "performance_cores": 0,
        "logical": 1,
        "avx2": None,
        "x86": None,
        "name": None,
        "error": None,
    }
    try:
        result["logical"] = cpuinfo.logical_cpus()
        if cpuinfo.topology_known():
            result["physical_cores"] = cpuinfo.physical_cores()
            result["performance_cores"] = cpuinfo.performance_cores()
        result["avx2"] = cpuinfo.has_avx2()
        result["x86"] = cpuinfo.is_x86()
        result["name"] = cpuinfo.cpu_name()
    except Exception as exc:
        log.debug("CPU probe failed", exc_info=True)
        result["error"] = str(exc)
    return result


def model_cache_status(snapshot: dict) -> dict:
    """Whether the model the snapshot describes is already on disk (so loading
    it won't download). Disk-only, never touches the network, never raises.

    Returns ``{"target": str, "cached": bool, "error": str | None}`` — target
    is what would be fetched (the Hugging Face repo id for the OpenVINO
    backend and for the selected Parakeet model, the model id otherwise);
    error carries the "this preset has no OpenVINO conversion" message so the
    status card can warn before a download is even attempted.
    """
    model = str(snapshot.get("model") or "")
    model_dir = snapshot.get("model_dir")
    if is_cloud(snapshot.get("backend")):
        return {"target": "", "cached": True, "error": None}  # nothing to download
    try:
        if snapshot.get("backend") == "openvino":
            from .openvino_models import _model_is_cached, openvino_model_repo

            repo = openvino_model_repo(model, snapshot.get("openvino_precision") or "int8")
            return {"target": repo, "cached": _model_is_cached(repo, model_dir), "error": None}
        if snapshot.get("backend") == "parakeet":
            from .parakeet_models import parakeet_model
            from .transcriber_parakeet import _model_is_cached, _quantization

            parakeet = parakeet_model(snapshot.get("parakeet_model"))
            quantization = _quantization(str(snapshot.get("parakeet_quantization") or "int8"))
            return {
                "target": parakeet.repo,
                "cached": _model_is_cached(parakeet, quantization, model_dir),
                "error": None,
            }
        from .transcriber import _model_is_cached

        return {"target": model, "cached": _model_is_cached(model, model_dir), "error": None}
    except Exception as exc:  # e.g. a preset without an OpenVINO conversion
        return {"target": model, "cached": False, "error": str(exc)}


def hardware_status(snapshot: dict) -> dict:
    """Everything the Settings status card shows, in one worker-thread call:
    CUDA availability, OpenVINO install/devices and the model cache state —
    plus the CPU and whether the Parakeet backend is installed. All but the
    model cache state is what ``autoconfig_hardware.hardware_from_status``
    reads."""
    return {
        "cuda": probe_cuda(),
        "openvino": probe_openvino(),
        "parakeet": probe_parakeet(),
        "cpu": probe_cpu(),
        "model": model_cache_status(snapshot),
    }


def record_clip(
    device: int | str | None,
    seconds: float,
    on_level: Callable[[float], None] | None = None,
    is_cancelled: Callable[[], bool] | None = None,
):
    """Record ``seconds`` of audio and return it as a 1-D float32 numpy array.

    ``on_level`` (optional) receives the recent peak (0.0–1.0) every ~100 ms,
    called from this worker thread. ``is_cancelled`` (optional) is polled at
    the same rate; returning True stops the recording early.
    """
    import numpy as np

    recorder = Recorder()
    try:
        # start() inside the try: if the stream opens but starting it fails,
        # the finally still runs stop(), which closes the opened handle.
        recorder.start(device=device, max_seconds=max(1, int(round(seconds))))
        # round() before int(): 5.0 / 0.1 is 49.99… in floats — plain int()
        # would silently record one tick (0.1 s) short.
        for _ in range(int(round(seconds / _LEVEL_INTERVAL_S))):
            if is_cancelled is not None and is_cancelled():
                break
            time.sleep(_LEVEL_INTERVAL_S)
            if on_level is not None:
                tail = recorder.snapshot(max_frames=SAMPLE_RATE // 5)
                peak = float(np.max(np.abs(tail))) if len(tail) else 0.0
                on_level(min(1.0, peak))
    finally:
        audio = recorder.stop()
    return audio


def clip_stats(audio) -> dict:
    """Peak/RMS statistics and a verdict for a recorded clip.

    The verdict classifies what the microphone test heard: "silent" (no signal
    at all — wrong device, OS permission, hardware mute), "quiet" (a signal
    arrives but is too low for reliable recognition) or "ok".
    """
    import numpy as np

    seconds = len(audio) / SAMPLE_RATE
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    rms = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
    if peak < _SILENT_PEAK:
        verdict = "silent"
    elif peak < _QUIET_PEAK:
        verdict = "quiet"
    else:
        verdict = "ok"
    return {"peak": peak, "rms": rms, "seconds": seconds, "verdict": verdict}


# Length of one block `block_peaks` judges: the app's poll interval, so a pause
# is measured to a tenth of a second whatever the poll happened to collect.
_SILENCE_BLOCK_S = 0.1


def block_peaks(audio) -> list[tuple[float, float]]:
    """``(peak, seconds)`` for every `_SILENCE_BLOCK_S` block of `audio`. A
    shorter remainder at the end is a block of its own, with its own length:
    the poll never collects an exact multiple of a block, and counting each
    remainder as a whole block would make a pause look longer than it was."""
    import numpy as np

    block = max(1, int(SAMPLE_RATE * _SILENCE_BLOCK_S))
    samples = np.abs(np.asarray(audio, dtype="float32").ravel())
    return [
        (float(samples[i : i + block].max()), len(samples[i : i + block]) / SAMPLE_RATE)
        for i in range(0, len(samples), block)
    ]


class SilenceWatch:
    """When a running microphone take has been quiet long enough after speech
    to stop by itself (`auto_stop_silence`, toggle mode only).

    Fed the blocks of each new piece of the take (`block_peaks`). A block
    reaching `_QUIET_PEAK` — the level the microphone test calls working — is
    speech and restarts the count; anything below is quiet. Nothing counts
    before the first speech, so a take never ends while the user is still
    gathering their first sentence. Errs toward recording on: a noisy room
    whose floor reaches speech level never stops a take, it is simply left to
    the hotkey, which is what a take without this option does anyway.

    Pure Python, so the self-test runs it on the CI runner, which has no numpy.
    """

    def __init__(self, seconds: float):
        self.seconds = float(seconds)
        self.heard_speech = False
        self.quiet_for = 0.0

    def feed(self, blocks) -> bool:
        """Account for the next ``(peak, seconds)`` blocks; True once the quiet
        stretch after speech has reached `seconds`."""
        for peak, seconds in blocks:
            if peak >= _QUIET_PEAK:
                self.heard_speech = True
                self.quiet_for = 0.0
            elif self.heard_speech:
                self.quiet_for += seconds
        # The tolerance keeps thirty 0.1 s blocks from summing to just under 3.
        return self.heard_speech and self.quiet_for + 1e-6 >= self.seconds


def no_speech_message(verdict: str, source: str = SOURCE_MIC) -> str:
    """What to tell the user about a recording that produced no text.

    A transcript comes back empty for two very different reasons, and both used
    to read "No speech detected.": the engine really heard nothing usable, or
    the device never delivered a signal at all — the wrong input device is
    selected, a hardware mute switch is on, the OS revoked the permission. The
    second one is fixed in seconds, but only once something says so: dictating
    into a dead microphone looks exactly like a dictation the model failed to
    understand, and the user repeats the take instead of checking the device.

    `source` is the take's recording source, and it decides *which* device the
    diagnosis names. A system-audio take reading "No sound reached the
    microphone — check the input device … and whether the microphone is muted"
    sends the user to a device that is working perfectly: the take was pointed
    at a loopback device, and the fixes are different ones (nothing was
    playing, the wrong monitor is selected, Stereo Mix is enabled but not
    routed). The microphone wording is unchanged, down to the character — it is
    the sentence the rest of the app documents.

    Takes the verdict of :func:`clip_stats` rather than the audio, so the
    wording stays a pure function (no numpy) and can be checked headlessly —
    and so it says the same about a signal as the microphone test on the Audio
    settings page does. An unknown verdict falls back to the generic sentence,
    and so does a source this does not know: a diagnosis is the one thing this
    must never invent.
    """
    if verdict not in ("silent", "quiet"):
        return "No speech detected."
    if source == SOURCE_SYSTEM:
        # system_audio_help() is the single source of the "how to get a
        # loopback device" sentence — two drifting copies of an instruction are
        # how a user ends up following the one that no longer matches their
        # system. Imported lazily: this module is deliberately Qt-free and
        # cheap to import, and system_audio only answers about the platform.
        from .system_audio import system_audio_help

        if verdict == "silent":
            return (
                "No sound arrived from the device selected for system audio — check that "
                "something was really playing, and that the device belongs to the output "
                "it was playing on (Settings → Audio). " + system_audio_help()
            )
        return (
            "The system audio was too quiet to recognize anything — raise the playback "
            "volume, or pick the loopback device of the output that is actually playing "
            "(Settings → Audio)."
        )
    if verdict == "silent":
        return (
            "No sound reached the microphone — check the input device under "
            "Settings → Audio and whether the microphone is muted."
        )
    return (
        "The microphone signal was too quiet to recognize anything — move "
        "closer to it or raise its input volume (Settings → Audio)."
    )


class DiagnosticsEngine:
    """Runs the Settings-window diagnostics against a *snapshot* of the UI
    values — a plain dict holding exactly the config keys the transcribers
    read — so tests exercise what is currently entered, saved or not.

    The transcriber built for a snapshot is cached and reused while the
    snapshot stays unchanged, so "Download model" followed by "Test
    transcription" loads the model only once. The Settings window runs at most
    one diagnostic at a time (worker threads are serialized behind a busy
    flag), so there is no internal locking here.
    """

    def __init__(self):
        self._transcriber = None
        self._key: tuple | None = None

    @property
    def runtime(self) -> tuple[str, str] | None:
        """(device, precision) of the model the last diagnostic loaded — what
        the Settings "Running on" line shows after "Download / load model"
        while the app's own transcriber has not loaded anything yet. None
        when no diagnostic has run or its transcriber holds no model."""
        if self._transcriber is None:
            return None
        return getattr(self._transcriber, "runtime", None)

    def unload(self) -> str:
        """Drop the model a diagnostic loaded — "Unload model" frees this copy
        too, it can hold as much memory as the app's own. Same answers as the
        backends' unload(): "unloaded", "not_loaded" or "busy", never waiting.
        The cached transcriber stays; its next diagnostic loads the model again."""
        if self._transcriber is None:
            return "not_loaded"
        return self._transcriber.unload()

    def _transcriber_for(self, snapshot: dict):
        from .transcriber import create_transcriber

        key = tuple(sorted(snapshot.items()))
        if self._transcriber is None or key != self._key:
            # The snapshot dict acts as the transcriber's cfg: both backends
            # only ever read cfg["key"], which a plain dict provides.
            self._transcriber = create_transcriber(dict(snapshot))
            self._key = key
        return self._transcriber

    def prepare_model(self, snapshot: dict, notify=None, progress=None) -> str:
        """Download (first use) and load the model the snapshot describes.
        Returns a short human-readable success message.

        `progress` is passed straight through to the backend (see
        transcriber.Transcriber.ensure_loaded): the same byte counter that
        drives the floating icon during a recording's first download."""
        transcriber = self._transcriber_for(snapshot)
        transcriber.ensure_loaded(notify=notify, progress=progress)
        if transcriber.backend == "parakeet":
            # The Parakeet backend runs its own models — the Whisper preset
            # in the snapshot is not what was just downloaded.
            from .parakeet_models import parakeet_model

            name = parakeet_model(snapshot.get("parakeet_model")).title
        else:
            name = snapshot["model"]
        return f"Model '{name}' is downloaded and ready ({transcriber.backend} backend)."

    def mic_test(self, device, seconds: float = 3.0, on_level=None, is_cancelled=None) -> dict:
        """Record a short clip from ``device`` and return its clip_stats()."""
        audio = record_clip(device, seconds, on_level=on_level, is_cancelled=is_cancelled)
        return clip_stats(audio)

    def transcription_test(
        self,
        snapshot: dict,
        device,
        seconds: float = 5.0,
        on_status=None,
        on_level=None,
        is_cancelled=None,
        progress=None,
    ) -> str:
        """End-to-end check: load the model, record a short clip and
        transcribe it. Returns the recognized text ("" when cancelled or
        nothing was understood). Nothing is inserted or written to history.

        `progress` is the backend's download byte counter (see
        prepare_model) — the test is a first download as often as not."""

        def status(message) -> None:
            if on_status is not None:
                on_status(str(message))

        transcriber = self._transcriber_for(snapshot)
        # The transcribers call notify(message[, force]); route it to status.
        transcriber.ensure_loaded(
            notify=lambda message, force=False: status(message), progress=progress
        )
        if is_cancelled is not None and is_cancelled():
            return ""
        status(f"Recording {seconds:.0f} s — speak now…")
        audio = record_clip(device, seconds, on_level=on_level, is_cancelled=is_cancelled)
        if is_cancelled is not None and is_cancelled():
            return ""
        if len(audio) / SAMPLE_RATE < 0.3:
            raise RuntimeError("the test recording came back empty — microphone problem?")
        status("Transcribing…")
        return transcriber.transcribe(audio, notify=lambda message, force=False: status(message))
