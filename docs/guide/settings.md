# Settings

On the very first launch a short **setup wizard** collects the essentials, one
page each:

1. **Recording hotkey.**
2. **Spoken language.**
3. **Transcription engine** — **Recommended for this PC** is preselected: the
   wizard checks the hardware in the background while you are on the first two
   pages and shows the setup it picks for this computer and the language you
   chose, with the reason and the approximate first-use download (the same
   recommendation as [Auto-configure](#auto-configure-for-this-pc) with
   _Optimize for: Auto_). **Choose
   manually** reveals backend, device, Intel device, Whisper model and — for
   Parakeet — the Parakeet model, prefilled with the recommendation. If the
   check fails, or is still running when you press Next, the page switches to
   the manual fields and says so; nothing ever waits on it.
4. **Microphone** — the input device, with the same **Test microphone (3 s)**
   level check as Settings → Audio.
5. **Startup behaviour** — and what comes next: the hotkey to press, and that the
   app waits in the tray.

Only **Finish** saves these choices. Once you have moved past the first page
or changed the hotkey on it, **Cancel**, `Esc` or the close button ask first
(**Keep setting up** is the default). **Quit** in the tray menu ends the app
without that question, and saves none of them either. While the wizard is open,
starting the app again or choosing Settings, Help or History brings the wizard
to the front.

Everything it sets (and much more) can be changed later here:

Click the tray icon, or right-click it → **Settings…**

The window footer shows the installed version (selectable, so it can be copied
into a bug report) next to a **GitHub** and a
**Releases** link — the latter goes straight to the download page, which is
what you need when a build can't update itself. **Apply** saves and applies
every change and keeps the window open — `Ctrl+S` does the same from any field
on any page — while **Save** also closes it. `Ctrl+Tab` / `Ctrl+Shift+Tab`
(or `Ctrl+PgDown` / `Ctrl+PgUp`) step through the pages from any field.

Don't know which page holds an option? Type part of its name into **Find a
setting…** above the sidebar and pick a match ("Beep on start/stop of a
recording — General"), or press Enter for the first: its page opens with the
option scrolled into view and focused, and a folded section around it opens.
Options that do not apply right now are not listed. `Ctrl+F` puts the caret in
that field from any page — except History and Help, where it searches that page.

| Tab              | Options                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Home**         | The entry hub: live recording state (counting the running take up, "Recording 1:12 — speak now") with **Start recording / Stop & transcribe** (and **Cancel**) buttons, the hotkey rendered as key caps, **at-a-glance cards** (engine & model, language, microphone — click one to open its option), **quick actions** (hotkey, engine, microphone test, updates, help) and the **five most recent transcripts** with a Copy button each (hover one that is cut off to read the rest)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                     |
| **General**      | Hotkey (type it like `Ctrl + Alt + Space` or use the **“Change…” key picker**), **Test hotkey** (confirms the combination actually arrives — recording stays paused), hotkey mode (**toggle** or **hold/push-to-talk**), **cancel hotkey** (empty = off — the key that discards a running dictation from any app; not a system-audio recording), **re-insert hotkey** (empty = off — inserts the last transcript at the cursor once more) — with a pointer to the second recording hotkey, which lives on the Audio page next to the device and the length cap it belongs to — insert mode (paste/type), **live typing** (experimental — type stable parts of the transcript while you speak; append-only, plain text only, pauses while a modifier key is held; skips the assistant; faster-whisper backend only, and with a hold hotkey it needs a modifier-free key such as F9 — a hint under the option says so, and Save refuses a combination that would leave it off), **copy the transcript to the clipboard** (only when inserting fails / always / never), clipboard restore, notifications, beep — on start and stop, plus a low double tone when a take put nothing at the cursor — with its **sound** (soft marimba, glow chord or the classic beep), a **Play** preview and a **volume** slider (Windows only — greyed out elsewhere; the classic beep has a fixed volume), **when the stop sound plays** (when the recording stops or when the text is ready; a system-audio take plays only the stop sound, since the loopback device would record the start sound into the take), **autostart** (with a status line showing what the system actually has registered), **start minimized to tray** (off by default — normally the settings window opens on launch), **ignore SSL certificate errors** (off by default, with a warning under it while ticked — only for corporate proxies with self-signed certificates, see Troubleshooting), **Reset to factory settings** (asks first, then puts every setting back to the value it shipped with and reopens the first-run setup wizard — the newest 200 transcripts and the downloaded models are kept)                                                                                                                                                                                                                                                                                                                                                                                                                 |
| **Engine**       | **Backend** (faster-whisper = NVIDIA CUDA / CPU, OpenVINO = Intel GPU / NPU / CPU, **Parakeet** = fastest engine, NVIDIA CUDA / CPU; or a hosted one: OpenAI, Google Gemini, LiteLLM, see [Cloud engines](#cloud-engines)), **model** (each preset annotated with its advantage; “Custom model id…” takes any CTranslate2 model from Hugging Face) and **spoken language**, **Parakeet model** (instead of the Whisper model with that backend: NVIDIA's multilingual original, primeline's German fine-tune or FluidVoice's more accurate, slower Fluid Speech Pro); folded under **Advanced**, with the current values beside the title: device (auto/CPU/CUDA resp. auto/CPU/GPU/NPU), **precision** (per backend: the CTranslate2 compute type, the OpenVINO model precision or the Parakeet ONNX variant), **beam size** (faster-whisper: 5 = best accuracy, 1 = greedy ≈ 1.5–2× faster), **CPU threads** (faster-whisper on the CPU: 0 = automatic, the performance cores), VAD silence filter (faster-whisper only). **Detected hardware** card (NVIDIA GPU/CUDA found? OpenVINO installed and which Intel devices? Something missing is shown as an error only when the selected backend or device needs it; **Refresh status**, **Focus** (Quality / Balanced / Speed), **Optimize for** (Auto / CPU / GPU / NPU) and **Auto-configure for this PC**, see [below](#auto-configure-for-this-pc)), **Model status and test** card: is the **selected model** already downloaded, **Running on** (the device and precision the loaded model actually uses, i.e. what `auto` resolved to), **model folder** (view, change, open — defaults to the Hugging Face cache), **Download / load model** (fetch the selected model now instead of on the first recording — with a byte-accurate progress bar, mirrored onto the floating icon and the tray) and **Test transcription** (record 5 s and transcribe them with the current values — result shown inline, nothing inserted), both cancellable with a **Cancel** button while they run. **Fallback engine** (see [below](#the-fallback-engine)), **text replacements** (`heard => written` rules applied to every finished transcript, so a word this speaker always gets wrong is corrected before it reaches the cursor), initial prompt (domain vocabulary hint) and **Silent takes (invented phrases)** — the on/off switch and, folded under **Phrases**, the editable list of phrases Whisper invents for a recording with no speech, saying how many are active and which lines were thrown away, plus _Reset to defaults…_ |
| **Audio**        | **Microphone:** device selection (**Refresh** finds one plugged in while the app runs; the selected one stays selected while it is unplugged), **Test microphone** (3-second check; a **Cancel** button and a live level bar appear beside it while it runs, then a clear verdict — works / too quiet / no signal), maximum recording length (type `10 min`, `90 s`, `1:30` or `1 h`; the arrows step by 10 s, from 2 min on by whole minutes), **stop after silence** (toggle mode only, off by default — ends a dictation by itself once the microphone has been quiet for that many seconds after you spoke; greyed out under a hold hotkey). **System audio:** the hotkey for recording what the computer plays (**empty = this source is off**), its hotkey mode, the **device** list, its own maximum recording length and whether its transcript is **inserted at the cursor** or copied to the clipboard. The list opens with **“Automatic — the best loopback device, or nothing”** and is then split into two labelled groups: _“Loopback devices — these record what the computer plays”_ (each row named after the **output** it records, plus the name fragment that identified it) and _“Other input devices — microphones, not what the computer plays”_; when the first group is empty it keeps its heading and shows a _“None found — nothing here can record the computer's output”_ row. **Refresh** re-scans and reports what it found (“3 loopback ✓” / “None found”), so a device you just enabled shows up without a restart. A hint under the card appears only when something is missing: it **names the outputs that no loopback device covers** (up to three, then “and N more”) with the fix for your platform. With no loopback device at all it says that a take would be refused — as a warning once the hotkey is set — or, when you picked another input device by hand, that this one is recorded                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| **Overlay**      | Floating icon on/off, **keep it above all other windows** (on by default — Windows strips that state behind the app's back, which makes the icon look like it vanished when it is only buried), **fade the icon while idle** (see-through until you record, transcribe or point at it), **icon shape** (Round, or [One line and Two lines with the text in the icon](features.md#the-floating-icon-styles-and-shapes)), **icon text** (whether a wide icon shows the transcript itself, and how fast it runs through), **icon style** (Standard, Classic, Modern or Fancy — each tile shows the running icon in that shape, and how it looks during a recording once you point at it), **icon size** (small, normal or large — it grows or shrinks around the spot you parked it), **Reset position** (moves the icon back to the bottom right at once, without a Save — also in the icon's own right-click menu — for when it ended up half off the screen or on a monitor you have since rearranged). **Transcript bubble:** the transcribed text after each recording and its **display time**, experimental **live transcript preview while recording**, **where the transcript appears** (at the floating icon: inside a wide one that shows it, else beside it; or at the mouse pointer, which the bubble then follows while you speak — that one also works with the icon switched off)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| **Integrations** | **Mute other apps while recording** (Discord, …): master switch (off by default) plus a list with one line per app: a check box with its name, its keybind and mode (or what is missing), **Edit** and **Remove…**. **Edit** opens the name, the **mute keybind** (typed or picked like the hotkey) and the **mode** (_push-to-mute_ / _toggle mute_) in place. Add or remove apps freely — **Remove…** asks first once an entry carries a name or a keybind, so a mis-click doesn't cost a combination you had to look up in the other app's settings.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| **Assistant**    | **Connection** (shared by both profiles): API base URL, model, API key (**Show** reveals it to check what was pasted, masked again when you leave the page), temperature and **request timeout** (how long a dictation is held back waiting for the answer) under **Advanced**, **Test connection** (sends one sample sentence through the profile picked in the dropdown beside it and shows the reply — verifies the endpoint, that profile's model override and its prompt before a recording depends on them, with a **Cancel** button while it runs, so a wrong URL or a stopped endpoint doesn't hold the page for the whole request timeout). Then one card per recording source — **Microphone dictation** and **System audio** — each with its own on/off switch and its own **system prompt** under **Instructions** (editable, with _Reset to default…_ — it asks first once you have edited the prompt, since nothing else keeps a copy of what you wrote); the system-audio card also takes an optional **model override** (empty = the model from Connection)                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                |
| **History**      | Recent **transcribed text** kept locally, each with a **Copy** button so a lost transcript can be recovered and a **Delete** button that removes just that one entry; the **audio of each take** is kept for the days set under **Keep recordings for** (1–7, default 1, only while the history is on): a transcript whose recording is still kept gets **Play** (toggles to **Stop**; one recording at a time, on the default output device) and **Transcribe again** (the new transcript replaces it, at its original time), and its **Delete…** removes the recording too; a recording without a transcript is a row of its own that says why — _Transcription failed_ with the error, _No speech recognized_, _No text left_ (your replacement rules deleted all of it), _Transcribing…_ for the take being transcribed right now, or _Recording — its transcript is not in the history_ — with **Play**, **Retry** (or **Transcribe again**) and **Delete…**; **Retry a failed transcription once automatically** (on by default) tries a failed transcription a second time before reporting it; a **search field** (`Ctrl+F`; `Esc` clears it) narrows the list to the transcripts containing your words (any order, case-insensitive) and shows how many of them matched — a term made only of digits, `-` and `:` (e.g. `2026-09-05`, `14:`) also matches the date and time of each row, `today` and `yesterday` match the rows that say so, `"quoted words"` match as one phrase and a leading `-` excludes a word or phrase (`-meeting`); **Export…** writes the listed transcripts (the search filter applies) to a text file and **Copy all** puts the same set on the clipboard as one block; **Refresh** (`F5`) reloads the list with what you dictated while the window was open; **Transcribe a file…** transcribes an audio or video file of up to an hour into this list (only while the history is on); toggle history on/off, how many entries to keep and **delete transcripts after** a number of days (default _Never_) under **History settings**, a line at the top of the page that says what applies and opens on a click, and **Clear history** (the kept recordings included)                                                                                                                                                                                                                                                                                                                                                                                |
| **Updates**      | Installed version, **check on startup** toggle, include pre-releases, **Check now**, a **release history** of the recent releases with their changelogs — the newer ones first, then the one you are running (marked _(installed)_ and preselected when you are up to date) and older ones, ten at a time with **Show more** while there are more — and, once a newer release is known, **Download & install** (frozen Windows build; newer releases only, no downgrades) with progress — **download size** next to each newer release and in the confirmation, and "42.0 MB of 198.0 MB" while it runs — and a **Cancel download** button. The new build is written over the running executable — same folder, same file name — so shortcuts, pinned taskbar entries and the autostart entry keep working; the dated `ListenToMe-…-win64.exe` name is only how the download is published                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| **Help**         | Built-in **troubleshooting** page (GPU/CUDA errors, Intel GPU/NPU setup, picking the engine with Auto-configure, hotkey, text insertion, model storage, assistant setup) with clickable links — also on the tray menu. **Find in help** (`Ctrl+F`) searches the whole page, so an error message you can read on screen is enough to reach the right topic; `F3` / `Shift+F3` step to the next and previous match from anywhere on the page, including while you are reading the text itself; the search wraps around at the end, a count beside the field says which match is selected ("Match 2 of 5"), and `Esc` clears the term                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |

**Install updates automatically** on the Updates page is on by default: the
Windows `.exe` build then installs a new stable release by itself once the app
is idle and comes back in the tray — details in
[Automatic updates](features.md#automatic-updates). While it is on, **Check for
updates on startup** is implied and shows ticked.

### Cloud engines

Under **Cloud (Beta)** the **Backend** list has three hosted engines. Selecting
one replaces the model, device and folder rows with what a provider needs:

- **API key** — a key from [platform.openai.com](https://platform.openai.com/api-keys)
  or [aistudio.google.com](https://aistudio.google.com/apikey), or the master or
  a virtual key of the LiteLLM proxy (empty if it runs without one). A ChatGPT or
  Gemini subscription is not an API key. **Show** reveals it until you leave the
  page. It is stored in `config.json` in plain text.
- **Server** (LiteLLM only) — the address of the proxy, with or without `/v1`.
  Any other server with OpenAI's `/v1/audio/transcriptions` works as well.
- **Test connection** — asks the provider for its models. It sends no recording
  and costs nothing.
- **Model** — the list shows only what can transcribe a recording (**Compatible
  only**), best rated first. With LiteLLM the app reads what each model does from
  the proxy, and what is behind an alias, so `dictation` can still be recognised
  as `gpt-transcribe`. **Stars** are the word error rate in the
  [Artificial Analysis](https://artificialanalysis.ai/speech-to-text) benchmark,
  which is mostly English: three below 2.5 %, two below 4 %, one above that or
  for a model that is shut down soon. **`$` signs** are the price per hour of
  speech: one up to $0.30, two up to $0.60, three above that. A model without an
  entry there is _not rated_.
- **Live text while you speak** — off by default, see
  [below](#live-text-while-you-speak).
- **Send the whole recording again at the end** — only with live text on and a model
  without a full stream; off by default, since it doubles the cost. Prices and the
  recommendation in the model list follow it.

**What is sent:** the recording, the spoken language and your initial prompt, to
the server named under the model. Google is told not to store it, except on its
[live connection](#live-text-while-you-speak), which has no such setting; what
Google may do with it depends on your key, see below. Nothing is sent while you
are still speaking, unless you switch live text on. Live typing at the cursor stays
off. Every take is billed to your key by the provider; recordings of more than about
five minutes are sent in parts.

**Google and your data**
([terms](https://aistudio.google.com/docs/terms), read on 2026-12-29): with a key
of a project without active billing, Google may use what is sent and the text to
improve its products, and human reviewers may read both. With active billing it does
not, but logs both for a limited time against abuse. In the European Economic Area,
Switzerland and the United Kingdom the rules for paid keys also hold for unpaid ones.

**How it travels:** encrypted, except to a LiteLLM address that starts with
`http://` on another computer; the line under the model then says that the
recordings and the key are not. If the system or an environment variable names a
proxy, the connection goes through it, as in a browser, but never to a server on
this PC.

#### Live text while you speak

Shows the words of a cloud engine in the transcript bubble or in a wide icon
while you are still speaking. It is the same switch as the live transcript
preview on the **Overlay** page, where you also choose whether the bubble sits
at the icon or at the mouse pointer. The model decides how it works:

- **Full stream** — the audio is sent while you speak and the words appear as you
  say them. That transcript is the final text, so the recording is paid for once.
  Selecting such a model for the main engine ticks the switch, and selecting
  another one before you save takes that back. With the switch off it still works,
  but the audio is sent only after the recording.
- **Partial stream** — every other model. A phrase at a time is sent and appears: at
  least about five seconds of speech, up to a clear pause. The phrases joined are the
  final text, so live text costs the same as without. Each phrase counts towards the
  provider's request limit, which is low on a free plan.

The model hears each phrase on its own, so a word or a comma where two of them meet
can come out worse than in one piece. **Send the whole recording again at the end**
avoids that and doubles the cost; a model with a full stream has no such seams.

| Model                      | Provider | Word error rate | Live text      | Per hour, live text on or off | Per hour, recording sent again |
| -------------------------- | -------- | --------------- | -------------- | ----------------------------- | ------------------------------ |
| `gemini-transcribe-1`      | Google   | 2.1 % (★★★)     | Partial stream | $0.19 (`$`)                   | about $0.38 (`$$`)             |
| `gemini-transcribe-live-1` | Google   | 2.4 % (★★★)     | Full stream    | about $0.38 (`$$`)            | –                              |
| `gpt-transcribe`           | OpenAI   | 3.2 % (★★)      | Partial stream | $0.27 (`$`)                   | about $0.54 (`$$`)             |
| `gpt-live-transcribe`      | OpenAI   | 3.8 % (★★)      | Full stream    | $1.02 (`$$$`)                 | –                              |

Read on 2026-12-29; the word error rates are from Artificial Analysis, for the two
full-stream models from its streaming benchmark. `gpt-live-transcribe` also works
through a LiteLLM proxy that offers it under that very name.

**Recommendation:** for dictation `gemini-transcribe-1` or `gpt-transcribe`. For a
full stream take Google's; OpenAI's costs almost four times as much as
`gpt-transcribe` for no better text and only makes sense if it has to be OpenAI.

**Privacy:** with the switch on, audio leaves the PC while the recording still
runs, so a recording you cancel has already been sent in part. Google's live
connection has no setting against storing; the app never switches on the session
resumption that would keep the audio for up to 24 hours. OpenAI keeps logs of the
endpoint `gpt-live-transcribe` uses for up to 30 days to detect abuse, and none of
the one its other models use.

**If the connection breaks,** the whole recording is sent again over a new one;
after that the automatic second attempt and the fallback engine take over as
usual. If a phrase of a partial stream fails, only the preview of that recording
ends.

The live connections have not been tested with a real API key yet.

### The fallback engine

**Fallback engine** on the Engine page is off by default. What makes the app
switch to it depends on the main engine.

**A cloud engine** is left when the provider does not answer within **No answer
within** (default 10 s, more for a long recording), is at its limit or refuses
the key. The recording that ran into it is transcribed with the fallback engine
right away, so nothing has to be said twice. **Try again every** (default 60 s)
is how often the app then asks whether the provider answers again; the wait
doubles, up to half an hour, while recordings keep failing. **Try now** asks at
once. A single recording the provider refuses, for its length for example, goes
to the fallback engine without a switch. The provider of the main engine is not
offered as the fallback, since an outage would take both.

**An engine on this PC** is left while the graphics memory is full. The app reads
the VRAM usage of the first NVIDIA
graphics card every **Check every** seconds (default 5) and, at or above
**Graphics memory at** (default 70 %, the whole card counted, this app's own model
included), transcribes with the fallback engine set on the card — typically
the Intel NPU through OpenVINO, or the CPU — and unloads the main model, and
the copy a test on this page loaded, so their memory goes to the program that
filled the card. It switches back once the
usage, with the main model counted back in, has stayed 5 points below the
threshold for three readings in a row. A switch waits until no take is being
recorded or transcribed, and each one is announced in a notification.
While the fallback engine is active, Home and the **Running on** line name it
instead of the main engine.
A cloud engine can be the fallback here, too, but only if you select it: the app
never suggests one. If its provider does not answer, the main engine does the
take.
**Recommend a fallback for this PC** fills in the NPU when OpenVINO lists one,
else the CPU (for a cloud main engine the best engine of this PC, its graphics
card included), for the spoken language and _Focus_ selected above. The card
edits the fallback backend, model and device; its precision keys change only
through the recommendation or `config.json`. Language, prompt, beam size,
model folder and CPU threads are shared with the main engine. When the usage
cannot be read (no NVIDIA driver or card), the main engine stays active, a
notification says so once and the status line under the card names the reason.
When the **Fallback device** does not work (no NPU in the PC, or no driver for
it), the fallback engine runs on the CPU for the rest of the session: dictation
keeps working and the graphics memory stays free. A notification and the status
line under the card say so. When its model cannot load at all (OpenVINO not
installed), the app goes back to the main engine after that take, says so once
and leaves the fallback engine off until it is changed on the card.

Every option has a hover tooltip explaining what it does. The sidebar groups
the pages into **Home**, **Settings** and **More** (History/Updates/Help).
**Save**
applies everything immediately and closes, **Apply** applies without closing,
**Close** leaves the window (the app keeps running in the tray), and closing
with unsaved changes asks whether to save or discard them. While something is
not saved yet, the bottom of the window says **Unsaved changes**. The window can be
minimized and maximized like any main window.

## Push-to-talk (hold) mode notes

In **hold** mode recording runs only while the hotkey is held. A few things
are worth knowing:

- **Pick a modifier chord** (e.g. `Ctrl+Alt+Space`). The key picker enforces at
  least one modifier for printable keys (bare function keys like `F9` are also
  allowed). **AltGr**, the right Alt key, is refused: no hotkey hears it as Alt. It also accepts **modifier-only chords** (e.g. `Ctrl+Alt`) — hold the
  modifiers and click **OK** (or release them and press **Enter**) to confirm,
  since there is no final key to auto-apply them. While the combo is held it is
  _not_ suppressed from the focused application on Linux/macOS, so a plain
  printable key would type into your document — a modifier chord avoids that.
  (Toggle mode only taps the combo, so this doesn't apply there.)
- **A shortcut that shares a modifier-only chord is not a recording.** With
  `Ctrl+Alt` as the hotkey, another key within the first three seconds
  (`Ctrl+Alt+X`) cancels the recording that chord just started. A key pressed
  later does not, so what you dictated so far is safe.
- **If a key release is missed** (some window managers/IMEs grab combos such as
  `Cmd+Space`, or focus changes mid-hold), the recording can't see that you let
  go. It still stops when you click the floating icon or the tray _Stop
  recording_ entry, or automatically at the _maximum recording length_.
- **A new hotkey waits for the take you are holding.** Saved while the old
  combination is down, it takes over once you let go and the recording is
  finished.
- **Before the maximum recording length ends a take**, a notification says how
  many seconds are left, so a long dictation can be wrapped up instead of being
  cut off mid-sentence. (Only when the configured cap is comfortably longer
  than that warning — a deliberately short cap is not a surprise.) **Click that
  notification to keep recording**: the take runs on without a gap for as long
  again as its cap (another 5 minutes for a dictation at the default
  `max_seconds`, another 15 for system audio), up to one hour in total, and
  the new end gets its own warning.
- **A quick tap records nothing.** A take shorter than 0.3 s is dropped, and in
  hold mode the notification says why: "Recording too short — nothing
  inserted. In hold mode, keep “Ctrl+Alt+Space” held down while you speak." —
  pressing and releasing the key the way toggle mode works is the usual cause.

Configuration is a plain JSON file (tray → More → _Open config folder_):
`%APPDATA%\ListenToMe\config.json` on Windows,
`~/.config/listen-to-me/config.json` on Linux,
`~/Library/Application Support/ListenToMe/config.json` on macOS.

That same folder holds everything else the app keeps on disk, so it is the one
place to look when reporting a bug or cleaning up:

| File                              | What it is                                                                                                                                                                                           |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `config.json`                     | Your settings — the only file that may contain a secret (the optional assistant API key). Don't share it unredacted                                                                                  |
| `config.json.bad`                 | Only after a read error: the previous `config.json`, moved aside on the next save so a corrupt or locked file is never overwritten. The app says so on start and runs on the defaults until you save |
| `history.json`                    | The transcript **text** of recent recordings (the audio is kept elsewhere, see below). Switch it off or clear it in Settings → History                                                               |
| `listen-to-me.log` (+ `.1`, `.2`) | Rotating log, 512 KB per file — the first thing to attach to a bug report                                                                                                                            |
| `instance.lock` _(Linux/macOS)_   | The single-instance lock; on Windows a named mutex does the same job without a file                                                                                                                  |
| `auto-update.json`                | Windows `.exe` with **Install updates automatically** only: which update was last tried and how it went, so one that failed is not tried over and over. State, not a setting                         |
| `cache/openvino-cache/`           | OpenVINO on a GPU or NPU only: the compiled model, so a restart on the same model, device and driver skips a recompile of up to minutes. A custom `model_dir` holds it instead. Safe to delete       |

When `config.json` cannot be read at start (locked by a virus scanner at logon,
or damaged), the app runs on the defaults except for those that would delete
something: **Transcripts to keep** is at its maximum with no age limit,
recordings are kept for 7 days, and **Start with the system** follows the entry
that is registered. **Install updates automatically** is off, in case you had
switched it off. Settings shows these values, and saving anything stores them,
so they stay until you change them. New transcripts are stored even if you had
switched the history off — the app cannot know, and one too many can be deleted.

One thing lives elsewhere on purpose: while the history is on, the audio of
every take (`.wav`) and its status and error (`.json`) are kept for the days set
under **Keep recordings for** (1–7, default 1) so it can be played and
transcribed again in Settings → History — at most 500 recordings and 1 GB, the
ones that have a transcript going first — in a `failed-takes` folder that stays
on this computer and out of backups:
`%LOCALAPPDATA%\ListenToMe\failed-takes` on Windows (never the roaming
`%APPDATA%`, which a corporate roaming profile copies to a file server),
`~/.local/state/listen-to-me/failed-takes` on Linux (`$XDG_STATE_HOME` when
set), `~/Library/Caches/ListenToMe/failed-takes` on macOS (skipped by Time
Machine). The row's **Delete…** (a transcript's too) and **Clear history**
delete it; expired recordings are purged at startup and hourly.

Nothing is written anywhere else — downloaded models live in the Hugging Face
cache (see [Choosing a Whisper model](#choosing-a-whisper-model)), not here.

## config.json reference

Every option above is stored under one of these keys. The file is written with
all defaults on first launch, and unknown/missing keys fall back to the default,
so you only need to keep what you changed. Editing it by hand is optional — the
settings window writes the same keys.

A value of the wrong type falls back to the default (with a line in the log).
The numeric keys additionally carry the range the settings window accepts, noted
below: a hand-edited value outside it keeps working, but opening that settings
page and saving snaps it into range.

Fourteen of them are also held to that range when they take effect — the
recording cap, the silence auto-stop, the cue volume, the speed of the text in
the icon, the history trim and expiry, the kept recordings, the assistant
request and the checks of the fallback engine: `max_seconds`,
`system_audio.max_seconds`, `auto_stop_silence`, `beep_volume`,
`overlay.icon_text_speed`, `history_max`, `history_days`,
`recording_retention_days`, `assistant.temperature`, `assistant.timeout`,
`vram_fallback.threshold_percent`, `vram_fallback.interval_seconds`,
`vram_fallback.cloud_timeout_seconds` and `vram_fallback.cloud_retry_seconds`.
For those an out-of-range value works only as the nearest bound, with one line
in the log naming the key. The other three have guards of their own:
`overlay.preview_seconds` is kept between `2` and `600` seconds, `beam_size` at
`1` or more, and `cpu_threads` at no more than the processor count and `64`, a
negative value counting as `0`.

| Key                                             | Default                       | What it does                                                                                                                                                                                                                                                                                                                                                                               |
| ----------------------------------------------- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `hotkey`                                        | `"<ctrl>+<alt>+<space>"`      | Global recording hotkey, pynput syntax                                                                                                                                                                                                                                                                                                                                                     |
| `hotkey_mode`                                   | `"toggle"`                    | `toggle` = press to start/stop (a modifier-only combo such as `Ctrl+Alt` fires on release, and only if no other key went down), `hold` = push-to-talk                                                                                                                                                                                                                                      |
| `cancel_hotkey`                                 | `""`                          | Key that discards the running microphone take (never a system-audio one), e.g. `<esc>`, `<f8>` or `<ctrl>+<alt>+c`; `""` = off. A key that types or edits needs Ctrl, Alt or Win, and the key of a recording hotkey (`<space>` of `<ctrl>+<alt>+<space>`) is taken. `<esc>` keeps its use in the app's own windows. Replaces `esc_cancels`                                                 |
| `insert_last_hotkey`                            | `""`                          | Key that inserts the newest transcript of the history at the cursor once more, e.g. `<f8>` or `<ctrl>+<alt>+i`; `""` = off. Under the same rules as `cancel_hotkey`, except that `<esc>` needs a modifier too and `<ctrl>+v` is taken                                                                                                                                                      |
| `language`                                      | `"auto"`                      | Spoken language code, `auto` = detect                                                                                                                                                                                                                                                                                                                                                      |
| `model`                                         | `"small"`                     | Whisper preset or any CTranslate2 model id                                                                                                                                                                                                                                                                                                                                                 |
| `model_dir`                                     | `null`                        | Model download folder (full path, or `~/…`); `null` = Hugging Face cache                                                                                                                                                                                                                                                                                                                   |
| `backend`                                       | `"faster-whisper"`            | Engine: `faster-whisper`, `openvino`, `parakeet`, or a hosted one: `openai`, `google`, `litellm`                                                                                                                                                                                                                                                                                           |
| `device`                                        | `"auto"`                      | Device for faster-whisper/Parakeet: `auto`/`cpu`/`cuda`                                                                                                                                                                                                                                                                                                                                    |
| `compute_type`                                  | `"auto"`                      | CTranslate2 precision: `auto` (= `int8` on the CPU, `float16` on a GPU) / `int8`/`int8_float16`/`float16`/`float32`; the two `float16` types need a GPU and count as `auto` on the CPU                                                                                                                                                                                                     |
| `openvino_device`                               | `"auto"`                      | Intel device: `auto`/`cpu`/`gpu`/`npu` (`auto` prefers GPU → NPU → CPU)                                                                                                                                                                                                                                                                                                                    |
| `openvino_precision`                            | `"int8"`                      | OpenVINO model precision: `int8`/`fp16`/`int4`                                                                                                                                                                                                                                                                                                                                             |
| `parakeet_quantization`                         | `"int8"`                      | Parakeet ONNX variant: `int8`/`fp32`                                                                                                                                                                                                                                                                                                                                                       |
| `parakeet_model`                                | `"parakeet-tdt-0.6b-v3"`      | Parakeet model: `parakeet-tdt-0.6b-v3` (NVIDIA's multilingual original, 25 languages), `parakeet-primeline-de` (primeline's German fine-tune — more accurate for German, German only) or `fluid-speech-pro` (FluidVoice's fine-tune — more accurate in all 25 languages, about half as fast on a CPU); an unknown value runs the default, with a line in the log                           |
| `autoconfig_target`                             | `"auto"`                      | Device class _Auto-configure for this PC_ optimizes for (_Optimize for_): `auto` (its full recommendation order) / `cpu` / `gpu` / `npu`; only steers the next recommendation, an unknown value counts as `auto`. The setup wizard always uses `auto`                                                                                                                                      |
| `autoconfig_focus`                              | `"balanced"`                  | How _Auto-configure for this PC_ weighs accuracy against speed (_Focus_): `quality` / `balanced` / `speed`; only steers the next recommendation, an unknown value counts as `balanced`. The setup wizard always uses `balanced`                                                                                                                                                            |
| `cloud_model`                                   | `""`                          | Model of a hosted engine; empty = the provider's recommended one (LiteLLM has none and needs a name)                                                                                                                                                                                                                                                                                       |
| `cloud_final_pass`                              | `false`                       | Only with live text and a model without a full stream: send the whole recording again at the end instead of joining the phrases. Better text where two phrases meet, twice the cost                                                                                                                                                                                                        |
| `cloud.openai.api_key` / `cloud.google.api_key` | `""`                          | API key of the provider, shared by the main and the fallback engine. Plain text                                                                                                                                                                                                                                                                                                            |
| `cloud.litellm.base_url` / `api_key`            | `""`                          | Address of the LiteLLM proxy (or another server with `/v1/audio/transcriptions`), with or without `/v1`, and its key                                                                                                                                                                                                                                                                       |
| `vram_fallback.enabled`                         | `false`                       | Use the fallback engine below while the main one cannot be used: a hosted one that does not answer, or a local one while the first NVIDIA card's VRAM is nearly full, which also unloads its model. Off = neither is checked                                                                                                                                                               |
| `vram_fallback.threshold_percent`               | `70`                          | VRAM usage of the whole card in percent, this app's own model included, at which the fallback engine takes over; the app returns once the usage, with the main model counted back in, has stayed 5 points below it for 3 readings. Settings range: `10`–`99`                                                                                                                               |
| `vram_fallback.interval_seconds`                | `5`                           | Seconds between two VRAM readings. Settings range: `1`–`600`                                                                                                                                                                                                                                                                                                                               |
| `vram_fallback.cloud_timeout_seconds`           | `10`                          | Seconds a hosted engine may stay silent before it counts as unreachable; a long recording gets more, and without a fallback engine it is at least `30`. Settings range: `3`–`120`                                                                                                                                                                                                          |
| `vram_fallback.cloud_retry_seconds`             | `60`                          | Seconds between two questions whether an unreachable provider answers again; doubles while takes keep failing. Settings range: `10`–`3600`                                                                                                                                                                                                                                                 |
| `vram_fallback.backend`                         | `"faster-whisper"`            | The fallback engine's backend, same values as `backend`. With model and device, what the Engine page's fallback card edits                                                                                                                                                                                                                                                                 |
| `vram_fallback.model` / `device`                | `"small"` / `"cpu"`           | The fallback engine's model and device (faster-whisper/Parakeet), same values as `model` / `device`                                                                                                                                                                                                                                                                                        |
| `vram_fallback.compute_type`                    | `"auto"`                      | Same as `compute_type`, for the fallback engine; set by _Recommend a fallback for this PC_ or by hand                                                                                                                                                                                                                                                                                      |
| `vram_fallback.openvino_device`                 | `"npu"`                       | Same as `openvino_device`, for the fallback engine; the card's device dropdown while its backend is OpenVINO                                                                                                                                                                                                                                                                               |
| `vram_fallback.openvino_precision`              | `"int8"`                      | Same as `openvino_precision`, for the fallback engine; set by the recommendation or by hand                                                                                                                                                                                                                                                                                                |
| `vram_fallback.parakeet_model`                  | `"parakeet-tdt-0.6b-v3"`      | Same as `parakeet_model`, for the fallback engine; the card's model dropdown while its backend is Parakeet                                                                                                                                                                                                                                                                                 |
| `vram_fallback.parakeet_quantization`           | `"int8"`                      | Same as `parakeet_quantization`, for the fallback engine; set by the recommendation or by hand                                                                                                                                                                                                                                                                                             |
| `vram_fallback.cloud_model`                     | `""`                          | Same as `cloud_model`, for the fallback engine                                                                                                                                                                                                                                                                                                                                             |
| `input_device`                                  | `null`                        | Microphone index; `null` = system default                                                                                                                                                                                                                                                                                                                                                  |
| `input_device_name`                             | `""`                          | Name of the picked microphone, stored next to its index: recordings use the microphone of that name, also under another index, and the system default while none is listed. `""` = only the index is known; the name is filled in as soon as a recording has used it, and a notification says which one. Empty it when you edit the index by hand                                          |
| `max_seconds`                                   | `300`                         | Hard cap for a single recording, in seconds (a notification warns 30 s before it ends the take). Settings range: `10`–`3600`                                                                                                                                                                                                                                                               |
| `auto_stop_silence`                             | `0`                           | Toggle-mode microphone takes only: seconds of quiet after speech that end the take by itself, as if the hotkey were pressed again. `0` = off. Never for hold mode or system audio. Settings range: `0`–`30`                                                                                                                                                                                |
| `system_audio.hotkey`                           | `""`                          | Second global hotkey, for recording what the computer plays; **empty = this source is off** — see [Recording system audio](system-audio.md)                                                                                                                                                                                                                                                |
| `system_audio.hotkey_mode`                      | `"toggle"`                    | `toggle` / `hold` for that second hotkey — independent of `hotkey_mode` above                                                                                                                                                                                                                                                                                                              |
| `system_audio.device`                           | `null`                        | Index of the loopback/monitor **input** device to record from; `null` = auto-pick the best candidate found                                                                                                                                                                                                                                                                                 |
| `system_audio.device_name`                      | `""`                          | Name of the picked device, stored next to its index: the device is recorded from — whatever it is called — as long as one of that name is listed, also under another index. `""` = only a device that looks like a loopback device is accepted at `device`; empty it when you edit that index by hand                                                                                      |
| `system_audio.max_seconds`                      | `900`                         | Hard cap for one system-audio recording, in seconds — higher than `max_seconds` because a recorded meeting is not a dictation. Settings range: `10`–`3600`                                                                                                                                                                                                                                 |
| `system_audio.insert_at_cursor`                 | `true`                        | `false` = a system-audio transcript is copied to the clipboard instead of inserted at the cursor; the history keeps it either way, see [Recording system audio](system-audio.md)                                                                                                                                                                                                           |
| `system_audio.bundled_portaudio`                | `true`                        | Windows exe only: use the PortAudio the exe ships (the one built with WASAPI loopback). `false` falls back to the binary inside the `sounddevice` wheel — the way back if a bundled build turns out worse than that one; it costs system-audio recording on Windows and nothing else. No control for it in the settings window, on purpose — see [Recording system audio](system-audio.md) |
| `injection_mode`                                | `"paste"`                     | Insert via `paste` (clipboard) or `type` (simulated typing)                                                                                                                                                                                                                                                                                                                                |
| `append_space`                                  | `false`                       | Add one space after every inserted transcript (both modes, and at the end of live typing), so the next dictation into the same field does not stick to it. The history and clipboard copies stay without it — except the copy `clipboard_copy = always` keeps in paste mode, which is exactly what was pasted                                                                              |
| `drop_final_period`                             | `false`                       | Insert a transcript without the single period it ends with (both modes, and at the end of live typing) — for chat messages and search boxes. An ellipsis, `?` and `!` stay; the history and clipboard copies keep the period — except the copy `clipboard_copy = always` keeps in paste mode                                                                                               |
| `live_typing`                                   | `false`                       | Experimental live typing while recording (faster-whisper only)                                                                                                                                                                                                                                                                                                                             |
| `clipboard_copy`                                | `"on_failure"`                | Also copy the transcript to the clipboard: `on_failure` (only when inserting at the cursor fails), `always` (every transcript — suppresses `restore_clipboard`) or `off`                                                                                                                                                                                                                   |
| `restore_clipboard`                             | `true`                        | Restore the previous clipboard content after a paste                                                                                                                                                                                                                                                                                                                                       |
| `notifications` / `beep`                        | `true` / `true`               | Desktop notifications and the audible cues: start, stop and a low double tone when a take put nothing at the cursor (the cues are Windows only)                                                                                                                                                                                                                                            |
| `beep_sound`                                    | `"marimba"`                   | Which cue plays: `"marimba"` (soft marimba), `"glow"` (glow chord) or `"classic"` (the old 880/520 Hz beep); an unknown value plays the default                                                                                                                                                                                                                                            |
| `beep_volume`                                   | `50`                          | Cue volume in percent, 0–100; the classic beep ignores it                                                                                                                                                                                                                                                                                                                                  |
| `beep_stop_at`                                  | `"stop"`                      | When the stop sound plays: `"stop"` (when the recording stops) or `"text"` (when its text is ready); an unknown value plays it when the recording stops                                                                                                                                                                                                                                    |
| `autostart`                                     | `false`                       | Start with the OS                                                                                                                                                                                                                                                                                                                                                                          |
| `start_in_tray`                                 | `false`                       | Start silently into the tray instead of opening the window                                                                                                                                                                                                                                                                                                                                 |
| `initial_prompt`                                | `""`                          | Whisper initial prompt (domain vocabulary hint, not an instruction). Whisper reads only its last ~223 tokens (about 560 characters), and only for the first 30 s of a take, so a short list works best, the most important terms last — Settings says when a prompt is longer. Not used by Parakeet                                                                                        |
| `replacements`                                  | `""`                          | Find/replace rules applied to every finished transcript, one `find => replace` per line — see [Text replacements](#text-replacements)                                                                                                                                                                                                                                                      |
| `filler_filter`                                 | `true`                        | Drop a transcript that came out of a **silent or too quiet** recording and is **nothing but** a phrase Whisper invents for a take with no speech. A take that carried real speech is never filtered, however it reads — see [Silent takes and invented phrases](#silent-takes-and-invented-phrases)                                                                                        |
| `filler_phrases`                                | _(18 built-in phrases)_       | The list those transcripts are matched against, one phrase per line (`#` comments allowed); consulted only for a take whose own audio was silent or too quiet; editable in Settings → Engine                                                                                                                                                                                               |
| `vad_filter`                                    | `true`                        | VAD silence filter (faster-whisper only)                                                                                                                                                                                                                                                                                                                                                   |
| `beam_size`                                     | `5`                           | Decoding beam size; `1` = greedy, ≈1.5–2× faster (faster-whisper only). Settings range: `1`–`10`                                                                                                                                                                                                                                                                                           |
| `cpu_threads`                                   | `0`                           | CPU threads faster-whisper transcribes with on the CPU (ignored on CUDA); `0` = automatic: the performance cores, at least `4` (or the physical cores, if fewer) and at most `8`. Held to the processor count and to `64`. Settings range: `0`–`64`                                                                                                                                        |
| `history_enabled` / `history_max`               | `true` / `200`                | Keep a local transcript history, and how many entries: older ones are deleted on add and on save. While this is on, the audio of every take is kept too, for `recording_retention_days`, in the machine-local `failed-takes` folder (see above); never while this is off. Settings range for `history_max`: `10`–`5000`                                                                    |
| `history_days`                                  | `0`                           | Delete transcripts once they are this many days old (`0` = never). Applied on add, on save, at startup and hourly; an entry without a readable time is kept. A failed take retried from History keeps its recording time, so an older one goes with the next clean-up. Range: `0`–`3650`                                                                                                   |
| `recording_retention_days`                      | `1`                           | How many days the audio of a take is kept for **Play** and **Transcribe again** in Settings → History before it is deleted. Purged at startup, hourly and whenever the recordings are listed. Range: `1`–`7`                                                                                                                                                                               |
| `transcription_auto_retry`                      | `true`                        | Try a failed transcription once more by itself (the model is unloaded in between) before reporting it as failed. Not after a CUDA-library error, which the CPU fallback already retried                                                                                                                                                                                                    |
| `update_check_on_start` / `include_prereleases` | `true` / `false`              | Check GitHub Releases on launch, and whether pre-releases count                                                                                                                                                                                                                                                                                                                            |
| `auto_update`                                   | `true`                        | Install a found update without a click: checks on startup and every 4 h, verifies the newest stable release and swaps it in when the app is idle, then restarts quietly in the tray. Windows `.exe` only, never with `insecure_ssl` on; implies the startup check. See [Automatic updates](features.md#automatic-updates)                                                                  |
| `insecure_ssl`                                  | `false`                       | Skip TLS verification for every connection — model downloads, cloud engines, assistant **and updates**; corporate proxies only                                                                                                                                                                                                                                                             |
| `overlay.enabled`                               | `true`                        | The floating always-on-top status icon                                                                                                                                                                                                                                                                                                                                                     |
| `overlay.always_on_top`                         | `true`                        | Keep the icon above all other windows and re-apply that every few seconds (Windows silently strips the always-on-top state). Off = other windows may cover it                                                                                                                                                                                                                              |
| `overlay.size`                                  | `"normal"`                    | How big the floating icon is drawn: `"small"` (48 px), `"normal"` (64 px) or `"large"` (96 px). Any other value degrades to `"normal"`                                                                                                                                                                                                                                                     |
| `overlay.style`                                 | `"standard"`                  | How the floating icon is drawn: `"standard"`, `"classic"`, `"modern"` or `"fancy"`. Any other value degrades to `"standard"`                                                                                                                                                                                                                                                               |
| `overlay.shape`                                 | `"round"`                     | Shape of the floating icon: `"round"`, or three times as wide with the text in it, `"line"` (one line) or `"card"` (two lines). Any other value degrades to `"round"`                                                                                                                                                                                                                      |
| `overlay.icon_transcript`                       | `true`                        | Whether a wide icon shows the live text and the finished one itself. `false` = only its animation; the text appears in the bubble, as with the round icon                                                                                                                                                                                                                                  |
| `overlay.icon_text_speed`                       | `100`                         | How fast text runs through a wide icon, in percent of the usual speed: `50`–`300`                                                                                                                                                                                                                                                                                                          |
| `overlay.fade_when_idle`                        | `false`                       | Paint the floating icon see-through (40 %) while the app is idle; solid while recording, transcribing, downloading, showing a transcript and under the pointer                                                                                                                                                                                                                             |
| `overlay.show_preview`                          | `true`                        | Show the transcript after a recording, in a bubble or in a wide icon that shows it (`overlay.icon_transcript`)                                                                                                                                                                                                                                                                             |
| `overlay.live_preview`                          | `false`                       | Experimental live text while you speak, in the bubble or in a wide icon that shows it (`overlay.icon_transcript`). An engine on this PC spends computing time on it; a cloud engine sends audio while you speak, see [Live text while you speak](#live-text-while-you-speak)                                                                                                               |
| `overlay.live_preview_cloud_told`               | `false`                       | Set by the app: whether you were told, by the one notification at the first such recording, that live text is sent to a cloud engine                                                                                                                                                                                                                                                       |
| `overlay.preview_seconds`                       | `6`                           | How long the finished transcript stays visible; in a wide icon at least until it has run through. Settings range: `2`–`60`                                                                                                                                                                                                                                                                 |
| `overlay.preview_anchor`                        | `"icon"`                      | Where **both** previews above are drawn. `"icon"` = beside the floating icon, wherever you dragged it, or inside a wide one that shows them (`overlay.icon_transcript`); `"cursor"` = below-right of the mouse pointer, on whichever monitor it is on, following it while you speak — and it works with the icon switched off. Any other value degrades to `"icon"`                        |
| `overlay.x` / `overlay.y`                       | `null`                        | Saved icon position as desktop coordinates; `null` = bottom right. In every shape it is the place of the round icon                                                                                                                                                                                                                                                                        |
| `overlay.screen`                                | `null`                        | The monitor the icon was left on (EDID identity, else the device name)                                                                                                                                                                                                                                                                                                                     |
| `overlay.rel_x` / `overlay.rel_y`               | `null`                        | Saved icon position within that monitor — what brings it back to the right screen after a restart                                                                                                                                                                                                                                                                                          |
| `assistant.enabled`                             | `false`                       | Optional LLM post-processing of the transcript                                                                                                                                                                                                                                                                                                                                             |
| `assistant.base_url`                            | `"http://localhost:11434/v1"` | OpenAI-compatible endpoint                                                                                                                                                                                                                                                                                                                                                                 |
| `assistant.api_key`                             | `""`                          | API key — stays in this local file; empty for Ollama                                                                                                                                                                                                                                                                                                                                       |
| `assistant.model`                               | `"llama3.2"`                  | Model name sent to that endpoint                                                                                                                                                                                                                                                                                                                                                           |
| `assistant.system_prompt`                       | _(built-in default)_          | Cleanup prompt, editable in Settings (one click restores it, asking first once you have edited it)                                                                                                                                                                                                                                                                                         |
| `assistant.temperature` / `assistant.timeout`   | `0.2` / `120`                 | Sampling temperature and request timeout in seconds — both editable in Settings → Assistant. Ranges: `0.00`–`2.00` / `5`–`600`                                                                                                                                                                                                                                                             |
| `assistant.system_audio.enabled`                | `false`                       | Post-process **system-audio** transcripts too. Independent of `assistant.enabled`, which is the microphone profile; the connection above is shared by both                                                                                                                                                                                                                                 |
| `assistant.system_audio.model`                  | `""`                          | Model for that profile only; empty = `assistant.model`                                                                                                                                                                                                                                                                                                                                     |
| `assistant.system_audio.system_prompt`          | _(built-in default)_          | Prompt for recorded playback — cleans the transcript up; meant to be replaced with what you want out of a meeting (minutes, a summary, a translation)                                                                                                                                                                                                                                      |
| `integrations.mute_while_recording`             | `false`                       | Master switch for muting other apps while recording                                                                                                                                                                                                                                                                                                                                        |
| `integrations.targets`                          | 5 presets, all disabled       | Per-app entries: `name`, `enabled`, `mode` (`hold`/`toggle`), `hotkey`                                                                                                                                                                                                                                                                                                                     |

## Auto-configure for this PC

**Settings → Engine → Auto-configure for this PC** (in the _Detected
hardware_ card) picks the most accurate engine setup that still runs well on
this computer. It uses what that card detects — an NVIDIA GPU usable
through CUDA, the Intel GPU (Arc or not) and NPU OpenVINO lists, whether the
optional Parakeet engine is installed, the processor's cores and AVX2 support — and the **spoken
language** selected on the page, which it never changes. Quality comes first,
in this order:

1. **An NVIDIA GPU** → faster-whisper on it with `large-v3-turbo`, for German
   its German fine-tune.
2. **Parakeet installed and it understands the language** (or the language is
   auto-detected) → Parakeet on the CPU at int8, for German primeline's German
   model.
3. **OpenVINO installed and an Intel Arc as its default GPU** → OpenVINO
   with `large-v3-turbo` on that GPU at int8.
4. **Otherwise** → faster-whisper on the CPU with `large-v3-turbo` (German: the
   German fine-tune) on a processor worth 8 or more full cores — an efficiency
   core of a hybrid CPU counts half, so a laptop chip with 2 performance and 8
   efficiency cores counts 6 — unless the processor reports no AVX2; else
   `small`.

**Live typing** (Settings → General → _Type while you speak (live)_) only works
with faster-whisper. While it is ticked, rules 2 and 3 are skipped, so the
recommendation never switches it off behind your back; with an explicit GPU or
NPU target it keeps that engine and says that live typing pauses with it.

**Focus** weighs accuracy against speed. **Balanced (recommended)** is the order
above: as accurate as the PC allows while dictation and the live features keep
up. Like _Optimize for_ it only steers the next recommendation and is saved with
**Apply** / **Save** (`autoconfig_focus`).

- **Quality** → on an NVIDIA GPU Whisper's `large-v3` (needs about 4 GB of
  graphics memory) instead of the turbo, on Parakeet **Fluid Speech Pro**
  instead of v3 (about half as fast on the CPU), and on the CPU
  `large-v3-turbo` from 6 full cores. German keeps its fine-tunes — they stay
  the most accurate German setups.
- **Speed** → faster-whisper on the CPU one size down: `small` even on a strong
  processor, `base` below 4 full cores. GPU and Parakeet setups are already the
  fastest of their device and stay as they are.

**Optimize for** beside the button picks the device class instead —
**Auto (recommended)** is the order above, the default. The choice only steers
the next recommendation; it changes no engine field by itself, and is saved
with **Apply** / **Save** like any other field (`autoconfig_target`).

- **CPU** → rules 2 and 4 alone: Parakeet or faster-whisper on the processor,
  with the same language and core rules, even when a graphics card or NPU is
  there.
- **GPU** → an NVIDIA GPU through CUDA as in rule 1, otherwise the Intel GPU
  OpenVINO runs as its default GPU: an Arc with `large-v3-turbo`, any other
  Intel GPU (UHD, Iris Xe) with the conservative `small`, both at int8.
- **NPU** → OpenVINO on the Intel NPU (`openvino_device` = `npu`) at int8 with
  `small`, a conservative starting profile — pick a larger model by hand once
  it runs well.

CPU is always offered. GPU and NPU can only be chosen when an installed backend
reports them; otherwise they are shown greyed out, with the reason in the
tooltip, and a recommendation for them says why it cannot be made instead of
switching to another device. OpenVINO never gets the German fine-tune: it has
no OpenVINO version. If the chosen device fails at runtime, the engine still
falls back to the CPU for the session, and **Running on** shows the device
actually in use.

Before anything changes it shows the recommendation, why it was chosen, the
approximate first-use download and every field it would change, and asks.
**Use these settings** only fills the fields in: nothing is saved until you
press **Apply** or **Save**, and closing the window without saving discards it
like any other edit. When the page already matches, it says so instead.

The first-run setup wizard offers the same recommendation (_Optimize for: Auto_,
_Focus: Balanced_)
as its preselected **Recommended for this PC** engine choice, for the language
picked on the page before it; there, Finish saves it together with the other
choices.

## Choosing a Whisper model

| Model                                            | Size            | Notes                                                                                                    |
| ------------------------------------------------ | --------------- | -------------------------------------------------------------------------------------------------------- |
| `tiny` / `base`                                  | ~75–140 MB      | fastest, okay for short commands                                                                         |
| `small` _(default)_                              | ~490 MB         | good balance for dictation                                                                               |
| `medium`                                         | ~1.5 GB         | noticeably better, slower on CPU                                                                         |
| `large-v3` / `large-v3-turbo`                    | ~3 GB / ~1.6 GB | best quality; turbo is much faster                                                                       |
| `jimmymeister/whisper-large-v3-turbo-german-ct2` | ~1.6 GB         | **German only** — turbo fine-tuned on German speech: noticeably better German accuracy at the same speed |
| `distil-large-v3`                                | ~1.5 GB         | near large quality, faster (English-focused)                                                             |
| `distil-large-v3.5`                              | ~1.5 GB         | English only — newer distil, faster than turbo                                                           |

`.en` variants are English-only and slightly more accurate for English. The
model dropdown itself is read-only; to use any other CTranslate2 model id from
Hugging Face, pick **Custom model id (Hugging Face)…** at the bottom of the
list and enter the id in the dialog.
Setting your **spoken language** explicitly (instead of auto-detect) improves
both accuracy and speed.

Models are downloaded on first use into the **Hugging Face cache**
(`~/.cache/huggingface/hub`, on Windows `C:\Users\<you>\.cache\huggingface\hub`)
— _not_ into the config folder. The settings window (Engine tab) shows the
effective folder and lets you change it or open it in the file manager
(`model_dir` in `config.json`). Enter a full path; a leading `~` stands for your
home folder (`~/models`). A relative path written into `config.json` by hand is
ignored, and the default folder used.

If you already relocate the Hugging Face cache with the standard environment
variables, the app follows them: `HF_HUB_CACHE` (or `HUGGINGFACE_HUB_CACHE`) is
used as-is, otherwise `HF_HOME` plus `/hub`, otherwise the default path above. A
`model_dir` set in `config.json` (or the settings window) overrides all of them.

## Text replacements

Whisper mis-hears the same words the same way every time — a product name, a
colleague's surname, an acronym. The initial prompt above only _biases_
recognition; text replacements are the deterministic second half: what the
recognizer got wrong anyway is corrected before the text reaches the cursor.

Settings → Engine → **Text replacements**, one rule per line:

```text
# what was heard  =>  what should be written
cuber netes => Kubernetes
posgres => PostgreSQL
tee ess => TypeScript
```

- **Case is ignored and whole words are matched**, so one rule catches the word
  at the start of a sentence as well as inside it, and never eats the middle of
  a longer word (`scala => Scala` leaves `scalable` alone).
- **The replacement is inserted exactly as written**, so the spelling you typed
  is the spelling you get.
- A search term may be several words (`cuber netes => Kubernetes`). An **empty
  right-hand side deletes the word** — useful for a filler you never want
  written out. The blank next to it goes too, so no double space is left behind.
  When the rules delete **every word** of a transcript, nothing is inserted (not
  the punctuation left over either), a notification says so, and the recording
  is listed in Settings → History with that reason. Punctuation or an emoji a
  rule writes itself (`smiley => 🙂`) is inserted.
- **`<newline>` in a replacement starts a new line**, so a spoken command can lay
  the text out without the assistant:

  ```text
  new line => <newline>
  new paragraph => <newline><newline>
  next item => <newline>-
  my address => Main Street 1,<newline>12345 Springfield
  ```

  "Milk. New line. Bread." becomes "Milk." and "Bread." on two lines: the
  punctuation Whisper puts behind the command goes with it, the one before it
  stays. With **Simulate typing** the line break becomes a space, since typing
  one would press Enter and could send a message; the line under the field says
  so while both are set. Mind a command line: there a pasted line break can run
  what stands before it. A recording with nothing but the command in it inserts
  nothing.

- Rules are applied **in the order they are written**, after the assistant, so
  your rules are the final word. Lines starting with `#` are comments; a line
  without `=>` is ignored instead of breaking the rest.
- **The line under the field says what actually took effect** — how many rules
  are active, and which lines were thrown away and why (`2 rules active · 1
line ignored: line 4 has no “=>”.`). An arrow typed as `->`, or a rule with
  nothing on its left-hand side, is otherwise indistinguishable from one that
  works until a dictation comes out uncorrected.
- **Try the rules before you rely on them** — type a sentence into the field
  under the rules and the line below it shows what they make of it
  (`Result: we moved the cluster to Kubernetes`), updated as you type in
  either field and before you save. It runs exactly what a finished dictation
  goes through, minus the assistant, so whether a rule also catches the word
  at the start of a sentence, or leaves a longer word alone, is visible
  without dictating.
- **Start a rule from the History page** — select the misheard word in a
  stored transcript, right-click it and pick **Add a text replacement for
  “…”**. From the keyboard: Tab to the transcript, select with Shift and the
  arrow keys, then press the Menu key or Shift+F10. The Engine page opens with
  `word => word` added to the rules and the right-hand side selected, so typing
  the correct spelling is all that is left; the Try field already holds the
  word. The rule is an unsaved change until you save, and as added it changes
  nothing, so saving before you type cannot delete the word. Punctuation
  around the selection is left out; a selection across a line break, or longer
  than 80 characters, is not offered.
- Not applied while `live_typing` is on: that text is already at the cursor and
  append-only typing cannot take it back.

## Silent takes and invented phrases

Press the hotkey, say nothing, press it again — and a sentence you never spoke
lands at the cursor: "Vielen Dank.", "Thank you.", "Untertitelung des ZDF,
2020".

**That phrase does not come from this app.** It comes from the model. Whisper
was trained on subtitled video, and in subtitles a stretch without speech is
usually captioned with the clip's closing line — a thank-you, a credit, a
`[Musik]` annotation. So when a recording contains no speech, the most likely
continuation the model has ever seen for silence is exactly that phrase, and it
writes it down with full confidence. Which is also why the two guards in front
of it don't help: the VAD silence filter keeps a chunk as soon as there is room
noise or a keyboard click, and Whisper's own no-speech threshold only drops a
segment that the decoder itself was unsure about.

Settings → Engine → **Silent takes (invented phrases)** catches it at the last
possible moment, on the finished transcript:

```text
# one phrase per line, "#" starts a comment
Vielen Dank
Thank you
Untertitelung des ZDF, 2020
[Musik]
```

- **The recording decides, not the wording.** A transcript is only dropped
  when the take's own audio was **silent or too quiet** — the same measurement
  that decides whether an empty transcript is reported as a dead microphone or
  as unrecognized speech. A take that carried real speech is never filtered,
  however it reads: say "Vielen Dank." into a working microphone and it lands
  at the cursor like any other dictation. The phrase list alone cannot tell an
  invented "Vielen Dank." from a dictated one — the audio can, so the audio is
  what gets asked.
- **Only a whole transcript is dropped.** "Vielen Dank" is a sentence people
  really dictate, so a phrase that merely _occurs_ in a longer text is never
  touched — "Vielen Dank für die Datei" is inserted exactly as spoken.
- **Case, punctuation and whitespace are ignored** around the phrase, so the
  base form is enough: `Vielen Dank` also matches `vielen dank!` and
  `„Vielen Dank!“`. No need to list both.
- **Brackets count**, and that is deliberate: `[Musik]` catches the annotation
  the model writes for a passage of music, while somebody dictating the word
  `Musik` keeps their word. Each bracketing style therefore needs its own line
  — the defaults ship `[Musik]` and `(Musik)` separately.
- A transcript with **no letter or digit** in it at all (`...`, `♪♪`, a lone
  dash) needs no entry in the list — it counts as one of these phrases by
  itself. There is nothing there to insert either way.
- A dropped take is reported exactly like a recording with no speech: nothing
  is inserted, and nothing goes into the history — an honest report, because
  the audio check established that much before anything was dropped.
- **18 phrases ship by default**, German and English. The list is yours: add
  what your model invents, remove what you actually dictate, and
  _Reset to defaults…_ puts the shipped list back. The **Phrases** section it sits
  in says how many phrases are active and which lines were thrown away.
- Skipped while `live_typing` is on — that text is already at the cursor, and
  append-only typing cannot take it back.
- Switch the whole thing off with `filler_filter` if you would rather see
  whatever the model produced for a silent take.

**Invented text in a take that did carry speech** is a different failure, and
other guards catch it (#293). A hard stretch of audio is re-decoded at ever
higher sampling temperatures, and high up that ladder Whisper writes random
multilingual tokens — `結, 那个, 这 果` at the end of a German dictation. The
app now stops the ladder at 0.4, and while decoding, a segment that is mostly
foreign script for a Latin-script language is dropped, and so is one still
looping after every fallback temperature; a stray foreign run inside a real
sentence is only cut out, and a sentence that was merely hard to hear is never
dropped for its low confidence alone. The OpenVINO backend also trims the
silence around a take, holds its output to what the take's length can carry
(never beyond what the model's own window allows), and gives a take under 3 s
no initial prompt — that is where it read its own prompt back for 1547
characters. Both Whisper backends hand the model only the end of a long
prompt, measured with the model's own tokenizer. Last, a finished transcript
that cannot have come from the audio — the same words over and over, the
initial prompt read back, far more text than a microphone take's length allows
— is **not inserted**: it is kept in Settings → History (when the history is
on, with your text replacements applied) and one notification says why. The
length rule does not apply to system audio, which may be played faster than
anyone speaks, and a take the OpenVINO backend decoded without a prompt is
never refused as an echo of one. That last check is skipped while
`live_typing` is on, for the same reason as the phrase list.
