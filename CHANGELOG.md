# Changelog

All notable changes to this project are documented here. The format is based on
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

Released Windows builds are published on the
[GitHub Releases](https://github.com/fo0/listen-to-me/releases) page — each
release lists the commits it contains (auto-generated) and attaches the portable
`.exe`. Release tags follow the `vYYYY.MM.DD.<build>` scheme, so the Releases
page is the authoritative, always-current history; this file highlights notable
changes at a glance.

## [Unreleased]

### Added

- **Four styles for the floating icon.** Settings → Overlay → **Icon style**:
  **Standard** (as before), **Classic** with a studio microphone in a ring of
  LEDs, **Modern** as a flat tile and **Fancy** as a glowing glass ball. Each
  tile shows the running icon; point at one to see it record. Saved as
  `overlay.style`. (#573)
- **Two wide shapes for the floating icon, with the text in it.** Settings →
  Overlay → **Icon shape**: **Round** (as before), **One line** and **Two
  lines**, three times as wide as the icon and in every style. They show your
  hotkey at rest, your voice and the clock while you record, and the finished
  text, which runs through when it is long; the words appear while you speak
  with the live transcript preview on. No bubble opens beside a wide icon that
  shows the text. Point at a style to see a whole take. Saved as `overlay.shape`.
  (#576)
- **A wide icon without the transcript, and a speed for its text.** Settings →
  Overlay → **Icon text**: with **Show the transcript** off, One line and Two
  lines show only the animation and the clock while you record, and the text
  appears in the bubble, beside the icon or at the mouse pointer. **Speed** sets
  how fast text runs through the icon, from 0.5× to 3×; the previews show it at
  once. At 1× it runs much slower than before, and evenly: when you speak faster
  than that, your newest words take the place of the old ones. Saved as
  `overlay.icon_transcript` and `overlay.icon_text_speed`. (#581)
- **Cloud engines (Beta).** Settings → Engine → **Backend** offers OpenAI, Google
  Gemini and LiteLLM beside the engines on this PC, each with your own API key.
  The model list hides what cannot transcribe, rates the rest with up to three
  stars and marks a recommendation; models of a LiteLLM proxy are recognised by
  what the proxy says about them. Nothing changes unless you select one, and the
  page names the server your recordings go to. Saved as `cloud` and
  `cloud_model`. (#567)
- **Live text while you speak, with a cloud engine too.** OpenAI's
  `gpt-live-transcribe` and Google's `gemini-transcribe-live-1` show every word
  as you say it; with the other models a phrase at a time appears, and the phrases
  joined are the final text, at no extra cost. **Send the whole recording again at
  the end** trades twice the cost for better text where two phrases meet; saved as
  `cloud_final_pass`, off by default. One switch, the live transcript preview, now
  also below the model on Settings → Engine; while it is on, audio is sent before the
  recording ends, and a notification says so once. The model list shows the cost with
  up to three `$`. (#569)
- **The fallback engine covers a cloud provider that does not answer.** The
  recording that ran into it is transcribed with the fallback engine, and the
  app returns to the provider by itself. The card on the Engine page is now
  called **Fallback engine**. (#567)
- **Choose when the stop sound plays.** Settings → General → **Stop sound**
  plays it **When the recording stops** (the default) or **When the text is
  ready**. Saved as `beep_stop_at`. (#558)
- **A key of your choice cancels a dictation.** Settings → General → **Cancel
  hotkey** (empty = off) discards the running microphone recording from any app,
  like "Cancel recording" in the tray menu: `Esc`, `F8` or a combination, typed
  or picked with **Change…**. The app in front gets the key as well; `Esc` in a
  window or menu of this app does not cancel, and a system audio recording is
  never cancelled this way. Whoever had **Esc cancels the recording** switched on
  keeps `Esc`. Saved as `cancel_hotkey`, which replaces `esc_cancels`. (#571)
- **Transcribe an audio or video file.** Settings → History → **Transcribe a
  file…** turns a voice memo, a recorded call or a video of up to an hour into
  a transcript in the history, on this computer and with the engine in use.
  Nothing is inserted at the cursor. With the assistant on for system audio,
  its prompt applies to files as well.
- **Rarely used options are folded away.** The settings pages start with what
  most people change and fold the rest into one line that names its current
  values: **Advanced** on the Engine page and on the assistant's _Connection_
  card, the assistant's **Instructions**, the **Phrases** for silent takes and
  the **History settings**. "Find a setting" and a refused **Save** open the
  section they lead to. (#541)
- **Every entry of the two icon menus has an access key.** In the tray menu and
  the floating icon's right-click menu each entry has an underlined letter, the
  same one in both: `S` starts a recording, `C` copies the last transcript.
  (#541)
- **"Unsaved changes" in the settings window.** The bottom line says when
  something still waits for **Apply** or **Save**. (#541)
- **Fallback engine while the graphics memory is full.** Settings → Engine →
  **Fallback engine while the graphics memory is full** (off by default) reads
  the NVIDIA card's VRAM usage every 5 seconds and, at or above 70 % (both
  adjustable), transcribes with a second engine — typically the Intel NPU or
  the CPU — and unloads the main model; it switches back once the memory is
  free again. A switch never interrupts a take and is announced in a
  notification. **Recommend a fallback for this PC** picks the NPU when
  OpenVINO lists one, else the CPU. Without an NVIDIA driver or card the main
  engine stays active and the app says so once. A fallback engine whose model
  cannot load (OpenVINO missing) hands back to the main engine, says so once
  and stays off until it is changed; one whose device does not work (no NPU)
  runs on the CPU for the session. Saved as `vram_fallback`.
- **A cue when nothing was inserted.** With the start/stop sound on, a take
  that put nothing at the cursor — too short, no speech, held back as a
  recognition error, a failed transcription or insertion — ends with a low
  double tone instead of sounding like one that worked. A take too short to
  keep plays it in place of the stop cue. Windows only, like the other cues;
  follows the chosen sound and volume.
- **Fade the floating icon while idle.** Settings → Overlay → **Fade the icon
  while idle** (off by default) draws the icon see-through while nothing is
  happening, so it no longer covers what is underneath; it turns solid while
  you record, while a transcript is being made, during a download and whenever
  the pointer is on it. Saved as `overlay.fade_when_idle`.
- **Automatic updates.** Settings → Updates → **Install updates
  automatically** (on by default) checks GitHub Releases on startup and every
  4 hours, downloads and verifies the newest stable release in the background
  and installs it once the app is idle — not while you record, transcribe or
  have a window open — then comes back in the tray without opening a window
  and says "Updated to v…". Windows `.exe` build only; paused while "Ignore SSL
  certificate errors" is on; a version whose automatic install failed is not
  tried again automatically. Saved as `auto_update`.
- **Assistant switch in the tray menu.** **Assistant post-processing** turns
  the assistant on or off for microphone dictations without opening the
  settings window, and the notification names the model and host the
  dictations go to. A profile with no usable endpoint stays off and points at
  Settings → Assistant; the system-audio switch stays on that page.
- **Copy last transcript without the assistant.** When the assistant rewrote
  the newest transcript, this entry in the tray menu and on the floating
  icon's menu puts the words as they were recognized on the clipboard. Held in
  memory until the next transcript; the rewrite stays what was inserted and
  stored, and the entry is gone once that rewrite is deleted from History.
- **System-audio transcripts to the clipboard.** Settings → Audio → _System
  audio_ → **Insert the transcript at the cursor** can now be switched off: a
  recorded meeting's transcript is then copied to the clipboard instead of
  being pasted into whatever window has the cursor by the time it is done. The
  history keeps it either way. Saved as `system_audio.insert_at_cursor`.
- **Keep recording past the maximum length.** The notification that warns 30
  seconds before the maximum recording length now offers more time: click it
  and the take carries on without a gap for as long again as its cap (5 more
  minutes for a dictation by default, 15 for system audio), up to one hour in
  total. The new end is announced the same way.
- **Leave out the final period.** A new option under Settings → General →
  _Insert text by_ inserts a transcript without the period Whisper ends it
  with, so a dictated chat message or search term arrives as "See you at noon"
  instead of "See you at noon.". An ellipsis, "?" and "!" stay; the history and
  every clipboard copy keep the period. Off by default (`drop_final_period`).
- **Turn a misheard word into a text replacement from History.** Select the
  word in a stored transcript, right-click it and pick **Add a text replacement
  for “…”**: Settings → Engine → _Text replacements_ opens with the rule
  started and its right-hand side selected, so only the correct spelling is
  left to type before saving.
- **Floating icon size.** Settings → Overlay → **Icon size** draws the floating
  icon small (48 px), normal (64 px, as before) or large (96 px). It grows or
  shrinks around the spot it was parked and keeps that place after a restart.
  Saved as `overlay.size`.
- **Delete transcripts after a number of days.** Settings → History → **Delete
  transcripts after** removes transcripts once they reach that age — when you
  save, at startup and hourly while the app runs. Off (_Never_) by default.
  Saved as `history_days`.
- **Focus for Auto-configure.** Settings → Engine → **Focus** next to
  _Auto-configure for this PC_ weighs accuracy against speed: **Balanced** (the
  default, as before) leans to accuracy while dictation and the live features
  keep up; **Quality** takes Whisper large-v3 on an NVIDIA GPU, Fluid Speech
  Pro on Parakeet and the turbo on a 6-core CPU (German keeps its fine-tunes);
  **Speed** takes a lighter Whisper model on the CPU. Saved as
  `autoconfig_focus`.
- **Fluid Speech Pro as a third Parakeet model.** Settings → Engine →
  **Parakeet model = fluid-speech-pro** runs FluidVoice's fine-tune of
  Parakeet TDT 0.6B v3: the same 25 languages, detected automatically, with
  fewer errors in all of them (German 3.76 % against 4.12 % WER on the Open ASR
  Leaderboard's multilingual track). On a CPU it takes about twice as long as
  v3, so v3 stays the default and the recommendation; existing settings are
  untouched. Downloads once (~800 MB at int8) from a pinned revision, into its
  own folder (CC-BY-4.0, attribution in the
  [troubleshooting guide](docs/guide/troubleshooting.md#maximum-speed-parakeet-backend)).
- **Stop a dictation by pausing.** A new option under Settings → Audio,
  **Stop after silence**, ends a toggle-mode microphone recording by itself
  once you have spoken and the microphone has then stayed quiet for the chosen
  number of seconds — the text is inserted as if you had pressed the hotkey
  again. Off by default (`auto_stop_silence`); never applies to hold mode or
  to system-audio recordings.
- **Quit asks first while a take would be lost.** Choosing **Quit** in the
  tray menu or the floating icon's menu while a recording is running or still
  being transcribed asks whether to quit anyway, because that take would be
  gone — not inserted and not kept in the history. **Keep running** is the
  default answer; when no take is running, Quit closes the app right away as
  before.
- **Switch the microphone from the tray.** A **Microphone** submenu in the
  tray menu lists the input devices of Settings → Audio and ticks the one in
  use; a click switches the device the next recording uses, without opening
  the settings window. An open settings window follows the choice.
- **Add a space after each transcript.** A new option under Settings →
  General → _Insert text by_ ends every inserted transcript with one space, so
  dictating sentence by sentence into the same field no longer glues each take
  to the end of the previous one. Works for paste and simulated typing and at
  the end of live typing; the history and clipboard copies stay without the
  space. Off by default (`append_space`).
- **`Ctrl+Tab` steps through the settings pages.** `Ctrl+Tab` /
  `Ctrl+Shift+Tab` and `Ctrl+PgDown` / `Ctrl+PgUp` move to the next or
  previous page from any field, wrapping at either end, as in any tabbed
  dialog.
- **Find a setting by name.** **Find a setting…** above the settings sidebar
  lists every option whose name contains the words typed, with its page; a
  pick (or Enter) opens that page with the option in view and focused.
- **A dead microphone is reported while the take is still running.** A
  microphone that delivered no signal at all — wrong input device, mute
  switch, revoked permission — was only named once the take was over, after
  the whole dictation had gone into it. Three seconds into a microphone take
  the captured audio is now checked once, and digital silence raises a
  notification while the recording continues. A quiet signal (a working
  microphone before the first word) and system-audio takes are left alone.
- **Auto-configure can optimize for the CPU, the GPU or the NPU.**
  "Auto-configure for this PC" always recommended one setup in its fixed order,
  and never an Intel NPU. An **Optimize for** dropdown beside it now keeps the
  recommendation on one device class: **CPU** (Parakeet or faster-whisper on
  the processor, even with a graphics card there), **GPU** (NVIDIA through
  CUDA first, else the Intel graphics through OpenVINO — a smaller model on
  graphics that are not an Arc) or **NPU** (OpenVINO on the Intel NPU, int8,
  starting with the small model). **Auto (recommended)** is the default and
  recommends exactly what it did before. A GPU or NPU no installed engine
  reports is greyed out with the reason, and is never swapped for another
  device behind the user's back. The choice is saved as `autoconfig_target`;
  the setup wizard keeps using Auto. (#336)
- **The settings window reopens the way it was left.** Every close destroyed
  the window, so each open snapped back to 980×720 in the middle of the screen
  — enlarged to read the History, moved beside the window being dictated into,
  and back again the next time. It now comes back with the size, position and
  maximized state it was closed with, for as long as the app runs. Not stored
  across restarts on purpose: desktop coordinates do not survive a reboot that
  brings a second monitor up late.
- **Clicking a notification opens the place it names.** Many notifications end
  on where to act — "check the input device under Settings → Audio", "it is in
  Settings → History", "see the log file" — and each one was a dead end: read
  it, then walk the tray menu and the sidebar to the page it named. A click on
  the notification now opens that page of the settings window, or the log
  file. A notification that names no place (or another program's settings)
  still does nothing when clicked.
- **A running transcription can be kept away from the cursor.** A long
  system-audio take can transcribe for minutes, and by the time it is done the
  user is typing somewhere else — which is where its text was pasted. While a
  take is being transcribed, the cancel entry of the tray menu and of the
  floating icon's menu now reads **Don't insert this transcript**: the
  transcription runs to the end, its text goes to Settings → History, and
  nothing reaches the cursor or the clipboard. With the history switched off
  the message says the text is discarded.
- **A tap in hold mode says why nothing was recorded.** Pressing and releasing
  the hotkey the way toggle mode works ends a push-to-talk take after a
  fraction of a second, and "Recording too short — nothing inserted." left
  someone new to hold mode guessing. In hold mode the message now names the
  combination and adds that it has to stay down while speaking — for the
  system-audio hotkey with its own combination and mode.
- **`Ctrl+S` applies the settings.** Saving a value changed deep in a page meant
  reaching for the footer, while the key every editor binds to "save" did
  nothing. It now applies every change from whichever field has the focus and
  keeps the window open — Apply, not Save, because a save keystroke that makes
  the window vanish is not what that key does anywhere else. The Apply
  button's tooltip names the shortcut.
- **A long transcription is counted, not just announced.** A fifteen-minute
  system-audio take can transcribe for minutes on the CPU, and the tray, the
  floating icon and the Home page said "Transcribing…" the whole time — a status
  that never moves cannot be told from an app that hung. Once a transcription
  has run for five seconds they now count it up ("Transcribing for 1:12…"),
  including a preview bubble that is up, and pressing the hotkey meanwhile
  answers "Still transcribing the previous recording (1:12 so far)…". A
  dictation is done before that and keeps the plain word.
- **`F3` and `Shift+F3` step through the matches in the Help page's search.**
  The find field has had `Ctrl+F` and a pair of **Previous** / **Next**
  buttons, and Enter stepped on — but only while the caret was still in the
  field. Reading a hit means clicking into the document or scrolling it, and
  from there the only way to the next one was the mouse, back up to the button
  row above. The two keys every editor and browser binds for this now do it
  from anywhere on the page, with the same wrap-around the buttons use. Pressed
  with the field still empty they put the caret in it rather than doing
  nothing, because a keystroke that is silently ignored cannot be told from one
  the window never received.
- **The transcript can now appear at the mouse pointer instead of beside the
  floating icon.** Settings → Overlay → **Show the transcript at** moves both
  previews — the rolling live one while you speak and the flash after a take —
  from the floating icon, wherever you dragged it (still the default, so
  nothing changes for anyone who leaves it there), to the mouse pointer, which
  the bubble then follows while you dictate. Dictating into a window on another
  screen meant reading the words in whatever corner the icon happens to live in
  — the text on one monitor, your eyes on the other, which for a live preview
  defeats the point of having one. At the pointer the text lands beside the
  field it is going into: below-right of the cursor, flipped at a screen edge,
  kept inside the monitor the pointer is on, and never drawn over the pointer
  itself. Two things follow from where it now sits. It works with the floating
  icon **switched off entirely** — no icon anywhere, the text where you are
  looking, which is arguably the most useful way to run it — and it obeys
  **Keep the icon above all other windows** in both positions, so with that
  setting off other windows may cover the bubble too. That is the rule the
  bubble beside the icon has always followed, kept deliberately for the new
  spot rather than quietly excepted from it. Fixed on the way: the bubble
  never passed clicks through to the window underneath, so a click that landed
  on it was swallowed instead of reaching what you aimed at — survivable while
  it only sat beside the icon, not survivable under the cursor.
- **A second hotkey records what the computer plays.** A call, a meeting, a
  video, a voice message — transcribed by the same local model and inserted at
  the cursor like a dictation, and controlled exactly like one (press once to
  start, again to stop; hold mode works too). The app could only ever hear the
  microphone, so getting a call into text meant playing it into the room and
  recording that back, with everything the speakers and the room added to it.
  The second source brings its own device, its own maximum length (900 s by
  default, because a recorded meeting is not a dictation) and its own assistant
  profile: the Assistant page is now one shared connection with two profiles,
  **Microphone dictation** and **System audio**, each with its own switch and
  its own prompt, the second one with a model override as well. It is reachable
  by hotkey, from the tray menu and from the floating icon's menu; the Home hub
  shows a second row of key caps once a hotkey is set, and every control that
  used to say "Stop recording" now names and stops the source that is actually
  running. What it records from is an ordinary loopback/monitor **input** device
  the operating system provides — Linux (PulseAudio/PipeWire) has a
  "Monitor of …" source for every output and needs no setup, Windows has
  "Stereo Mix" on most onboard audio but ships it disabled (Sound Control Panel
  → Recording tab → right-click → **Show Disabled Devices**) and otherwise takes
  a virtual cable such as VB-CABLE, macOS needs a virtual output device such as
  BlackHole — because the shipped audio stack cannot ask Windows for a loopback
  stream directly
  ([ADR-0009](docs/adr/0009-system-audio-is-captured-through-a-loopback-input-device.md)).
  Without such a device the take is **refused**, with that instruction in the
  notification: falling back to the default input is deliberately not done,
  because that one is a microphone — recording the room while you asked for what
  the computer plays is a wrong result, not a degraded one, and nothing about
  the resulting text would give it away.
- **Recording what the computer plays now needs no setup on Windows — and the
  device list finally names your outputs.** The released `.exe` brings its own
  PortAudio, built with WASAPI loopback and pinned by commit SHA like every
  action in the release workflow, so Windows offers a recordable
  “… [Loopback]” input for **every** output device: no “Stereo Mix” to un-hide
  and switch on, no virtual audio cable, and a laptop with nothing but a USB
  headset can record a call at all — until now it could not, because the
  PortAudio inside the audio library's own wheel enumerates no loopback device
  whatsoever. The picker was the other half of the same failure: it can only
  ever list _input_ devices, so a machine without “Stereo Mix” showed a list of
  microphones under a card headed “System audio” and nothing that answered
  “where are my speakers?”. It is now two labelled groups — the devices that
  record what the computer plays first, each named after the **output** it
  records, then the microphones — the first heading stays visible with a “None
  found” row under it when nothing was found, and the hint below names the
  outputs that no loopback device covers (three by name, then a count) followed
  by the fix for your platform. Two consequences worth knowing: the swap is not
  scoped to this feature — the bundled binary answers for **all** audio in the
  exe, microphone dictation included, which is why the release refuses to
  publish a DLL that does not export `PaWasapi_IsLoopback` and why the exe's
  self-test has to pass; and the version string cannot tell the two binaries
  apart, because a correct new build reports `PortAudio V19.7.0-devel, revision
unknown` — byte for byte what the old bundled one reports — so the log line
  names the **file** that was loaded and whether loopback is supported instead
  of a version. Running from source is deliberately unchanged: `pip install -e .`
  ships no DLL, so there “Stereo Mix” or a virtual cable is still required
  ([ADR-0010](docs/adr/0010-the-windows-release-ships-its-own-portaudio.md)) —
  and because that swap reaches all audio, there is a way back out of it:
  `system_audio.bundled_portaudio: false` in `config.json` loads the wheel's
  old binary again, at the price of recording what the computer plays on
  Windows and nothing else.
- **A silent take no longer inserts a phrase nobody spoke — and the recording
  decides that, not the wording.** A transcript is dropped only when the take's
  own audio carried no usable signal: the clip statistics that already decide
  whether an empty result is reported as a dead microphone or as unrecognized
  speech have to come back **silent or too quiet** first, and a verdict that
  could not be computed at all keeps the text. Only then is the transcript
  matched against the phrase list, and only as a whole — a listed phrase inside
  a longer dictation is never touched. A take that carried real speech is never
  filtered, however it reads, so a "Vielen Dank." you really did dictate lands
  at the cursor like any other dictation. What the filter is for is the take
  you meant to be empty: press the hotkey, say nothing, press it again, and
  what landed at the cursor was "Vielen Dank.", "Thank you." or a subtitle
  credit. Not one of those strings exists anywhere in this app — a repo-wide
  grep finds none of them; they come out of the model. Whisper's training data
  is subtitle-heavy, and a stretch of video without speech is usually subtitled
  with the clip's closing phrase, so near-silence decodes to the most likely
  "silence continuation" the model ever saw. Neither guard already in place
  catches that: the VAD silence filter (`vad_filter`, Silero) keeps a chunk as
  soon as there is room noise or a keyboard click, and faster-whisper's
  `no_speech_threshold` only drops a segment when `no_speech_prob` is high
  _and_ `avg_logprob` is low — while these hallucinations are decoded with high
  confidence and pass every quality gate the decoder has. The audio is what
  tells the two cases apart, because the wording cannot: "Vielen Dank" and
  "Thank you" are complete messages people dictate, and going by the list alone
  would answer a spoken one with nothing at the cursor, nothing in the history
  and no way to get it back. A take the recording does condemn is dropped and
  reported exactly like one with no speech: nothing is inserted, and nothing
  goes into the history. The single drop neither the list nor the recording has
  a say in is a transcript with **no letter and no digit** left in it (`...`,
  `♪♪`) — there is nothing there to insert either way. The list is editable on
  the Engine settings page (18 phrases ship by default, German and English) and
  the whole filter switches off. Matching ignores case and the punctuation
  around the phrase but keeps brackets — so the annotation `[Musik]` is caught
  while a dictated `Musik` is inserted as spoken — and a take that has already
  live-typed text is never filtered, because that text cannot be taken back.
- **The assistant's "Test connection" can be cancelled.** It was the one test
  in the settings window with no way out: the microphone test, the model
  download, the transcription test and the update download all have a
  **Cancel** button, while this one held the page for the full request timeout
  — configurable up to 600 s, and deliberately set high for slow local models.
  Testing a wrong URL or a stopped Ollama could therefore sit on "Testing…"
  for ten minutes. Cancel detaches the waiting worker rather than aborting the
  request, which cannot be recalled once sent: the answer still arrives and is
  discarded, so it can no longer overwrite the status line minutes later.
  Closing the settings window detaches a running test the same way.
- **The Text replacements field says which of its rules took effect.** A rule
  with a typo — an arrow written as `->`, a line with nothing on its left-hand
  side — was skipped with a warning that only ever reached the log file, so
  the field looked exactly like one whose rules all work and the next
  uncorrected dictation was the first hint. A line under the field now counts
  the active rules and names the ignored ones while they are being typed
  (`2 rules active · 1 line ignored: line 4 has no “=>”.`), capped at three
  named lines plus a count so a pasted-in list of junk stays one line.

- **Copy all** on the History page — puts every transcript the list currently
  shows on the clipboard in one block, newest first and each with its date,
  which is exactly what **Export…** would have written to a file. The search
  filter applies to both, so a handful of dictations found by a word or a date
  goes straight into a mail or a note; before this, getting more than one
  transcript out meant exporting to a file and opening it, or pressing the
  per-row **Copy** button once per transcript.

- **The History search finds a date, not just a word.** Every row on
  Settings → History carries a `YYYY-MM-DD HH:MM` stamp, but the search field
  only ever looked at the transcript text — and a dictation does not repeat its
  own date, so "what did I dictate last Friday" was the one obvious question
  the field could not answer. A term made only of digits, `-` and `:`
  (`2026-09-05`, `2026-09`, `14:`) is now matched against that stamp as well.
  Ordinary words are still matched against the text alone, a single digit
  stays a word, and nothing a query found before stops being found.

- **Text replacements** (Settings → Whisper) — `heard => written` rules applied
  to every finished transcript, one per line. Whisper mis-hears the same domain
  word the same way every time, and the initial prompt only _biases_
  recognition; these rules fix what it got wrong anyway before the text reaches
  the cursor. Case is ignored and whole words are matched, so one rule catches
  the word at the start of a sentence as well as inside it, and the replacement
  is inserted exactly as written.

- **A recording survives a microphone that disappeared.** The selected
  microphone is stored as a PortAudio device index, and those are positional:
  unplugging a USB headset (or plugging anything else in) made the stored index
  point at nothing, and the dictation was lost to a raw PortAudio error naming
  no fix. The take is now recorded with the system default instead, and a
  notification says so once per device — never a silent swap of the recording
  device.

- **Pause hotkey** in the tray menu — suspends the global hotkey while a game,
  a remote session or another app needs the same keys, without changing (and
  having to remember) the configured combination. The tray status says it out
  loud while it is off, and the pause is deliberately not remembered across a
  restart.
- **A “Recent transcripts” submenu in the tray menu** — the last five
  transcripts, newest first, each one click away from the clipboard. "Copy last
  transcript" only ever reached the newest one; anything older meant opening
  Settings → History.
- **A running clock for the recording** in the tray status line and the tray
  icon's tooltip ("Recording 1:12… press Ctrl+Alt+Space to stop") — how long
  you have been dictating was invisible until the heads-up 30 seconds before
  the maximum length. The **floating icon carries the same clock** in its
  tooltip, so the take length is on the control that never leaves the screen
  and not only on the one that can be switched off. The **Home hero counts the
  take up as well** ("Recording 1:12 — speak now"): the biggest and most
  explicit recording control the app has showed a frozen "Recording" for the
  whole take, so anyone dictating from the open window was the one user without
  the clock.
- **The “Recent transcripts” submenu on the floating icon's menu too** — the
  shortcut past Settings → History existed only in the tray, which is exactly
  the icon someone working from the floating control may have turned off.
- **Find in help** on the Help / Troubleshooting page (`Ctrl+F`, or the field
  above the text): all topics live in one long page whose only navigation was
  the "Jump to" list at the very top, so an error message you can read on your
  own screen was not something you could search for. The search wraps around
  and only says "Not found" for a word the page really does not contain.
- **`Ctrl+F` on the History page** puts the caret straight into the transcript
  search field, the same key the Help page's find field uses. The field was
  reachable by mouse only, and it sits above a list a long history has already
  scrolled past; pressing the shortcut twice replaces the old search term
  instead of appending to it.

- **The floating icon remembers the monitor** it was left on, not just a screen
  coordinate — so it comes back to the right screen after a restart, after a
  reboot that brings the second monitor up late, and after a monitor is
  unplugged and reconnected.
- **Reset icon position** — in the floating icon's right-click menu and on the
  Overlay settings page — brings the icon back from wherever a drag or a
  rearranged desktop left it, without editing `config.json`.
- **A request timeout for the assistant**, editable in Settings → Assistant
  (`assistant.timeout`, 120 s by default): how long a finished dictation is held
  back waiting for the LLM before the raw transcript is inserted instead.
- **Test connection** on the Assistant settings page — sends one sample sentence
  and shows the reply, so the endpoint is verified before a dictation depends on
  it.
- **A Releases link in the window footer**, next to the version and the
  existing GitHub link — straight to the download page, which is where you end
  up whenever the in-app updater can't serve you.
- **Heads-up before the maximum recording length** — a notification 30 seconds
  before the cap ends a running take, instead of only "Maximum recording length
  reached." once everything said after it was already lost.
- **Export transcripts** in Settings → History: an **Export…** button writes the
  listed transcripts — the search field filters them — to a plain text file,
  each with its timestamp.
- **Delete a single transcript** in Settings → History: every entry now has its
  own **Delete** button next to **Copy**, so one dictation that should not stay
  on disk no longer costs the whole history.
- **Copy last transcript** in the tray menu and the floating icon's right-click
  menu — puts the text of the most recent recording back on the clipboard
  without opening Settings → History.
- The tray status line and the floating icon's tooltip now name the configured
  hotkey ("Idle — press Ctrl+Alt+Space to record") instead of saying "the
  hotkey", and follow it when it is changed in the settings.

### Changed

- **The controls name the cancel and the re-insert hotkey.** While you dictate,
  the floating icon's hover text ends in "· Esc discards it", and **Cancel
  recording** in both menus and **Cancel** on the Home page name the key in
  their tooltip; **Copy last transcript** names the key that inserts the text
  again. Only a key that works at that moment is named.
- **Settings → Engine → Text replacements says when a line break is lost.** With
  **Simulate typing** a `<newline>` is typed as a space. The line under the
  rules now says so, and where to change it, as soon as both are set.
- **The text no longer waits for the drive.** Every recording was written to
  disk before its transcription started, which cost slower computers time and
  took seconds while the drive was busy. It is now saved during the
  transcription, and a history that is slow to write does not hold back the
  text either. Quitting waits up to five seconds for what is still being
  saved. (#558)
- **A history search shows what it found.** A long transcript found for a word
  behind its shortened opening now shows the passage around that word instead
  of the opening. **Show more** still expands it to the full text.
- **The log file says where the time goes.** Every recording logs how long it
  took from the hotkey press until it ran, split into waiting for the app,
  checking the devices, opening the microphone and showing it. Loading a model
  logs its duration, and so do Save and Apply, step by step.
- **Hotkeys read the way they are written on the keyboard.** Every hotkey field
  shows `Ctrl + Alt + Space` instead of `<ctrl>+<alt>+<space>` and takes it
  typed like that; the key picker says in one line what is missing and keeps
  its size. `config.json` keeps its spelling. (#541)
- **Lengths of time read as time.** The recording limits show "5 min" instead
  of "300 s" and take `10 min`, `90 s`, `1:30` or `1 h`. (#541)
- **Settings → Integrations lists one line per app** with its keybind and mode,
  or what is missing. **Edit** opens the fields in place, **Add app** greys out
  the apps already listed, and while muting is switched off the list steps back
  and says so. (#541)
- **Settings → History shows seven one-line transcripts at once** instead of
  two. Times read "Today 10:34" and "Yesterday 09:49", and `today` and
  `yesterday` can be searched for. (#541)
- **Missing hardware is an error only when the setup needs it.** Settings →
  Engine showed a red ✗ on a PC that never had an NVIDIA card. (#541)
- **The Home page leads to the option it names.** Its cards and quick actions
  open the page right at the field, and it lists five recent transcripts
  instead of three. (#541)
- **The tray menu is shorter.** Rarely used entries moved into **More**, an
  entry that could only be refused right now is greyed out, and an available
  update shows in the floating icon's menu as well. (#541)
- **The setup wizard shows how far along you are** ("Step 2 of 5"), keeps its
  size from page to page and ends with the hotkey to press. (#541)
- **What's new shows whole sentences** instead of cut-off ones, and the full
  changelog opens in their place. (#541)
- **The microphone test colors its verdict** like the other tests: works, too
  quiet, no signal. **Cancel** and the level bar are there only while a test
  runs. (#541)
- **A maximized settings window stays readable.** Its pages grow up to 1,000
  pixels and then keep to the middle, so a button no longer stands a screen's
  width away from the line it belongs to. (#541)
- **The full changelog takes the keyboard when it opens.** In the Home
  page's **What's new** dialog, **Show full changelog** now moves the focus
  into the release history, so the arrow keys and Page Down scroll it at once
  instead of after a Tab.
- **A failed recording's error can be reached from the keyboard.** On
  Settings → History the error message of a _Transcription failed_ row is now
  a Tab stop and selectable with the keyboard, like a transcript's text, so it
  can be copied into a search or a bug report without the mouse.
- **Recent transcripts are numbered.** In the tray's and the floating icon's
  **Recent transcripts** submenu each entry now leads with its number, newest
  first, and that digit is its access key: with the submenu open, `2` copies
  the transcript before last without arrowing down to it.
- **`F5` refreshes the History list.** Settings → History does not follow
  the history file while the window is open; `F5` now presses **Refresh** from
  anywhere on the page, search field included, and the button's tooltip names
  the key.
- **A failed update check says when it failed.** Settings → Updates now reads
  "Update check failed at 14:02: …", like the "Checked at" stamp on a
  successful check, so a failure left on screen from hours ago no longer looks
  like the current state.
- **The floating icon's menu explains its last two silent entries.** **Copy
  last transcript** and **Reset icon position** in the icon's right-click menu
  now carry tooltips, like their tray twins and the other entries there.
- **The tray's Microphone entry names the device in use.** Like **Dictation
  language**, the entry reads "Microphone: USB Headset" (or "Microphone: System
  default"), so checking the input before a call takes a glance instead of
  opening the submenu. The name comes from the settings and the last device list
  the app read; opening the menu never queries the audio system.
- **`Ctrl+F` finds a setting.** From any page of the settings window, `Ctrl+F`
  puts the caret in **Find a setting…** above the sidebar, so an option can be
  looked up without reaching for the mouse. History and Help keep the key for
  their own search.
- **The setup wizard asks before dropping your choices.** Once you have moved
  past its first page or changed the hotkey, **Cancel**, `Esc` or the close
  button ask "Leave the setup?" instead of discarding everything picked so far;
  **Keep setting up** is the default. An untouched wizard still closes at once.
- **Hiding the floating icon says how to bring it back.** **Hide floating
  icon** in the icon's own right-click menu used to make it vanish without a
  word. It now shows a notification naming the way back — Settings → Overlay,
  or **Show floating icon** in the tray menu — and a click on it opens the
  Overlay page. The entry's tooltip says the same before the click.
- **The assistant's empty connection fields show what they expect.** A
  cleared **API base URL** or **Model** field under Settings → Assistant →
  Connection showed nothing about its shape, which was only checked at Save or
  Test connection. They now hint `e.g. http://localhost:11434/v1` and
  `e.g. llama3.2`; the hint is never saved, so an empty field is still refused
  as before.
- **The update check says when it ran.** Settings → Updates kept "You're on
  the latest version." (or "3 newer releases available.") on screen for as
  long as the window stayed open, so a verdict from the morning read exactly
  like a fresh one in the afternoon. It now ends with the minute the answer
  arrived, e.g. "You're on the latest version. Checked at 14:32."
- **"Recent transcripts" leads on to the full history.** The submenu in the
  tray menu and in the floating icon's menu lists the last five transcripts,
  and the one just before them meant Settings…, then the sidebar. Both now end
  with **Open history…**, which opens Settings → History directly — also when
  the list is empty or the history file could not be read, since that page is
  where the history switch, a failed take kept for a retry and the unreadable
  file are.
- **The setup wizard's hotkey error clears once the combination is fixed.**
  After Next refused an unusable hotkey, the red line under the field kept
  naming the refused value while a working one was typed in, until Next was
  pressed again. It now follows the field: it disappears as soon as the
  combination parses and names the current value while it still does not —
  for a screen reader on the field as well. Before the first Next the field
  stays quiet, as before.
- **A screen reader reaches the rest of a cut-off Home transcript.** The
  Home page's recent rows carry the whole transcript in their tooltip, which a
  screen reader never reads; the same text is now the row's accessible
  description.
- **Find in help counts its matches.** A hit on the Help page said nothing
  about how many more there were, so learning whether a term occurs once or
  forty times meant pressing Next until "Wrapped around". The line beside the
  find field now reads "Match 2 of 5" (and "Wrapped around — match 1 of 5"),
  and a screen reader hears the same on the field.
- **The assistant's API key can be shown to check what was pasted.** The key
  field on Settings → Assistant was masked with no way to look, so a stray
  space or a key from the wrong account only surfaced as a 401 from the
  connection test. A **Show** button beside it reveals the key; it is masked
  again as soon as you leave the page.
- **History → Export… says where the file went.** A successful export used to
  be confirmed only by "Exported ✓" flashing on the button for a second. A line
  below the buttons now reads "Exported 37 transcripts to …" with the full path,
  selectable for pasting into Explorer; a failed export removes it again.
- **The version can be copied from the settings window.** The footer's version
  and the Updates page's "Installed:" value were plain text that had to be
  typed off the screen for a bug report; both can now be selected with the
  mouse and copied.
- **A cut-off transcript on the Home page can be read to the end.** The
  recent-transcripts card shows the first 160 characters of each dictation on
  one line, and the rest could only be read by copying it somewhere or opening
  the History page. Hovering the row now shows the transcript with its line
  breaks (long ones up to about 1,200 characters); a row that already shows
  everything gets no tooltip.
- **A mistyped command-line flag is now answered with the one it was meant to
  be.** `listen-to-me --verison` was refused with "unknown option" and a pointer
  to `--help`, leaving the typo to be found by eye; it now adds "Did you mean
  --version?". Case is ignored (`--VERSION`), `-v` and `/?` map to `--version`
  and `--help`, and an argument that is close to no flag gets no guess. The exit
  code stays `2`.
- **History → Export… now opens its save dialog in your Documents folder.**
  It used to open wherever the app happened to be started from — for the
  autostart entry that is typically the Windows system folder, which is not
  even writable, and for a downloaded exe the download folder. After the first
  export it opens where the previous one went, for as long as the app runs, so
  exporting a second search result to the same place no longer means walking
  there again. A folder that has since disappeared is skipped.
- **"Clear history…" now says how many transcripts it is about to delete.**
  The confirmation asked "Delete the entire transcript history?" whether that
  meant three test dictations or months of notes. It now reads, for example,
  "Delete all 37 stored transcripts?" (or "the one stored transcript"), counted
  from the history file rather than from the rows on screen. With a search term
  in the field it adds that the search only narrows the list — **Export…** and
  **Copy all** next to it take the narrowed set, but Clear deletes everything.
  A history file that cannot be read keeps the old wording, since there is no
  count to give, and clearing is still how such a file is repaired.
- **The tray's Dictation language entry now names the language in use.** The
  submenu has always ticked the live language, but checking it before a
  dictation meant opening the submenu and finding that tick among thirty-five
  entries — and a dictation in the wrong language comes back as garbage. The
  entry now reads "Dictation language: English [en]", in the same spelling as
  the list and as the notification sent when it is switched, re-read every
  time the tray menu opens so a change on the Engine page shows up there too.
  With the Parakeet backend it reads "Auto-detect", the way the Home page does,
  because that engine ignores the setting.
- **`Esc` in the History search or the Help find field now clears the term
  instead of closing the window.** It is what the key does in every browser's
  find bar and every search box, but here a text field ignores it, so it
  travelled on to the settings window — the app's main window — which took it
  as Cancel and closed, taking the page and the search you were in the middle
  of with it (or, with unsaved edits, asked whether to discard them). The
  first press now empties the field (the list shows every transcript again,
  the Help page drops its highlight), `Ctrl+Z` brings the term back, and only
  a press on an empty field still acts as Cancel, as it always did.
- **A paused hotkey is now named on the floating icon and the Home page, not
  only in the tray.** **Pause hotkey** has always switched the tray's status
  line to "Hotkey paused", but the floating icon's tooltip went on saying
  "Idle — click or press Ctrl+Alt+Space to record" and the Home page went on
  saying "Press the hotkey in any app" for as long as the pause lasted — both
  naming a key that does nothing, on the two surfaces someone with the tray
  icon switched off actually looks at. Both now say the hotkey is paused, that
  a click (or the Home page's **Start recording**) still records, and where
  the switch back is; they follow the pause the moment it is toggled, from
  either menu, and lifting it brings the old wording back unchanged.
- **A mute keybind that does not parse now says so while you are typing it.**
  Settings → Integrations stacks one row per app to mute, and its keybind was
  the third hotkey field in the window — the only one still reporting itself
  nowhere but the modal at Save. Both recording hotkeys have carried an inline
  reason under the field for a while; this one kept an unparseable combination
  without a word until Save refused it, by which point the page has usually
  been left and the box has to name which of a dozen stacked rows it means. The
  note appears under exactly the condition Save refuses on: the row is switched
  on and its keybind is there but unreadable. An empty field stays quiet — the
  **Other app…** entry adds an enabled row without a keybind on purpose — and
  so does a row that is switched off, which may be left half-configured. The
  reason is also set on the field itself, so it reaches a screen reader whose
  focus is on the Save button.
- **The system-audio hotkey field now says that empty means off, and offers
  the way back.** Settings → Audio → **System audio** is switched on by putting
  a combination in that field and off by emptying it — and empty is what it
  ships as, so the first thing a reader meets there is a blank box under a
  label promising a hotkey, which reads as something left unfilled rather than
  as a source deliberately off. The field now carries that sentence as
  placeholder text ("Empty — system audio recording is off"), visible exactly
  while it is empty, instead of only in a tooltip nobody hovers a blank field
  to find. And turning the source off again no longer means selecting the
  combination and deleting it by hand: the field has the same inline clear
  button the two search fields in this window use, shown only while there is
  something to clear.
- **"Reset to default" for the assistant system prompt asks before discarding
  an edited one.** The button sits directly above the box it overwrites, and
  the prompt is free text with no second copy anywhere — replacing it also
  drops the edit history, so Ctrl+Z did not bring it back either. It is now
  **Reset to default…** and asks whenever the prompt differs from the built-in
  one; a prompt that already is the default has nothing to lose and still
  resets on the first click.
- **Removing an app from "Mute other apps while recording" asks first.** The
  button is now **Remove…** and names the app and its keybind before the row
  goes — every other destructive button in the settings window (Clear history…,
  Delete…, Reset to factory settings…) already confirmed, and this one dropped
  a fully configured entry on a single click with no undo. The keybind is
  normally looked up in the other app's own settings, so re-adding a row
  removed by accident was not free. A row still blank from "Other app…" has
  nothing to lose and is removed at once.
- **The floating icon's right-click menu now follows the app state**, the way
  the tray menu always has: the first entry says whether it will start or stop
  the recording instead of the ambiguous "Start / stop recording", and "Cancel
  recording" is only offered while a take is actually running — clicking it
  while idle did nothing at all, which reads as a broken entry.
- **Clicking the tray icon opens the app window** instead of starting a
  recording. A single click does it as well as a double click. Recording is
  what the hotkey is for — it fires from the field the text should land in,
  while reaching for the tray has already moved the focus away — and a stray
  click that silently started a take was the worse of the two failure modes.
  The tray menu's **Start recording** is unchanged.
- **"Ignore SSL certificate errors" now covers updates too.** The option
  previously applied to the model downloads and the assistant only, so behind
  the very corporate proxy it exists for, the update check kept failing. It now
  covers every connection the app makes. Updates are the risky part of that —
  they replace the program file — so the download still has to come over HTTPS
  from a GitHub host and match the release's size and SHA256, every unverified
  request is logged, and the install dialog says the download is not
  authenticated before it starts. The option remains off by default.
- Documentation and repository housekeeping in preparation for the public
  release (English-only main README with a separate German quick-start,
  contributor guide, hardened `.gitignore`).

### Fixed

- **A screen reader hears the stars, the cost and the note of the selected cloud
  model** without opening the list. They are drawn beside its name.
- **A screen reader hears where a cloud engine sends your recordings,** on the
  field for the API key, and that they travel unencrypted or unchecked when they
  do. It stood only in a line below the other fields.
- **Screen readers hear the lines under the two live text boxes:** why "Type
  while you speak" is greyed out or would stay off, and what the live transcript
  preview sends to a cloud engine.
- **The "Icon size" dropdown has a name for a screen reader on Windows.** It was
  read out as a dropdown with a value only.
- **"Test connection" of a cloud engine keeps the keyboard where it was.** The
  button is greyed out while it asks the provider, and the focus then stayed on
  the button behind it. It comes back now, and a screen reader hears the answer
  on it, or on the field that is still empty. With a cloud engine on both cards
  of Settings → Engine, **Show** and **Test connection** say whose they are.
- **Ignore SSL certificate errors reaches every model download.** Behind a proxy
  with its own certificate the download could still fail with the option on,
  because Hugging Face's fast download client checks certificates whatever the
  app says. With the option on, models now come over a plain HTTPS download.
  (#331)
- **Two downloads at once no longer take turns on the floating icon.** With an
  update loading while a recording waited for its model, the percentage jumped
  between the two. The icon and the tray now stay with the one they show until
  it is over.
- **A click on the taskbar right before a paste no longer costs the text**
  (Windows). The app looked which window is in front a moment too early; it now
  looks again right before `Ctrl+V` and otherwise leaves the text on the
  clipboard, with a message.
- **The key picker refuses AltGr.** It took AltGr+F8 for `Ctrl + Alt + F8`, a
  hotkey that pressing AltGr+F8 then never set off. It now says so and points to
  the left Alt key.
- **A dropdown too narrow for its entry ends in “…”.** The closed one cut the
  text off in the middle of a letter, for example a long microphone name.
- **Close, Apply and Save stay above the taskbar on a low screen.** The settings
  window forgot its title bar when it made itself fit, so the bottom row was cut
  off, for example with 1920×1080 at 150 %. (#574)
- **The microphone in the floating icon is drawn straight.** Its holder ran
  slanted to the foot. (#573)
- **A long Japanese or Chinese transcript no longer shrinks to its first word**
  in the history, on the Home page and in the transcript bubble. The preview
  ended at the last space, and such a text may have only one, near its start.
  (#576)
- **A push-to-talk hotkey of modifiers alone no longer records your
  shortcuts.** With `Ctrl+Alt` in hold mode, every `Ctrl+Alt+X` started a
  recording, and its text was inserted wherever the cursor was. Another key
  within three seconds now cancels that recording; a later one does not, so a
  long dictation is safe. (#300)
- **A paste behind the lock screen or a Windows prompt is no longer reported as
  inserted.** Windows takes no keys then. The text stays on the clipboard
  instead of the old content coming back, and a message says so, as "Simulate
  typing" already did.
- **The text no longer disappears in an open menu.** With `Ctrl+Alt+Space` in
  hold mode, letting go of `Ctrl` first can open the menu of the window in
  front on Windows, and the text was pasted into that. An open menu now counts
  like the taskbar: the text goes to the clipboard, with a message.
- **A hotkey with `Alt` stops a recording again while an app is muted with a
  `Shift` key** (Linux). A push-to-mute keybind such as `Shift+F8` left only the
  icon and the tray menu to stop it.
- **Messages in the settings window show what you typed as you typed it.** A
  keybind such as `<b>` was missing from the message that refused it.
- **The stop sound no longer waits for a microphone that is slow to close.** It
  came up to a second after the recording had stopped. (#558)
- **The text no longer waits for a microphone that is slow to close.** Windows
  sometimes takes seconds to let go of the device after a recording, and the
  finished transcript came that much later. After one second the app now goes
  on with what it recorded and lets the device close in the background. A
  recording started before that is through is refused with a message. System
  audio recorded through WASAPI, and a microphone picked under WASAPI,
  DirectSound or WDM-KS, are still waited for. (#556)
- **"Don't insert this transcript" no longer promises the history while it is
  switched off.** The text is gone then, so the entry of both icon menus reads
  **Discard this transcript**, the Home page's button **Discard**, and both say
  that nothing is kept.
- **No insertion is announced for a file or a kept recording.** While one is
  transcribed, the Home page said the text goes into the window in front, and
  it and both icon menus offered "Don't insert". It now says where the
  transcript goes, and the entry is gone, as there is nothing to hold back.
- **"Filled in: …" under the fallback engine goes away** once it is applied or
  another backend, model or device is picked, as the line of "Auto-configure
  for this PC" does.
- **Screen readers hear three notes that only stood next to a field:** what an
  app needs for its mute keybind to work, that a system audio recording would
  be refused, and what a change of the backend did to the model.
- **The app no longer hangs when a recording ends, before the text is
  inserted.** An open History page measured every transcript again, half a
  second with 300 of them. Once Settings had been open, every kept recording's
  file was read again several times per dictation. And the app waited for the
  microphone to close. (#543)
- **Check boxes and radio buttons are visible in dark mode.** Their outline was
  almost as dark as the card behind it. Box, tick and dot now stand out in both
  color schemes, and menus and sliders follow the app's colors. (#541)
- **Settings → Engine no longer cuts off long status lines**, and at the
  smallest window size no page is cut off at the right edge any more. (#541)
- **The keyboard no longer gets stuck in the settings' text boxes.** Tab leaves
  them like any other field, and Enter in an app's row under Integrations
  finishes that row instead of saving and closing the window. (#541)
- **Settings opens whatever number `config.json` holds.** One edited by hand to
  more than about two billion, such as an endless recording length, kept the
  window from opening; the field now shows its highest value. (#541)
- **The assistant sends a transcript only to the server you entered.** One that
  redirects to another host or port is refused, and the notification names the
  address. A token in the path or query of the base URL and a password from
  `~/.netrc` no longer appear in the log file or in notifications; the password
  of a model mirror no longer appears in the console.
- **Without a microphone the message says so**, and where to pick one, instead
  of `Error querying device -1`.
- **Live-typed text is not lost when the keyboard fails at the end of a take.**
  The rest goes to the clipboard, instead of “Transcription failed”.
- **A relative model folder written into `config.json` is ignored.** It created
  the folder wherever the app was started from; the default folder is used, and
  a model stored in the other one is downloaded again.
- **Linux: “Unload model” gives the memory back**, about 800 MB more with
  Parakeet.
- **Linux: a logout during a take lets go of the push-to-mute keys.**
- **Parakeet stays on the CPU for the session once the graphics card failed**
  while the model was loading, as the notification says, and the status line
  names it. When the fallback engine fails, the message names its own device
  field.
- **Installing an update no longer cuts off a recording.** A finished manual
  download waits until the take is transcribed, or until a test or model
  download in Settings is over, says so on the Updates page and can still be
  cancelled. (#534)
- **An unreadable settings file costs no data.** The app removed the autostart
  entry, purged recordings and trimmed the history by the default values; now
  all of them stay, also after the next change you save. Automatic updates are
  off then, in case the file said so. A `config.json` saved with a byte order
  mark is read normally. (#534)
- **Audio devices that come and go are noticed while the app runs.** An
  unplugged microphone no longer makes every recording fail: the system default
  records until it is back, then the picked one is used again, and **Refresh**
  finds newly plugged devices. The pick is stored by its name
  (`input_device_name`, `system_audio.device_name`), so another device that
  takes its place in the list is no longer recorded instead. On Windows this
  also covers **System default** and the microphone tests. A microphone picked
  in an older version is named once, so you notice if it is the wrong one.
  (#534)
- **A device picked under "Other input devices" is really used** for system
  audio, as long as its name still matches. (#534)
- **The setup wizard keeps the microphone you picked** when you press
  **Refresh**, also one that is unplugged at the moment, closes when you quit
  the app from the tray, and stays in front when the app is started a second
  time — Settings opened behind it could overwrite its choices. (#534)
- **Two hotkeys where one contains the other no longer fire both.** With
  Ctrl+Alt+Space and Ctrl+Alt+Shift+Space only the larger one counts. (#534)
- **A mute keybind that contains the recording hotkey no longer starts and
  stops recordings in a loop** — Settings refuses it where that would happen,
  and push-to-mute keybinds with a modifier are released at once, so the text no
  longer arrives a second late. (#534)
- **Changing the hotkey while you hold it** no longer leaves the recording
  running; the new one takes over once the old one is released. (#534)
- **The tray and the floating icon name the right way to stop**: the click while
  the hotkey is paused, the key to release in hold mode. (#534)
- **"Stop & insert" on the Home page is now "Stop & transcribe".** The text used
  to disappear into the app's own window; it now goes to the clipboard with a
  notification, or into the window you change to while it is transcribed. (#534)
- **A model download server that never answers no longer blocks the app** in
  "transcribing" forever, also where the network lets huggingface.co through but
  not its storage servers; the recording is kept and can be transcribed again.
  A slow proxy gets 20 seconds to answer, or more through
  `HF_HUB_DOWNLOAD_TIMEOUT`. (#534)
- **Precision float16 or int8_float16 no longer makes every dictation fail on
  the CPU**; the CPU's automatic precision is used instead. (#534)
- **Parakeet completes an interrupted download** and a change of precision in a
  custom model folder instead of asking you to delete the folder, and the
  percentage shown meanwhile is right. (#534)
- **A model folder entered as `~/…` is the one in your home folder**; a path
  that is not a full one is refused with a message, before a download as well.
  **Open folder** follows `~` and variables in `HF_HOME` and `HF_HUB_CACHE`.
  (#534)
- **Fallback engine:** dictating words from your custom vocabulary is no longer
  dropped as a recognition error, Home, Engine page and tray name the engine
  that is really running, the switch also frees the model a test in Settings had
  loaded, and an NPU that cannot be used is reported with the right setting.
  (#534)
- **Dictating the same sentence twice keeps both transcripts.** (#534)
- **The app says so when a transcript could not be stored**, instead of claiming
  it is in the history or copying an older one with "Copy last transcript",
  which works again once "Transcribe again" has stored it. (#534)
- **Deleting a transcript or clearing the history deletes the recordings only
  when the history file could be written**, and deleting further down the list
  no longer jumps back to the top. (#534)
- **"Transcribe again" with the history off keeps the recording** until it
  expires and says that the text is on the clipboard. (#534)
- **A new recording shows up as "Transcribing…"** on an open History page. (#534)
- **A lower "Transcripts to keep" applies at once**, not only with the next
  dictation. (#534)
- **A text that could not be inserted is no longer looked for in vain**: the
  message names the history only when the text is there, else what became of it.
  (#534)
- **A replacement rule that deletes the whole transcript is reported** instead
  of ending in silence or inserting a lone full stop. (#534)
- **The assistant no longer inserts a reasoning model's `<think>` block**, and
  its failure message no longer promises an insertion that does not happen.
  (#534)
- **API keys, passwords in the assistant's base URL and the credentials of a
  model mirror or proxy stay out of notifications, the History page and the log
  file.** Log files written before this version may still hold them. (#534)
- **Ctrl+F and F5 on the History page, and Ctrl+F and F3 on the Help page, work
  right after changing to the page.** (#534)
- **Changing the dictation language in the tray** no longer makes an open
  Settings window ask about unsaved changes. (#534)
- **The release history says "latest 100"** also when the page is reopened.
  (#534)
- **The recording hotkey no longer presses the focused button of the app's own
  window.** Ending a dictation with Ctrl+Alt+Space could also hit **Don't
  insert** and lose the text, and **Test hotkey** could start over or change the
  option that had the focus. (#534)
- **In hold mode the recording ends as soon as any key of the hotkey is
  released**, also when Ctrl or Alt comes up before the last key. (#534)
- **Quitting while a model downloads really ends the app.** It could not be
  started again, and an update could not finish, until the download was
  complete. A model download that was cut off no longer leaves its partial file
  on the disk, and the next one shows the right percentage. (#534)
- **Settings → Engine and Settings → Assistant no longer keep a processor core
  busy** while they are open. (#534)
- **Windows: a recording started or stopped in the tray menu puts its text into
  the window you came from.** It used to vanish without a word; with the
  taskbar or the desktop in front the text now goes to the clipboard with a
  message. (#534)
- **Windows: "Simulate typing" and live typing write what was recognized.**
  With Caps Lock on everything came out in capitals, and on layouts where
  accents such as ^ or ' wait for the next key they swallowed a space or merged
  with the next letter. (#534)
- **Windows: starting the app a second time brings its window to the front**,
  and a minimized Settings window is restored whichever way you open it. (#534)
- **Windows: system audio on "Automatic" records the output Windows plays
  through**, also after you switch it while the app runs. (#534)
- **Windows: "Start with the system" also works in a Windows profile** in which
  no program has registered itself for autostart yet. (#534)
- **Deleting a History entry keeps your place.** After **Delete…** on a
  transcript or a kept recording, the keyboard focus moves to the entry that
  took its place instead of jumping back above the list.
- **Screen readers hear why automatic updates are off or paused.** The note
  under **Install updates automatically** is now read with the checkbox.
- **No more blank gaps under the notes in Settings.** A wrapping note in a
  settings card reserved several empty lines below it — most visibly between
  **Install updates automatically** and **Include pre-releases** on the
  Updates page, also on Engine, Audio and Assistant. The release history on
  the Updates page now keeps a usable height and fills the rest of the page
  instead of shrinking to a few rows. (#514)
- **A failed automatic update download is not fetched again on every start.**
  After a network cut or timeout the version waits four hours, then longer
  after each further failure (at most a day), and only the first failure
  shows a notification.
- **The quit question promises a kept recording only when there is one.** It
  said the take stays in History whenever the history was on, also when its
  recording could not be saved.
- **The Updates page note follows "Ignore SSL certificate errors" at once**,
  without saving and reopening the window first.
- **The History page stays quick with many no-speech recordings.** They are
  limited like transcripts; failed and unfinished ones are always listed.
- **The assistant timeout holds for a reply that trickles in.** An endpoint
  that sent its answer a few bytes at a time kept the app in "transcribing"
  far beyond the configured timeout; the raw transcript is now inserted once
  the timeout is over.
- **Hiding the floating icon survives an open settings window.** Save or Apply
  in a window that was already open brought the icon back.
- **"Copy last transcript" no longer copies an older one.** With the history
  off, the newest dictation is not stored; the entry now says so instead of
  handing over the last stored transcript.
- **Deleting a word with a replacement rule leaves no double space.**
- **An assistant prompt saved empty shows the built-in prompt it falls back
  to**, instead of an empty field while the prompt is in force.
- **A history row with a damaged timestamp can be deleted.**
- **Docs: system audio on Linux** needs an ALSA alias for the monitor source
  ([Recording system audio](docs/guide/system-audio.md)); it does not work out
  of the box as the guide said.

- **Auto-configure no longer switches live typing off.** With live typing
  ticked it stays on faster-whisper, the only engine that can type while you
  speak, instead of picking Parakeet or OpenVINO.
- **Hybrid laptop CPUs are no longer overrated.** An efficiency core now counts
  half, so a 2P+8E chip gets `small` instead of the turbo it could not run in
  real time.
- **A screen reader announces the Home cards as buttons.** The three
  at-a-glance cards (engine & model, language, microphone) were announced as a
  frame with nothing to press. They are now reported as buttons whose press
  opens the matching Settings page; they look and work as before.
- **A modifier-only toggle hotkey no longer fires on every shortcut that
  shares its modifiers.** With `Ctrl+Alt` or `Ctrl+Win` as the hotkey in
  toggle mode, a take started or stopped as soon as the modifiers went down, so
  every `Ctrl+Alt+X` or `Ctrl+Win+←` shortcut toggled a recording unnoticed and
  pasted its transcript at the next press. Such a combination now fires when it
  is released, and only if no other key went down while it was held. Hold mode
  is unchanged.
- **A failing assistant now says what to do.** The Assistant page's "Test
  connection" has translated transport failures into one actionable sentence
  for a while, but the notification after a real dictation still printed the
  raw `requests` transport chain ("HTTPSConnectionPool(host='localhost',
  port=11434): Max retries exceeded … NewConnectionError(…)") — a stack-trace
  fragment in the one place the user is not sitting in the settings window
  looking for it. Both paths now use the same wording, and the message still
  says the raw transcript was inserted.
- A `config.json` with a wrong-typed value (a quoted number, a string where a
  number belongs, `null` where a value belongs) no longer reaches the code that
  uses it: plausible hand-edits are repaired, anything else falls back to that
  one option's default instead of failing during startup.
- **A successful paste no longer leaves the transcript on the clipboard when
  there was no text to restore.** With "Restore the previous clipboard content"
  on and the clipboard copy at its default `on_failure`, the dictated text
  stayed behind whenever the clipboard had held something that cannot be read
  back as text — an image, a file list, or nothing at all — while the very same
  settings cleared it again when the previous content happened to be text.
  `on_failure` keeps the transcript only when it could not be inserted, so a
  paste that went out now scrubs it either way, and says so in the log.
