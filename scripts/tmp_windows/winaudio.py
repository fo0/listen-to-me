"""TEMPORARY (#534): speech, playback, endpoints and plugging for the check."""
import ctypes, subprocess, sys, time, wave
from pathlib import Path


def _ps(code, timeout=90):
    r = subprocess.run(["powershell", "-NoProfile", "-Command", code], capture_output=True, text=True, timeout=timeout)
    return (r.stdout + r.stderr).strip()


def voices():
    return _ps("Add-Type -AssemblyName System.Speech; (New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | % { $_.VoiceInfo.Name + ' ' + $_.VoiceInfo.Culture }")


def say(text, path, rate=0):
    path = Path(path).resolve(); path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        out = _ps(f"Add-Type -AssemblyName System.Speech; $s = New-Object System.Speech.Synthesis.SpeechSynthesizer; $s.Rate = {rate}; "
                  f"$f = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, 'Sixteen', 'Mono'); $s.SetOutputToWaveFile('{path}', $f); $s.Speak('{text}'); $s.Dispose()")
        if out:
            print("say:", out)
    return path


def load(path):
    import numpy as np
    with wave.open(str(path)) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="int16").astype("float32") / 32768
        return x, w.getframerate()


_PLAY = '''
import sys, wave, numpy as np, sounddevice as sd
w = wave.open(sys.argv[1]); x = np.frombuffer(w.readframes(w.getnframes()), dtype="int16").astype("float32") / 32768; r = w.getframerate()
hint = sys.argv[2]
c = [i for i, d in enumerate(sd.query_devices()) if d["max_output_channels"] and hint in d["name"] and ("Hi-Fi" in d["name"]) == ("Hi-Fi" in hint)]
i = c[0]; to = int(sd.query_devices(i)["default_samplerate"])
n = int(len(x) * to / r); y = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype("float32")
sd.play(np.column_stack([y, y]), to, device=i); sd.wait()
'''


def play(path, hint="CABLE Input", wait=True):
    """Play through a process of its own: the device list is always fresh."""
    p = subprocess.Popen([sys.executable, "-c", _PLAY, str(path), hint], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if wait:
        out = p.communicate(timeout=60)[0]
        if p.returncode:
            print("play failed:", out[-600:])
    return p


def _com():
    import comtypes
    try:
        comtypes.CoInitialize()
    except OSError:
        pass


def endpoints():
    _com()
    from pycaw.pycaw import AudioUtilities
    out = []
    for d in AudioUtilities.GetAllDevices():
        out.append({"id": d.id, "name": d.FriendlyName, "state": getattr(d.state, "value", d.state), "flow": "capture" if d.id.startswith("{0.0.1.") else "render"})
    return out


def defaults():
    _com()
    from pycaw.pycaw import AudioUtilities
    names = {e["id"]: e["name"] for e in endpoints()}
    res = {}
    for flow, label in ((0, "render"), (1, "capture")):
        try:
            res[label] = names.get(AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(flow, 1).GetId())
        except Exception as exc:
            res[label] = f"none ({str(exc)[:60]})"
    return res


def set_default(device_id):
    """What the Sound control panel does: the default for every role."""
    _com()
    from pycaw.constants import ERole
    from pycaw.pycaw import AudioUtilities
    try:
        AudioUtilities.SetDefaultDevice(device_id, roles=[ERole.eConsole, ERole.eMultimedia, ERole.eCommunications])
        return "ok"
    except Exception as exc:
        return repr(exc)[:300]


def set_default_by(hint, flow="capture"):
    for e in endpoints():
        if e["flow"] == flow and hint in (e["name"] or "") and ("Hi-Fi" in e["name"]) == ("Hi-Fi" in hint) and e["state"] == 1:
            return e["name"], set_default(e["id"])
    return None, "no such active endpoint"


def pnp(hint):
    return [x.strip() for x in _ps(f"Get-PnpDevice -Class MEDIA | ? FriendlyName -like '*{hint}*' | % InstanceId").splitlines() if x.strip()]


def pnp_set(instance, on):
    r = subprocess.run(["pnputil", "/enable-device" if on else "/disable-device", instance], capture_output=True, text=True)
    return r.returncode, r.stdout.strip().splitlines()[-1:]


ENDPOINT = {}


def show_endpoint(hint, on, flow="capture"):
    """"Disable" / "Enable" of the Sound control panel. Unlike pnputil, which a
    driver may refuse while a stream is open, this ends the stream under it."""
    import comtypes
    from pycaw.api.policyconfig import IPolicyConfig
    from pycaw.constants import CLSID_CPolicyConfigClient
    _com()
    if (hint, flow) not in ENDPOINT:  # a disabled one may have no name any more
        for e in endpoints():
            if e["flow"] == flow and hint in (e["name"] or "") and ("Hi-Fi" in e["name"]) == ("Hi-Fi" in hint) and e["state"] == 1:
                ENDPOINT[hint, flow] = e["id"]
    which = ENDPOINT.get((hint, flow))
    if which is None:
        return "no such endpoint"
    comtypes.CoCreateInstance(CLSID_CPolicyConfigClient, IPolicyConfig, comtypes.CLSCTX_ALL).SetEndpointVisibility(which, int(on)); time.sleep(.3)
    return "state now", [x["state"] for x in endpoints() if x["id"] == which]


def pnp_state(instance):
    return _ps(f"Get-PnpDevice -InstanceId '{instance}' | % {{ $_.Status + ' ' + $_.Problem }}")


def rename(endpoint_id, name):
    """The name of an endpoint, as the Sound settings change it."""
    from comtypes import GUID
    from pycaw.api.mmdeviceapi.depend.structures import PROPERTYKEY, PROPVARIANT
    from pycaw.pycaw import AudioUtilities
    _com(); store = AudioUtilities.GetDeviceEnumerator().GetDevice(endpoint_id).OpenPropertyStore(2)
    key = PROPERTYKEY(); key.fmtid = GUID("{a45c254e-df1c-4efd-8020-67d146a850e0}"); key.pid = 2
    old = store.GetValue(ctypes.byref(key)).GetValue()
    v = PROPVARIANT(); v.vt = 31; v.union.pwszVal = name; store.SetValue(ctypes.byref(key), ctypes.byref(v)); store.Commit(); time.sleep(1); return old
