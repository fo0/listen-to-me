# Recording system audio (a call, a meeting, a video)

A **second global hotkey** records what the computer _plays_ instead of what
the microphone hears: a call, a meeting, a video, a voice message. The
recording goes through the same local model and the text is inserted at the
cursor just like a dictation — same toggle/hold behaviour, its own device, its
own maximum length (**900 s = 15 minutes** by default, because a recorded
meeting is not a dictation) and its own assistant prompt.

**The transcript can go to the clipboard instead.** A recorded meeting is
transcribed minutes after it began, and by then the cursor is usually in some
other window. Untick **Insert the transcript at the cursor** under Settings →
Audio → **System audio** and every system-audio transcript is copied to the
clipboard instead — a notification says so — for you to paste where it
belongs; the history keeps it either way. The Stop entry in the tray and
floating-icon menus then reads “Stop recording system audio (copy text)”.

It is **off until you set the hotkey**: Settings → Audio → **System audio**.
Without one, the source is still reachable from **Record system audio** in the
tray menu and in the floating icon's right-click menu — enough for a single
recording without giving up a key combination for it. Once a hotkey is set, the
Home page shows a second row of key caps, and every message about a running
take names which of the two sources it is about.

The combination must differ from the dictation hotkey, but it may contain it:
with `Ctrl+Alt+Space` for dictation and `Ctrl+Alt+Shift+Space` for system audio
**the larger combination wins** and only system audio starts. Press the extra
key (here `Shift`) before the last one: a combination that is already complete
has started its own recording by the time another key joins it.

## The recording device — what it takes per platform

The app records from an ordinary **input** device that carries the computer's
output. On the released Windows exe there is one for every output device and
you do not have to do anything; everywhere else it depends on the platform.

