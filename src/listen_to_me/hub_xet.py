"""Which way the model files of Hugging Face travel while "Ignore SSL
certificate errors" is on.

Most repos keep their files on Xet storage, and huggingface_hub hands those to
hf-xet: a download client of its own, written in Rust. It checks certificates
against the system's list and has no switch for that, so `netutil`'s HTTP client
without verification never reached it, and behind an intercepting proxy the
download failed although the option was on (#331). Measured with hub 2.9.0 and
hf-xet 1.8.2: with an issuer hf-xet does not know, the download breaks off at its
storage server; the same file through the hub's own client, still HTTPS, arrives.
"""

from __future__ import annotations

import logging

log = logging.getLogger(__name__)

# What the hub had before the option was switched on: the user's own
# HF_HUB_DISABLE_XET, which stays in force afterwards. None = nothing to restore.
_before: bool | None = None


def follow_insecure_ssl(insecure: bool) -> None:
    """Have the hub download with its own HTTPS client while `insecure`, and the
    way it did before otherwise. The hub asks its constant before every file, so this
    counts from the next one on. Never raises for a hub without hf-xet support
    (< 0.30): that one uses its own client anyway."""
    global _before
    try:
        from huggingface_hub import constants
    except ImportError:
        return
    current = getattr(constants, "HF_HUB_DISABLE_XET", None)
    if current is None:
        return
    if insecure:
        if _before is None:
            _before = current
        constants.HF_HUB_DISABLE_XET = True
        log.debug("model downloads pass over hf-xet, which always verifies certificates")
    elif _before is not None:
        constants.HF_HUB_DISABLE_XET = _before
        _before = None
