"""TEMPORARY (#534): fetch the models the lanes use before the clock runs."""
import os, sys
from pathlib import Path
os.environ["HF_HOME"] = str(Path("out/hf").resolve())
from faster_whisper import WhisperModel
import time
for name in sys.argv[1:]:
    t = time.time(); WhisperModel(name, device="cpu", compute_type="int8"); print(name, round(time.time() - t, 1), "s")