| Platform                          | What to do                                                                                                                                                                                                                                                                                                                                                                             |
| --------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Windows** (the downloaded exe)  | Nothing. The exe ships its own PortAudio with WASAPI loopback, so **every** output device also shows up as a recordable “… [Loopback]” input — including a USB headset that has no “Stereo Mix”. **Automatic** picks the one for your current output.                                                                                                                                  |
| **Windows** (running from source) | `pip install -e .` ships no such DLL, so this is the old situation: enable “Stereo Mix” in the Windows sound control panel (Recording tab → right-click → **Show Disabled Devices**), or install a virtual audio cable such as [VB-CABLE](https://vb-audio.com/Cable/) and play through it.                                                                                            |
| **Linux**                         | Usually one step, see [Linux: giving the app a monitor device](#linux-giving-the-app-a-monitor-device). PulseAudio and PipeWire have a “Monitor of …” source for every output, but the app only sees the devices PortAudio lists through ALSA, and a monitor source is normally not among them — the take is then refused and Settings → Audio says that no loopback device was found. |
| **macOS**                         | macOS has no loopback device of its own — install a virtual output device such as [BlackHole](https://existential.audio/blackhole/) and route the playback through it.                                                                                                                                                                                                                 |

### Linux: giving the app a monitor device

On a PulseAudio or PipeWire desktop the app talks to the sound server through
ALSA, and ALSA shows it `pulse` and `default` — not the per-output monitor
sources. Until the app can pick those itself
([#490](https://github.com/fo0/listen-to-me/issues/490)), one ALSA alias makes a
monitor source visible under a name the app recognises:

1. Find the monitor source of the output you listen to:
   `pactl list short sources` — it ends in `.monitor`, for example
   `alsa_output.pci-0000_00_1f.3.analog-stereo.monitor`.
2. Add this to `~/.asoundrc` (create the file if it does not exist), with that
   name as `device`:

   ```
   pcm.loopback_speakers {
       type pulse
       device "alsa_output.pci-0000_00_1f.3.analog-stereo.monitor"
       hint { show on  description "Loopback of my speakers" }
   }
   ```

3. Press **Refresh** under Settings → Audio → **System audio**. **Device** now
   lists `loopback_speakers` under _Loopback devices_, and **Automatic** picks
   it.

Give the alias a name that carries `loopback`: that is what **Automatic** goes
by. It never picks a device it does not recognise as a loopback device — that
could be a microphone — so one named otherwise has to be selected under _Other
input devices_ by hand.

**If an update ever breaks audio, `system_audio.bundled_portaudio` is the way
back.** The bundled binary answers for **all** audio in the exe, not just
loopback. So if audio stops working entirely after an update, or recording
fails in a way it did not before, set `system_audio.bundled_portaudio` to
`false` in `config.json` and restart the app: it then loads the PortAudio
inside the `sounddevice` wheel again, the one every earlier build used. That
costs recording what the computer plays on Windows — the wheel's binary
enumerates no loopback device — and nothing else. There is deliberately no
setting for it in the settings window: it is a lever for getting a broken
build working again, not a feature switch.

The **Device** dropdown is grouped, because “System audio” is not a list of
microphones: **Automatic — the best loopback device, or nothing** sits at the
top, then _Loopback devices — these record what the computer plays_, then
_Other input devices — microphones, not what the computer plays_ (in case yours
is named in a way the app does not recognise). A device you pick by hand is used
whatever it is called: the app stores its name along with its index, finds it
again when the index shifts or the device comes back, and does not record from
another device that ended up in its place. One case needs you: a device without a
loopback name that was selected by an older version, or that had a twin of the
same name which went away while the app was running, may be a microphone in the
room. It is listed under _Selected earlier — not used until you pick it again
above_, and takes do without it until you do. What is unplugged while the app is
closed it cannot notice: if one of two devices with the same name is gone at the
next start, the one that is left counts as your pick. A loopback row is labelled with
the **output it records** — “Speakers (Realtek) [Loopback]” shows up as
`12: Speakers (Realtek) — records this output, matched “[loopback]”` — so you pick
the output you are listening to rather than decoding device names. If the first
group is empty it stays visible with a **None found — nothing here can record
the computer's output** row under it, and the hint below the card then says
that a recording would be refused, names your outputs and gives you the fix —
the first part as a warning once the hotkey is set. **Refresh** re-scans and tells you what it found — use
it right after enabling Stereo Mix or installing a cable, no restart needed. It
has to wait while the app records or plays something: the button then says
**Audio in use** and the list stays as it was.

With several outputs, **Automatic** goes by the one that is the Windows default
when a recording starts: switch the output in the taskbar's volume flyout and the
next recording follows, without a restart or a **Refresh**. An output that an app
was given in the Windows volume mixer is not the default one — pick it under
**Device** to record it. Windows hands the app only the first 31 characters of
the default output's name, so two outputs that start with the same 31 cannot be
told apart under **Automatic**: pick the device then. On Linux and macOS
**Automatic** goes by the device names alone.

The same hint also names individual outputs that no loopback device covers when
_some_ were found: on a machine with a working monitor source for the speakers
but nothing for the HDMI output, it says so instead of letting you record the
wrong thing. When every output has its loopback device, there is no hint.

> **When there is no loopback device — and you picked no other one by hand —
> the take is refused**, with a notification naming the fix for your platform,
> exactly as in the table above.
> It deliberately does _not_ fall back to the default input device: that is a
> microphone, so the app would record the room while you asked it for the
> computer's output, and nothing about the resulting text would give that away.
> The Audio page shows the same hint before you ever try. Why the app needs a
> device at all instead of asking Windows for a loopback stream:
> [ADR-0009](../adr/0009-system-audio-is-captured-through-a-loopback-input-device.md);
> why the Windows exe now brings its own PortAudio so that such a device always
> exists:
> [ADR-0010](../adr/0010-the-windows-release-ships-its-own-portaudio.md).

Three more things worth knowing:

- **Where the text ends up.** A system-audio transcript is stored in the local
  history like any other, and with the **System audio** assistant profile
  enabled it is sent to the endpoint configured under Settings → Assistant →
  **Connection** — the same endpoint the dictation profile uses. That profile
  is off by default. A recording of a call or a meeting is a recording of other
  people, so check where that connection points before enabling it for one.
- **Only one recording at a time.** Starting the other source while a take runs
  is refused with a notification naming the one that is running — a system-audio
  recording is not something you want silently replaced by a dictation.
- **Such a device is usually 48 kHz stereo**, and it is recorded in its own
  format and converted to the 16 kHz mono the model wants while it records. You
  do not have to configure anything for that.
