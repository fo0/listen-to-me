# Features

Everything Listen To Me does, in detail. The short version is in the
[README](../../README.md).

- **Local speech recognition** — [faster-whisper](https://github.com/SYSTRAN/faster-whisper)
  (CTranslate2), no cloud, no account, unless you select a cloud engine
  yourself. Models are downloaded automatically on
  first use. The model is loaded **while you are still speaking**, not after
  you stop, so the first dictation of a session no longer waits for it between
  the last word and the inserted text.
- **Global hotkey** (default `Ctrl+Alt+Space`) — start/stop recording from any
  app, either as **toggle** (press to start, press to stop) or as true
  **push-to-talk** (record while the keys are held). In toggle mode a
  dictation can also **stop by itself after a pause** (Settings → Audio →
  _Stop after silence_, off by default): once you have spoken and the
  microphone stays quiet for that many seconds, the take ends and the text is
  inserted as if you had pressed the hotkey again. And with a **cancel
  hotkey** (Settings → General, empty = off; `Esc`, `F8` or `Ctrl+Alt+C`, say)
  **one key discards a running dictation** from any app, without the way to the
  tray menu. The app in front gets the key too, since a hotkey listener cannot
  hold it back; in hold mode prefer an F-key, as Windows switches windows on
  `Ctrl+Alt+Esc`. It cancels nothing with a further modifier or while the hotkey
  is paused, `Esc` in a window or menu of this app closes that instead, and a
  system-audio recording is never ended by it. So that the key is not forgotten,
  the floating icon's hover text names it while you dictate ("Recording 1:12…
  click again to stop · Esc discards it"), and so do the tooltips of **Cancel
  recording** in both menus and of **Cancel** on the Home page.
- **A second hotkey records what the computer plays** — a call, a meeting, a
  video: the playback is transcribed by the same engine and inserted at
  the cursor just like a dictation — or, with _Insert the transcript at the
  cursor_ unticked, copied to the clipboard instead, since a meeting's text
  arrives when the cursor has long moved on — with its own device, its own
  maximum length (15 minutes by default) and its own assistant prompt. Off until you
  set the hotkey (Settings → Audio → **System audio**), and also reachable
  from the tray menu and the floating icon's menu without one. The released
  Windows **exe records any output device with no setup at all** — it ships
  its own PortAudio with WASAPI loopback
  ([ADR-0010](../adr/0010-the-windows-release-ships-its-own-portaudio.md)),
  so “Stereo Mix” is no longer needed there; Linux usually needs one ALSA alias
  for the output's monitor source, while
  a source install on Windows and any macOS install still need a loopback
  device the system provides — see
  [Recording system audio](system-audio.md).
- **Inserts at the cursor** — via clipboard paste (default) or simulated
  typing; if the clipboard is unavailable, paste mode falls back to typing
  instead of losing the transcript. **Add a space after each transcript**
  (Settings → General) keeps sentence-by-sentence dictation into one field from
  sticking together ("…the report.Next sentence") — the history and any
  clipboard copy stay without the space (one exception: with paste mode and
  _Copy the transcript to the clipboard_ = **always**, the clipboard holds
  exactly what was pasted, space and dropped period included, so pasting it
  again gives the same text), and it is off by default because a
  single-line field such as a search box would keep it. **Leave out the final
  period** (same place) inserts "See you at noon." as "See you at noon" — for
  chat messages and search boxes, where Whisper's closing period is one more
  key to delete. An ellipsis, "?" and "!" stay (an abbreviation at the very
  end, such as "usw.", loses its period too), and again the history and the
  clipboard keep the transcript as it was recognised. With live typing, a
  period that already went out during the recording stays.
- **Insert the last transcript again** — a **re-insert hotkey** (Settings →
  General, empty = off; `F8` or `Ctrl+Alt+I`, say) puts the newest transcript of
  the history at the cursor once more, from any app: after a paste that went to
  the wrong window, or for the same text in a second place. It inserts like a
  fresh dictation, when you let go of the key, but not while you record or while
  the hotkey is paused. It needs the transcript history, which is on by default.
  The app in front gets the key too, so pick one it does not use. The tooltip of
  **Copy last transcript** in both menus names the key.
- **Dictate line breaks** — a text replacement such as
  `new paragraph => <newline><newline>` turns the spoken words into a line
  break, so an e-mail or a list needs neither the keyboard nor the assistant
  ([rules](settings.md#text-replacements)). Needs the paste mode.
- **Clipboard safety net** — when the text cannot be inserted into the focused
  window, it is put on the clipboard so one Ctrl+V recovers it. Optionally
  **always** (every transcript stays on the clipboard) or **never**
  (Settings → General → _Copy the transcript to the clipboard_) — then a text
  that could not be inserted is only in the history, and with the history
  switched off as well it is gone, which the notification says. Whenever a
  transcript is left on the clipboard, a notification says so and shows the
  first few words — so a recording made with no text field focused (the paste
  lands nowhere and the app cannot tell) still ends with a visible
  "Copied to the clipboard: …" instead of silence. The same net catches a
  recording stopped on the Home page: while the app's own window is in front
  and no text field in it has the cursor, nothing is inserted (and live typing
  pauses) — change to the target window before the transcription is done, or
  press Ctrl+V there. The same holds on Windows while the taskbar or the desktop
  has the focus, or while a menu is open in the window in front. A recording
  started or stopped in the tray menu goes to the window you came from: choosing
  an entry that opens no window of its own puts that one back in front.
- **A recording that produced no text says why** — when nothing comes back, the
  app looks at what the microphone actually delivered: no signal at all ("check
  the input device under Settings → Audio and whether the microphone is muted")
  and a signal too quiet to recognize are named as the device problems they are,
  instead of every case reading "No speech detected." and sending you back to
  repeat the dictation into a muted microphone.
- **A dead microphone is reported while you are still speaking** — when a
  dictation has delivered nothing but silence for its first 3 seconds (the
  wrong input device, a mute switch, a revoked permission), a notification says
  so while the recording is still running, instead of after you have dictated
  the whole paragraph into it. Only for microphone takes — a system-audio take
  is silent until something plays — and only for no signal at all: a
  working microphone before you start talking does not trigger it.
- **A notification takes you where it points** — click one that names a place
  ("Settings → Audio", "it is in Settings → History", "see the log file", "tray
  menu → Help") and that page of the settings window, or the log file, opens.
  A notification that names nowhere stays a plain message.
- **A silent take no longer inserts a sentence nobody spoke** — press the
  hotkey, say nothing, press it again, and Whisper answers "Vielen Dank.",
  "Thank you." or a subtitle credit. Those phrases come out of the model, not
  out of this app: it was trained on subtitled video, where a stretch without
  speech is usually subtitled with the clip's closing line. So the recording
  decides, not the wording: a transcript is thrown away only when the take's
  own audio was **silent or too quiet** and the text is nothing but such a
  phrase — it is then reported like a take with no speech, which is what it
  was. A take that carried real speech is never filtered, however it reads, so
  a "Vielen Dank." you really did dictate lands at the cursor. The phrase list
  is yours to edit (Settings → Engine → **Silent takes**), see
  [Silent takes and invented phrases](settings.md#silent-takes-and-invented-phrases).
- **A microphone that disappeared costs the device, not the dictation** — the
  selected microphone is stored by its name, because the numbers audio devices
  have shift whenever a USB headset is unplugged or anything else is plugged
  in. While it is gone, takes are recorded with the **system default** instead
  of failing with an audio error, and a notification says so, so the swap is
  never silent. It stays selected — Settings → Audio shows it as “not available
  right now” — and the first dictation after you plug it in again uses it. Two
  limits: of devices with the same name, the app can tell which one was unplugged
  only while it runs, and a second microphone of the same name plugged in later
  can take over the selection. And a microphone selected in an older version is
  known by its number alone: the first recording stores the name of the device
  that has that number by then, and a notification names it — if it is not
  yours, select yours again.
- **Live typing (experimental)** — start typing while you are still speaking
  (Settings → General → _Type while you speak (live)_): parts of the transcript
  that have become stable are typed at the cursor during the recording, the rest
  follows right after you stop. Strictly append-only (never deletes or corrects)
  and plain text only — no Enter/Tab, and typing pauses while Ctrl/Alt/Shift/Win
  is held so no accidental key combination can ever fire (modifier detection is
  Windows-only; with a hold hotkey the feature requires a modifier-free key such
  as F9 on any platform, and so does the keybind of an app muted by
  **push-to-mute**).
- **Floating status icon** — a small animated always-on-top icon you can drag
  anywhere, in [four styles and three shapes](#the-floating-icon-styles-and-shapes),
  two of them with room for the text in the icon itself, and in three sizes (Settings →
  Overlay → _Icon size_). If you like, it is faded while idle (_Fade the icon
  while idle_ — solid again while recording, transcribing, showing a transcript
  or under the pointer).
  Click it to start/stop, right-click for a menu — whose entries follow the
  state like the tray menu's do, so the first one says whether it starts or
  stops the take and **Cancel recording** only appears while there is one to
  cancel. **Record system audio** is in that menu too,
  so the second source can be used once without giving up a global hotkey for
  it. **Hide floating icon** in that menu says where the icon comes back from
  (Settings → Overlay, or **Show floating icon** in the tray menu), and a click
  on that notification opens the Overlay page. Hovering
  it while you dictate shows **how long the take has been running**
  ("Recording 1:12… click again to stop"), the same clock the tray carries —
  so the maximum recording length is visible on the control that never leaves
  the screen. While the second source is running the label names it
  ("Recording system audio 1:12…"), because an icon that just says
  "Recording…" cannot tell you which of the two takes it is about.
  Optionally shows the transcript in a bubble — after each recording and/or
  as an experimental **live preview while you speak**, with a cloud engine too
  ([kinds, cost and privacy](settings.md#live-text-while-you-speak)) — and you
  choose **where that text appears**: beside the icon, or **at the mouse
  pointer**, which the bubble then follows while you speak. That is the setting for dictating into a
  window on another screen, where the words otherwise show up in the corner the
  icon happens to live in. The pointer variant needs no icon at all — it works
  with the floating icon **switched off entirely**, which is arguably its most
  useful form: no icon anywhere, the text where you are looking. Either way the
  bubble never takes the click, so you can keep clicking and typing underneath
  it, and it obeys the **always-on-top** switch like the icon does — with that
  off, other windows may cover the bubble too. A **long transcript is shortened
  to its opening** in the bubble, so a recorded fifteen-minute meeting no longer
  covers the whole screen with a column of text for the preview time — the full
  text is what was inserted at the cursor and what **History** keeps. It remembers the
  **monitor** you drag it to, not just a screen coordinate, so it comes back
  there after a restart, after a reboot that brings the second screen up late,
  and after a monitor is unplugged and reconnected. A built-in watchdog checks
  every 5 seconds that the icon is actually on screen and brings it back
  automatically if Windows drops it (display sleep, monitor or resolution
  changes, explorer restarts) — including re-applying the **always-on-top**
  state that Windows silently takes away, which is the usual reason the icon
  seems to have vanished when it is really just buried behind another window
  (switchable in Settings → Overlay). **Reset floating icon position** — in its
  right-click menu, in the tray menu under **More** and on the Overlay
  settings page — brings it back from wherever a drag or a rearranged monitor
  left it. The tray entry is the one that still works when the icon itself
  cannot be found or hit any more. **Unload model** — in the same right-click
  menu and in the tray menu under **More** — frees the memory the transcription model occupies,
  including the copy a Settings test loaded; the next recording loads it back
  automatically, normally from the local cache — it downloads again only if the
  cache was deleted or the model folder changed. While something is
  downloading — the Whisper model on first use, or an app update — the icon
  shows **how far it is, as a percentage** — in the middle of the round icon, on
  the wide shapes with "Downloading model" or "Downloading update" where there is
  room for it — so a multi-minute first download is visible at a glance instead
  of behind a notification that has long since disappeared. When the total size
  cannot be determined it shows a rotating sweep instead of a made-up number. A
  recording that runs meanwhile can still be seen: the icon moves with your
  voice, and in every style but the round Standard it is red around the number.
  The tray tooltip says it too, with the name and the size, for when the floating
  icon is switched off — and with the transcript anchored to the mouse pointer
  the previews keep working with the icon off as well, so switching it off costs
  you neither the download progress nor the text.
- **System tray app** — runs quietly in the background; icon shows
  idle / recording / transcribing state and names your configured hotkey
  ("Idle — press Ctrl+Alt+Space to record"), so a forgotten combination is a
  hover away. While you dictate it **counts the take up** ("Recording 1:12… press
  Ctrl+Alt+Space to stop"), so you can see how long you have been speaking
  against the maximum recording length. A transcription that runs longer than
  a few seconds — a long system-audio take on the CPU can need minutes — is
  counted the same way ("Transcribing for 1:12…") here, on the floating icon
  and on the Home page, so a slow one is never mistaken for a hung app; a
  dictation is done before that and keeps the plain "Transcribing…".
  Moved on to another window while it runs? **Don't insert this transcript**
  — the tray's and the floating icon's cancel entry while a take is being
  transcribed — lets the transcription finish but keeps its text away from
  the cursor: it goes to **Settings → History** instead of being pasted into
  whatever you are typing in by then. With the history switched off there is
  nowhere to keep it, and the entry reads **Discard this transcript** (on the
  Home page **Discard** instead of **Don't insert**).
  The entry is missing while a file or a kept recording is transcribed: their
  text never goes to the cursor.
  **Record system audio** sits next to
  **Start recording**, so the second source is one click away with or without
  a hotkey of its own, and it names the source it stops
  ("Stop recording system audio (insert text)") — with two start entries in
  one menu, a bare "Stop recording" would not say which take it ends.
  **Pause hotkey** — in this menu and in
  the floating icon's right-click menu, so it stays in reach with the tray icon
  switched off — suspends the global combination for a game or another app that
  wants the same keys; your hotkey is kept, and the pause is forgotten on the
  next start. While it lasts the tray status, the floating icon's tooltip and
  the Home page all say the hotkey is paused — a click on the icon or the Home
  page's **Start recording** still records, and what a running take names as
  the way to stop it is the click, not the hotkey.
  Only one instance runs at a time:
  starting the app again simply brings the running instance's settings
  window to the front. That window **reopens the way you left it** — the size
  you dragged it to, where you put it, maximized if it was — for as long as
  the app runs; a fresh start opens it at its default size again.
- **Transcript history** — the transcribed text of each recording is kept
  locally so you can copy it again from **Settings → History** if a paste is
  lost. The **audio of each take** is kept as well, for the days set under
  **Keep recordings for** (1–7, one by default), then deleted automatically —
  written while the transcription runs, so a crash, a failed model or a
  quit mid-transcription costs the transcript, never the words. A transcript
  whose recording is still kept has **Play** (one recording at a time, on the
  default output device; the button reads **Stop** while it plays, and a new
  recording stops it) and **Transcribe again**, which replaces the transcript
  with a new one at the time it was recorded; deleting the transcript deletes
  its recording too. A recording without a transcript gets a row of its own
  that says why: _Transcription failed_ with the error (selectable, from the
  keyboard too) — a failed transcription is tried once more by itself first,
  unless **Retry a failed transcription once automatically** is off — _No
  speech recognized_, _No text left_ (your replacement rules deleted all of
  it), _Transcribing…_ while it is being transcribed, or
  _Recording — its transcript is not in the history_ once **Transcripts to
  keep** or **Delete transcripts after** dropped its transcript, or when the
  history file could not be written; each with the source, its length and the date it is kept until.
  **Retry** transcribes it again with the current engine settings (filler
  filter, assistant profile and replacement rules included) and adds the
  transcript to the history at the time it was recorded — nothing is inserted
  at the cursor; with the history switched off the new transcript of either
  button goes to the clipboard instead, which the notification says. A retry
  keeps the recording until it expires, history on or off; the row's
  **Delete…** and **Clear history** delete it; one that fails again keeps the
  row with the new error. Nothing is kept while the history is off, and the audio stays on this computer — out of roaming profiles and backups (the folder for each platform is named in [settings.md](settings.md)).
  **Transcribe a file…** below the list takes a recording made elsewhere: pick
  an audio or video file of up to an hour (a voice memo, a recorded call), and
  its transcript appears in the history, never at the cursor. It is treated
  like a system-audio recording, with the same assistant profile, and its audio
  is kept as long as any other. The history has to be on, and no recording or
  transcription running.
  The list is searchable (`Ctrl+F` puts the caret straight into the
  search field, `Esc` clears it again without closing the window) by word
  **or by date** — a term made of digits, `-` and `:`
  such as `2026-09-05` or `14:` also matches the date and time of each row, and
  `today` and `yesterday` match the rows that say so, so a whole day's
  dictations are one search away. `"release notes"` in
  quotes finds those words as one phrase, and a leading `-` leaves out what
  you do not want (`budget -meeting`, `-2025`) — which keeps long meeting
  recordings, which mention everything, out of a search for a short note.
  The options for it are folded under **History settings** at the top of the
  page. Bounded in size (_Transcripts to keep_; applying a lower number deletes the
  older ones at once), optionally **deleted after a number of days**
  (Settings → History → _Delete transcripts after_, off by default) for
  dictations that should not stay on the computer, and easy to switch off or
  clear (the confirmation names how many transcripts that deletes) — and a
  single transcript you would rather not keep can be deleted on its own,
  without losing the rest. **Export…** saves the listed transcripts
  (the search filter applies) to a text file, starting in your Documents
  folder and after that wherever the previous export went, and names the file
  it wrote below the buttons; **Copy all**
  puts that same set on the clipboard as one block — so a searched-down
  handful of dictations goes straight into a mail or a note without a detour
  through a file.
  A **long transcript is collapsed** to its opening lines with a **Show more**
  toggle under it, so one recorded fifteen-minute meeting no longer buries
  every dictation below it under screens of scrolling — the collapse is what
  the row _shows_ and nothing else: the search still matches words the row is
  hiding — the row then shows the passage around the match instead of the
  opening — and Copy, Export and Copy all keep handing over the whole text.
  The newest one is a single click away: **Copy last transcript** in the
  tray menu and in the floating icon's right-click menu puts it straight back
  on the clipboard (when the newest transcript was not stored — the history is
  off, or its file could not be written — it says so instead of copying an older one) — and a **Recent transcripts** submenu in both of those
  menus lists the last five, so the one before last is a click away too,
  whichever of the two icons you work from, and ends with **Open history…**
  for everything older. The entries are numbered `1`–`5`, newest first: with
  the submenu open, pressing a digit copies that transcript and `H` opens the
  history, no arrow keys needed. Every other entry of the two menus has an
  underlined letter to press, the same one in both. With nothing to copy
  **Copy last transcript** is greyed out and its tooltip says why —
  no transcript yet, the history switched off (and where to turn it on), or a
  history file that could not be read — instead of promising one is coming.
  If the history file itself ever **cannot be read** — a hand-edit gone wrong,
  a backup tool holding it open — you are told exactly that instead of being
  shown an empty history, and nothing is written over it: your transcripts stay
  in the file, so they can still be rescued with a text editor. **Clear
  history…** starts a fresh one when you no longer need them.
- **Switch the dictation language from the tray** — **Dictation language** in
  the tray menu lists the same languages as Settings → Engine and ticks the one
  in use, so the next recording is transcribed in another language without
  opening the settings window at all. The entry itself names the language that
  is live ("Dictation language: English [en]"), so checking it before a
  dictation takes a glance at the menu, not a search for the tick among
  thirty-five entries. Naming the language instead of leaving it
  on _Auto-detect_ is what makes the recognition more accurate, and it is the
  one engine setting that changes between two dictations — anyone who works in
  two languages was paying for that accuracy with a walk through the sidebar
  several times a day. Both places write the same setting: change it here while
  the settings window happens to be open and its Language box follows, so
  saving there can never put the old language back. With the **Parakeet**
  backend the submenu says so instead of offering a list — that engine detects
  the language itself and ignores the setting, exactly as the Engine page
  already shows (the German Parakeet model names German, the one language it
  knows).
- **Switch the microphone from the tray** — **Microphone** in the tray menu
  lists the same input devices as Settings → Audio → _Input device_ (one plugged
  in while the app runs appears after a **Refresh** there) and ticks the one in
  use, so putting a headset on for a call (or taking it off after) is one click
  instead of a walk to the Audio page. A notification names the
  device the next recording uses, and an open settings window follows the
  choice, so saving there can never put the old device back. A switch during a
  recording applies from the next take. The entry itself names the device in
  use ("Microphone: USB Headset", or "Microphone: System default"), read from
  the settings and the device list the app last looked at — opening the menu
  never asks the audio system, so it cannot hang. Until any list has been read
  (the Audio page, the Home page, this submenu or a recording), a chosen device
  shows the plain "Microphone".
- **Switch the assistant from the tray** — **Assistant post-processing** in the
  tray menu turns the assistant on or off for microphone dictations, so a
  cleanup wanted for a mail does not follow you into a command line. The tick
  follows Settings → Assistant, a notification names the model and host the
  dictations go to, and system audio keeps its own switch on that page — see
  [Assistant](assistant.md). When the assistant rewrote the newest transcript,
  **Copy last transcript without the assistant** in the same menu puts the
  words as they were recognized on the clipboard — the way back from a rewrite
  that went wrong, or from a meeting turned into a summary.
- **Home hub** — the main window opens on a **Home page**: the live recording
  state with a big **Start/Stop** button (red while recording), your hotkey
  shown as key caps, at-a-glance cards for the active engine/model, language
  and microphone, quick actions, and your five most recent transcripts
  ("Today 10:34", the full date on hover) with one-click copy. A card or quick
  action that names an option opens its page right at that field. While you
  dictate the headline **counts the take up** ("Recording 1:12 — speak now"),
  the same clock the tray and the floating icon carry, right above the card
  naming the maximum recording length. Once a **system audio** hotkey is set, a second row of key
  caps appears and both rows are captioned with the source they start, so the
  two combinations are never confused for one another.
- **Settings window** — language, model, hotkey (with a press-the-keys
  **shortcut picker**), microphone, insert mode, notifications, autostart,
  model download folder and more — with explanatory tooltips on every option.
- **Built-in self-tests & status** — test the hotkey, the microphone (with a
  live level bar), download the model ahead of time and run a 5-second
  end-to-end transcription test, all from the settings window before the first
  real dictation. Every running test or download has a **Cancel** button, and
  the Engine page shows what was actually detected: NVIDIA GPU (CUDA) found?
  OpenVINO installed and which Intel devices (GPU/NPU/CPU)? Selected model
  already downloaded?
- **Choose your spoken language** for better accuracy, or let Whisper
  auto-detect it. Swap the model (tiny → large-v3, distil, turbo, a
  **German fine-tuned turbo**, or any CTranslate2 model from Hugging Face).
- **Hardware acceleration** — NVIDIA GPUs via CUDA (default backend), **Intel
  GPUs and NPUs** ("AI Boost" in Core Ultra) via the **OpenVINO** backend —
  with automatic CPU fallback whenever a device is unavailable. For maximum
  speed there is a third engine: **Parakeet** (NVIDIA Parakeet TDT via ONNX),
  which transcribes many times faster than Whisper in 25 languages — or, with
  primeline's German fine-tune of it, even more accurately in German, and with
  FluidVoice's **Fluid Speech Pro**, more accurately in all 25 languages at
  about half the CPU speed.
- **Cloud engines** (Beta) — OpenAI, Google Gemini or a LiteLLM proxy instead of
  a model on this PC, each with your own API key (Settings → Engine). The model
  list marks a recommendation, rates quality with up to three stars and cost
  with up to three `$`, and hides what cannot transcribe. Off unless you
  select one: a recording goes to the provider you picked and to nobody else.
  Details: [Settings](settings.md#cloud-engines).
- **A fallback engine for a provider that does not answer** — with a cloud
  engine as the main one, a second engine takes over when the provider cannot be
  reached, is at its limit or refuses the key. The recording that ran into it is
  transcribed as well, and the app returns by itself once the provider answers.
- **A fallback engine while the graphics memory is full** — off by default
  (Settings → Engine). The app reads the NVIDIA card's VRAM usage every 5 s
  and, at or above 70 % (both adjustable), transcribes with a second engine —
  typically the Intel NPU via OpenVINO, or the CPU — and unloads the main
  model, so a game or another GPU program gets its memory. It switches back
  once the memory is free again, never in the middle of a take, and announces
  each switch. Details: [Settings](settings.md).
- **Optional assistant post-processing** — pipe the transcript through any
  OpenAI-compatible API (local **Ollama**, LM Studio, llama.cpp, OpenWebUI, or a
  hosted service) with a **freely editable system prompt** (a sensible default
  is built in, one click restores it — and it asks first if you have edited
  the prompt, because nothing else keeps a copy of what you wrote). **Two
  profiles, one connection:** _Microphone dictation_ and _System audio_ each
  have their own switch and their own prompt (the second one also an optional
  model override), because a dictation wants punctuation and filler removal
  while a recorded meeting wants minutes or a summary.
- **Mute other apps while dictating** — optionally mute **Discord, Zoom, Slack,
  Teams, OBS** (or any app with a global mute keybind) for exactly the duration
  of a recording, so your dictation isn't transmitted into a voice call, then
  restored when you stop. Works via the app's own **push-to-mute / toggle-mute**
  keybind — no API or account needed — and ready-made presets bring each app's
  documented keybind along, so there is nothing to look up.
- **First-run setup wizard** — the very first launch walks you through the
  essentials (hotkey, language, a speech engine **recommended for this PC** or
  picked by hand, the microphone with a 3-second level test, startup
  behaviour); everything stays changeable in Settings later. Leaving it
  after the first page asks first, so a stray `Esc` does not drop the choices
  made so far.
- **Autostart with Windows** (configurable; Linux and macOS equivalents
  included). The entry survives updates: the in-app updater keeps the
  executable's path, and if you replace the exe by hand — a manually downloaded
  build, a rename, a move — the next start repairs the registered path instead
  of silently booting the old version. It also **reports back**: the settings
  page shows the command the system actually has on file, an entry Windows
  switched off in _Task Manager → Startup apps_ is named as such (and switched
  back on when you save), and a registration that fails says so instead of
  looking fine until the next reboot.
- **Cross-platform code base** — Windows first; Linux and macOS are prepared
  (see [platform notes](#platform-notes)).

## The floating icon: styles and shapes

<p align="center">
  <img src="../images/icon-styles.webp" width="720" alt="The floating icon while it records, in its four styles Standard, Classic, Modern and Fancy, each of them round, with one line and with two lines of text.">
</p>

Settings → Overlay → **Icon style** changes how the icon looks:

- **Standard** — a wavy equalizer ring that shimmers gently while idle, pulses
  with your live microphone levels while recording, and shows an orange mic glyph
  while transcribing.
- **Classic** — a studio microphone in a ring of LEDs that shows the level.
- **Modern** — a flat tile whose colour shows the state and whose microphone
  becomes a waveform while you speak.
- **Fancy** — a glass ball that glows and swirls with your voice.

**Icon shape** offers **One line** and **Two lines** beside the round icon, in
every style. A wide icon is three times as wide as the round one of the same
size, never more, and grows from its place towards the middle of the screen. It
shows:

| State                            | What you see                                                                                                                                                  |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Idle                             | The microphone and your hotkey, or that it is paused                                                                                                          |
| Recording                        | Your voice and the clock; with **Live transcript preview while recording** on, the newest words as soon as some are understood                                |
| Transcribing                     | The words so far, or "Transcribing…"                                                                                                                          |
| After the recording              | The finished text for the display time, if **Show the transcribed text after each recording** is on. A long one runs through; of a very long one, the opening |
| Downloading a model or an update | How far it is and, if there is room for it, which of the two                                                                                                  |

With **Icon text → Show the transcript** off, only the words you spoke leave the
icon: they appear in the bubble, as with the round one. **Speed** is how fast text
runs through the icon, from 0.5× to 3×; when you speak faster than that, your
newest words take the place of the old ones. While you point at that row, the
selected style shows what is set there.

No bubble opens beside a wide icon that shows the transcript. With **Show the
transcript at** set to **The mouse pointer** the bubble there stays as well.

## Automatic updates

**Settings → Updates → Install updates automatically** is on by default. With
it, the Windows `.exe` build keeps itself current without a click:

- **When it looks.** On startup and then every 4 hours, counted on the wall
  clock — a PC that slept through a due check checks when it wakes. A failed
  check is tried again after 15 minutes, then 30, 60 and 120, never more often.
  While this switch is on, the startup check is implied: **Check for updates
  on startup** shows ticked and cannot be switched off.
- **What it installs.** Only the newest **stable** release that is newer than
  the running one — never a pre-release (even with **Include pre-releases**
  on, which only lists them), never a downgrade — and only a release whose
  `.exe` download size and SHA-256 digest GitHub publishes, so the file can be
  checked exactly as the manual install checks it — once after the download
  and again right before it is swapped in. Anything else is announced as
  before ("Update available: … — open Updates to review and install").
- **When it installs.** The download runs in the background and is not shown
  on the floating icon (that display stays for model downloads and the
  updates you start yourself). The program file is only swapped once the app
  has been idle for two minutes: not recording, not transcribing or typing,
  no download running, no recording playing, and no settings window, setup
  wizard, message box or menu of the app open. Until then it waits.
  An update you start yourself on the Updates page installs as soon as its
  download is done, without that quiet time — but never over a take: while one
  is recorded or transcribed the page says **Update ready — installs once the
  recording is transcribed** and the app restarts when the text is there. The
  same goes for a test or model download in Settings and for an open question.
  Settings you changed meanwhile and did not apply are lost then; the page says
  so. **Cancel download** still stops the update, and so does closing the
  settings window, which asks first.
- **The restart.** The app closes, the new version replaces the program file
  (same path, so shortcuts and the autostart entry keep working) and comes
  back **in the tray without opening a window**, like a start with Windows. A
  notification says **Updated to v…** (if notifications are on). No "What's
  new" dialog opens by itself — the version pill on Home has it.
- **When it fails.** A download that fails its check, or a swap that brought
  the old version back, is reported in a notification pointing at Updates, and
  that version is **not tried again automatically** — install it from the
  Updates page, or wait for the next release, which is tried again. A
  download cut off by the network or a timeout is tried again later instead:
  four hours after the first failure, twice as long after each further one
  (at most a day), and only the first failure shows a notification.
- **Where it does nothing.** A source checkout, Linux and macOS cannot replace
  their own program file: the switch is disabled there and the startup notice
  works as before. With **Ignore SSL certificate errors** on, automatic
  installs pause — an unauthenticated program file is only ever installed by
  a click past the install dialog's warning (ADR-0006, ADR-0014).

Switched off, nothing of this runs: the startup check (if on) announces a new
release, and **Updates** installs it on a click.

## Platform notes

| Platform    | Status                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ----------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Windows** | Primary target; exe built by CI. Autostart via registry `Run` key. Recording system audio works for **any output device** on the released exe, which bundles its own PortAudio with WASAPI loopback ([ADR-0010](../adr/0010-the-windows-release-ships-its-own-portaudio.md)) — no “Stereo Mix” and no virtual cable. Running **from source** ships no such DLL, so there it still needs “Stereo Mix” enabled (present on most onboard audio, but disabled) or a virtual audio cable. |
| **Linux**   | Runs from source. Wants `xclip`/`xsel` for clipboard paste mode (without them paste falls back to simulated typing) and an X11 session for global hotkeys (Wayland restricts global key grabbing). Autostart via `~/.config/autostart`. Recording system audio works out of the box (PulseAudio/PipeWire monitor sources).                                                                                                                                                           |
| **macOS**   | Runs from source; grant Accessibility + Microphone permissions. Tray/hotkey main-thread quirks may need polish — contributions welcome. Autostart via LaunchAgent. Recording system audio needs a virtual output device (BlackHole).                                                                                                                                                                                                                                                 |
