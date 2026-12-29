"""In-app Help / Troubleshooting content.

Kept deliberately Qt-free and as plain structured data so it stays easy to
extend, can be rendered anywhere (the Settings → Help ``QTextBrowser``, an
exported HTML file, tests) and imports without pulling in PySide6.

Add a topic by appending a dict with ``id``, ``category``, ``title``, and
``body`` to :data:`HELP_TOPICS`; ``help_html()`` builds the grouped table of
contents, category headings, and anchors automatically.
"""

from __future__ import annotations

import html

from . import APP_NAME, REPO_URL

HELP_CATEGORIES: tuple[str, ...] = (
    "Quick Reference",
    "Engines & Hardware",
    "Features",
    "Troubleshooting",
)

# Each topic: a short anchor ``id``, a ``category`` from HELP_CATEGORIES, a
# ``title`` and an HTML ``body`` (a subset of HTML that Qt's rich-text engine
# renders: headings, paragraphs, lists, <b>/<code>, links).
HELP_TOPICS: list[dict] = [
    # ------------------------------------------------------- Quick Reference
    {
        "id": "recording-modes",
        "category": "Quick Reference",
        "title": "Push-to-talk vs Toggle & recording controls",
        "body": """
<p>Dictate from any application using the global hotkey (default
<code>Ctrl+Alt+Space</code>), the floating status icon, the tray menu, or the
<b>Home</b> page.</p>
<ul>
<li><b>Toggle mode (default):</b> press once to start recording, press again to
stop and insert the text. Modifier-only chords (such as <code>Ctrl+Alt</code>)
fire on release only if no other key was pressed while held.</li>
<li><b>Hold (push-to-talk) mode:</b> keep the hotkey held while speaking and
release to transcribe. A quick tap shorter than 0.3&nbsp;s is ignored. With a
modifier-only chord, another key within three seconds (<code>Ctrl+Alt+X</code>)
cancels the recording: it was a shortcut.</li>
<li><b>Cancel hotkey</b> (<b>Settings → General</b>, empty = off): press it in
any application to discard a running dictation. That application gets the key as
well.</li>
<li><b>Stop after silence</b> (<b>Settings → Audio</b>, toggle mode only):
automatically finishes a microphone dictation once you pause for the configured
number of seconds.</li>
<li><b>Maximum recording length:</b> a notification warns 30&nbsp;seconds before
the cap ends a take &mdash; click that notification to extend the recording
without a gap (up to one hour total).</li>
<li><b>Long transcriptions:</b> while transcribing, choose
<b>Don&rsquo;t insert this transcript</b> in the tray or floating icon menu to
keep the finished text in <b>Settings → History</b> instead of pasting it into
whatever window you switched to. With the history off the text is not kept, and
the entry reads <b>Discard this transcript</b>.</li>
<li><b>Pause hotkey:</b> temporarily suspend the global hotkey from the tray or
floating icon menu while gaming or using remote desktop (resets on restart).</li>
</ul>
""",
    },
    {
        "id": "shortcuts",
        "category": "Quick Reference",
        "title": "Keyboard shortcuts & log files",
        "body": """
<p><b>Settings window shortcuts</b></p>
<ul>
<li><code>Ctrl+S</code> &mdash; Apply all changes from any field without closing
the window.</li>
<li><code>Ctrl+Tab</code> / <code>Ctrl+Shift+Tab</code> (or
<code>Ctrl+PgDown</code> / <code>Ctrl+PgUp</code>) &mdash; Step through settings
pages.</li>
<li><code>Ctrl+F</code> &mdash; Jump to <b>Find a setting…</b> above the sidebar
(on <b>History</b> and <b>Help</b>, searches that page instead).</li>
<li><code>F3</code> / <code>Shift+F3</code> &mdash; Next / previous match on the
<b>Help</b> page from anywhere in the document.</li>
<li><code>F5</code> &mdash; Refresh the <b>History</b> list.</li>
<li><code>Esc</code> &mdash; Clears the search field on <b>History</b> or
<b>Help</b> first; pressing <code>Esc</code> again closes the window.</li>
<li><code>1</code>&ndash;<code>5</code> &mdash; With the tray or floating icon
<b>Recent transcripts</b> submenu open, copies that numbered transcript directly.</li>
<li><b>Tray and floating icon menu:</b> the underlined letter of an entry chooses
it, the same letter in both menus.</li>
</ul>
<p><b>Logs &amp; configuration files</b></p>
<ul>
<li><b>Tray menu → More → Open log file</b> opens <code>listen-to-me.log</code>
directly (the file named in error notifications).</li>
<li><b>Tray menu → More → Open config folder</b> opens the directory holding
<code>config.json</code>, <code>history.json</code>, and the rotating log files.</li>
<li><b>Clickable notifications:</b> clicking a notification that names a page
(e.g. <i>Settings → Audio</i>, <i>Settings → History</i>) or the log file opens
that destination directly.</li>
</ul>
""",
    },
    # ---------------------------------------------------- Engines & Hardware
    {
        "id": "autoconfig",
        "category": "Engines & Hardware",
        "title": "Pick the best engine for this PC (Auto-configure)",
        "body": """
<p>Not sure which backend, model or device to choose? <b>Settings → Engine →
Auto-configure for this PC</b> (in the <b>Detected hardware</b>
box) picks the most accurate setup that still runs well on your
computer, for the <b>spoken language</b> selected on that page.</p>
<ul>
<li>It prefers an NVIDIA graphics card, then the fast <a href="#parakeet">Parakeet</a>
engine (when installed and compatible with your language), then an Intel Arc
graphics card through <a href="#intel">OpenVINO</a>, and otherwise the processor
&mdash; with a smaller model on a weaker one.</li>
<li><b>Optimize for</b> beside the button keeps the recommendation on one device
class: <b>CPU</b> (the processor, even with a graphics card present), <b>GPU</b>
(NVIDIA via CUDA first, else Intel graphics via OpenVINO), or <b>NPU</b> (Intel
NPU via OpenVINO, starting with <code>small</code>). <b>Auto (recommended)</b>
uses the full order above.</li>
<li><b>Focus</b> weighs accuracy against speed: <b>Balanced (recommended)</b>
is the default; <b>Quality</b> picks a more accurate model (Whisper
<code>large-v3</code> on NVIDIA GPU, Fluid Speech Pro on Parakeet, turbo on a
fast CPU &mdash; German keeps its fine-tunes); <b>Speed</b> chooses a lighter
Whisper model on the CPU.</li>
<li>With <a href="#live-typing">live typing</a> ticked, Auto-configure stays on
faster-whisper, the only engine that can type while you speak.</li>
<li>A GPU or NPU that no installed engine can use is greyed out, with the
reason in its tooltip.</li>
<li><b>Use these settings</b> only fills in the fields: nothing is saved until
you press <b>Apply</b> or <b>Save</b>, and your spoken language is never changed.</li>
</ul>
""",
    },
    {
        "id": "cloud",
        "category": "Engines & Hardware",
        "title": "Transcribe with a cloud engine (OpenAI, Google Gemini, LiteLLM)",
        "body": """
<p>Speech is recognized on this PC unless you select a cloud engine under
<b>Settings → Engine → Backend</b>. Each recording then goes to that provider,
together with the spoken language and your initial prompt, and the provider bills
your key. The line under the model names the server.</p>
<ul>
<li><b>API key:</b> create one on
<a href="https://platform.openai.com/api-keys">platform.openai.com</a> or
<a href="https://aistudio.google.com/apikey">aistudio.google.com</a>. A ChatGPT
or Gemini subscription is not an API key. For LiteLLM, enter the address of the
proxy and its key.</li>
<li><b>Test connection</b> asks for the provider's models. It sends no recording
and costs nothing.</li>
<li><b>Model:</b> the list shows what can transcribe, best rated first. The stars
come from a benchmark that is mostly English, the $ signs from the price per hour.</li>
<li><b>Live text while you speak:</b> a model with a full stream shows every word as
you say it. The others show a phrase at a time, about five seconds or longer, up to a
clear pause. It costs no more than without, unless you have the whole recording sent
again at the end. The recording is sent while you speak, also one you cancel.</li>
<li><b>Not available:</b> <a href="#live-typing">live typing</a> at the cursor.</li>
<li>The <a href="#vram-fallback">fallback engine</a> keeps you dictating while the
provider cannot be reached.</li>
</ul>
""",
    },
    {
        "id": "vram-fallback",
        "category": "Engines & Hardware",
        "title": "Keep dictating when the engine cannot be used (fallback engine)",
        "body": """
<p>With <b>Settings → Engine → Fallback engine</b> on, a second engine takes over
while the main one cannot be used, and the app returns by itself.</p>
<p><b>A <a href="#cloud">cloud engine</a></b> is left when the provider does not
answer in time, is at its limit or refuses the key. The recording that ran into
it is transcribed with the fallback engine right away. The app then asks the
provider every minute (<b>Try again every</b>) whether it answers again;
<b>Try now</b> asks at once.</p>
<p><b>An engine on this PC</b> is left while the graphics memory is full. A game,
a local AI model or a render job can fill the graphics card's memory (VRAM), and
the transcription model on that card then loads slowly or not at all.</p>
<ul>
<li>While the option is on, the app reads the VRAM usage of the NVIDIA graphics
card every few seconds (<b>Check every</b>).</li>
<li>At or above <b>Graphics memory at</b> (70&nbsp;% by default) it transcribes with the
<b>fallback engine</b> &mdash; an Intel NPU or the processor &mdash; and unloads
the main model, so its memory goes to the program that needs it.</li>
<li>The threshold counts the whole card, this app's own model included. The app
returns to the main engine once the memory has stayed free enough to hold that
model again, so it never flips back and forth.</li>
<li>A recording that is running is never interrupted; the switch happens while
the app is idle, and a notification says which engine is active.</li>
<li><b>Recommend a fallback for this PC</b> fills in the NPU when the PC has one
and <a href="#intel">OpenVINO</a> can use it, otherwise the processor. An NPU
that does not work is replaced by the processor for the session, with a
notification.</li>
<li>The line under the settings shows the current reading. Without an NVIDIA
card or driver the memory cannot be read: the line says so and the main engine
stays active.</li>
</ul>
""",
    },
    {
        "id": "cuda",
        "category": "Engines & Hardware",
        "title": "Transcription failed: cublas64_12.dll not found (GPU / CUDA errors)",
        "body": f"""
<p><b>What it means.</b> <code>cublas64_12.dll</code> is an NVIDIA <b>CUDA&nbsp;12</b>
library (cuBLAS). {APP_NAME} tried to transcribe on your <b>GPU</b>, but the CUDA
runtime library needed for that is not installed on your system. The portable
build does not ship it, so loading or running the model on the GPU fails.</p>

<p>{APP_NAME} <b>falls back to the CPU automatically</b> when CUDA libraries are
missing, so transcription keeps working &mdash; you will see a one-time notice
that it switched to CPU for the session. The steps below are only needed if you
want to make CPU the permanent choice, or to run on the GPU on purpose.</p>

<p><b>Quick fix &mdash; works on any PC.</b> Open <b>Settings → Engine →
Advanced → Device</b> and set it to <b>CPU</b>. No CUDA required. It is a bit slower but reliable; for
the small models the difference is minor.</p>

<p><b>The recording that failed is not lost.</b> While the history is on, its
audio is kept for the days set under <b>Keep recordings for</b>: once the device
is fixed, press <b>Retry</b> on its row in <b>Settings → History</b> to
transcribe it again.</p>

<p><b>Use the GPU (NVIDIA graphics cards only).</b> For <b>faster-whisper</b>,
you need a recent NVIDIA driver plus <b>cuBLAS&nbsp;12 only</b> &mdash; cuDNN is
<b>not required</b> since CTranslate2&nbsp;4.6.3 (the wheel pip resolves today).
Either install the CUDA&nbsp;12 Toolkit, or place the cuBLAS&nbsp;12 DLLs next to
<code>ListenToMe-*.exe</code> or on your <code>PATH</code>. Only an older,
pinned CTranslate2 (&lt;&nbsp;4.6.3) in a source install still needs cuDNN&nbsp;9.</p>

<p><b>Download links</b></p>
<ul>
<li>NVIDIA drivers &mdash; <a href="https://www.nvidia.com/Download/index.aspx">nvidia.com/Download</a></li>
<li>CUDA Toolkit 12.x &mdash; <a href="https://developer.nvidia.com/cuda-downloads">developer.nvidia.com/cuda-downloads</a></li>
<li>Advanced &mdash; the DLL also ships in the PyPI wheel
<a href="https://pypi.org/project/nvidia-cublas-cu12/">nvidia-cublas-cu12</a>
(cuDNN, only for CTranslate2 &lt; 4.6.3:
<a href="https://developer.nvidia.com/cudnn">developer.nvidia.com/cudnn</a> or
<a href="https://pypi.org/project/nvidia-cudnn-cu12/">nvidia-cudnn-cu12</a>)</li>
<li>faster-whisper GPU requirements &mdash;
<a href="https://github.com/SYSTRAN/faster-whisper#gpu">github.com/SYSTRAN/faster-whisper</a></li>
</ul>

<p><b>No NVIDIA GPU?</b> CUDA cannot run without one &mdash; use
<b>Device = CPU</b>, try the <a href="#parakeet">Parakeet</a> backend on CPU, or
switch to the <a href="#intel">OpenVINO</a> backend for Intel GPUs/NPUs. AMD
graphics are not supported for acceleration yet.</p>
""",
    },
    {
        "id": "intel",
        "category": "Engines & Hardware",
        "title": "Use an Intel GPU or NPU (OpenVINO backend)",
        "body": f"""
<p>{APP_NAME} can transcribe on Intel hardware &mdash; the integrated GPU of
most Intel CPUs, Arc graphics cards, and the NPU (&ldquo;AI&nbsp;Boost&rdquo; in
Core&nbsp;Ultra processors) &mdash; through the <b>OpenVINO</b> backend.</p>
<ul>
<li>Open <b>Settings → Engine → Backend</b> and select
<b>OpenVINO — Intel GPU / NPU / CPU</b>. <b>Intel device = auto</b> prefers the
GPU, then the NPU, then the CPU.</li>
<li>The model is downloaded again for this backend (pre-converted
<code>OpenVINO/whisper-&hellip;-ov</code> models from Hugging Face) &mdash; a
one-time setup per model and precision (<code>int8</code> / <code>fp16</code> /
<code>int4</code>). Compiled GPU/NPU models are cached locally so later starts
are fast.</li>
<li>GPU/NPU acceleration needs a current Intel graphics /
<a href="https://www.intel.com/content/www/us/en/download/794734/intel-npu-driver-windows.html">NPU driver</a>.
If the device cannot run the model, {APP_NAME} falls back to the CPU for the
session and shows a one-time notice.</li>
<li>Running from source, install the extra first:
<code>pip install -e ".[openvino]"</code> (or <code>pip install openvino-genai</code>).
The portable Windows build ships it already.</li>
<li><b>Not available on OpenVINO:</b> the <code>distil-&hellip;.en</code> presets,
<code>distil-large-v3.5</code>, and the German turbo preset
(<code>jimmymeister/whisper-large-v3-turbo-german-ct2</code>) &mdash; they are
hidden while OpenVINO is selected and swapped to the closest supported model.
The <b>VAD silence filter</b>, <b>beam size</b>, <b>CPU threads</b>, and
<a href="#live-typing">live typing</a> also do not apply to OpenVINO.</li>
</ul>
""",
    },
    {
        "id": "parakeet",
        "category": "Engines & Hardware",
        "title": "Maximum speed with the Parakeet backend",
        "body": """
<p>Set <b>Settings → Engine → Backend = Parakeet</b> to run NVIDIA&rsquo;s
<b>Parakeet TDT</b> via ONNX Runtime &mdash; a fast local engine with built-in
punctuation and capitalization that transcribes many times faster than Whisper,
even on a CPU.</p>
<ul>
<li><b><code>parakeet-tdt-0.6b-v3</code> (default):</b> 25 European languages
(including English and German), auto-detected (~640&nbsp;MB at <code>int8</code>,
~2.4&nbsp;GB at <code>fp32</code>).</li>
<li><b><code>parakeet-primeline-de</code>:</b> primeline&rsquo;s German
fine-tune &mdash; lower German error rates at the same speed, <b>German only</b>
(~640&nbsp;MB at <code>int8</code>).</li>
<li><b><code>fluid-speech-pro</code>:</b> FluidVoice&rsquo;s multilingual
fine-tune &mdash; higher accuracy across all 25 languages, about half as fast as
<code>v3</code> on a CPU (~800&nbsp;MB at <code>int8</code>, ~2.7&nbsp;GB at
<code>fp32</code>).</li>
<li><b>Automatic language detection:</b> the Whisper model preset, language
dropdown, initial prompt, beam size, VAD filter, and <a href="#live-typing">live
typing</a> do not apply to Parakeet and are hidden or greyed out while it is selected.</li>
<li><b>Hardware:</b> runs on NVIDIA GPUs (CUDA) or any CPU via ONNX Runtime;
<code>int8</code> is recommended on CPU, <code>fp32</code> on GPU. The portable
Windows build ships it already; from source install
<code>pip install -e ".[parakeet]"</code> (for CUDA from source, swap
<code>onnxruntime</code> for <code>onnxruntime-gpu</code>).</li>
</ul>
""",
    },
    {
        "id": "models",
        "category": "Engines & Hardware",
        "title": "First recording is slow / where are the models stored",
        "body": f"""
<p>Speech models for <b>faster-whisper</b>, <b>OpenVINO</b>, and <b>Parakeet</b>
are downloaded from Hugging Face <b>on first use</b> (a one-time setup per
backend and model) and loaded from the local cache on every later run.</p>
<ul>
<li><b>Pre-download ahead of time:</b> use <b>Settings → Engine → Download /
load model</b> to fetch the selected model before your first dictation. Progress
is shown inline (with a <b>Cancel</b> button) and mirrored on the floating icon
and tray tooltip.</li>
<li><b>Model storage folder:</b> view or change the location under
<b>Settings → Engine → Model folder</b> (a full path, or
<code>~/…</code> for one in your home folder). When left empty, {APP_NAME}
uses the standard Hugging Face cache (honouring <code>HF_HOME</code> and
<code>HF_HUB_CACHE</code> if set in your environment).</li>
<li><b>Custom models:</b> choose <b>Custom model id…</b> in the Whisper model
dropdown to load any CTranslate2 Whisper repository from Hugging Face.</li>
<li><b>Speed tips:</b> smaller Whisper models (<code>tiny</code>,
<code>base</code>, <code>small</code>) or the <a href="#parakeet">Parakeet</a>
backend are fast on CPU; <code>medium</code> and <code>large-v3</code> work best
on a GPU. Setting your spoken language explicitly (instead of Auto-detect)
improves both accuracy and speed on Whisper backends.</li>
</ul>
""",
    },
    # -------------------------------------------------------------- Features
    {
        "id": "system-audio",
        "category": "Features",
        "title": "Recording system audio (calls, meetings, videos)",
        "body": """
<p>A second global hotkey records what your computer <i>plays</i> &mdash; calls,
meetings, videos, or voice messages &mdash; and transcribes it with the
same engine. Configure it under <b>Settings → Audio → System audio</b> (empty
hotkey = off, though <b>Record system audio</b> stays available in the tray and
floating icon menus). If one of the two hotkeys contains the other, the larger
combination wins. Press its extra key first: a combination that is already
complete starts its own recording at once.</p>
<ul>
<li><b>Windows (portable .exe):</b> works out of the box for every output device
(including USB headsets) &mdash; the release ships PortAudio with WASAPI
loopback, showing each output as <code>… [Loopback]</code>. <b>Automatic</b>
records the one that is the Windows default when the recording starts.</li>
<li><b>Windows (from source):</b> enable <i>Stereo Mix</i> in Windows Sound
Control Panel (Recording tab → right-click → <b>Show Disabled Devices</b>) or
use a virtual cable such as <a href="https://vb-audio.com/Cable/">VB-CABLE</a>.</li>
<li><b>Linux:</b> works out of the box via PulseAudio / PipeWire
<code>Monitor of …</code> sources. <b>macOS:</b> install a virtual output such
as <a href="https://existential.audio/blackhole/">BlackHole</a>.</li>
<li><b>Cursor vs clipboard:</b> untick <b>Insert the transcript at the cursor</b>
under System audio to copy finished meeting transcripts to the clipboard instead
of pasting them into whichever window is focused when transcription finishes.</li>
<li><b>Separate defaults:</b> system audio has its own 15-minute default length
cap (900&nbsp;s) and its own <a href="#assistant">Assistant profile</a>. If no
loopback device is available and you picked no other input device by hand, the
take is refused rather than silently recording your microphone.</li>
<li><b>Fallback lever:</b> if the bundled PortAudio ever causes audio issues on
Windows, set <code>"bundled_portaudio": false</code> under
<code>system_audio</code> in <code>config.json</code> and restart to fall back
to the wheel&rsquo;s PortAudio (disables WASAPI loopback).</li>
</ul>
""",
    },
    {
        "id": "live-typing",
        "category": "Features",
        "title": "Live typing while you speak (experimental)",
        "body": """
<p>Enable <b>Settings → General → Type while you speak (live)</b> to type stable
parts of your dictation into the focused field while you are still speaking, with
the remainder inserted as soon as you stop.</p>
<ul>
<li><b>Append-only plain text:</b> never sends Backspace, Enter, or Tab, and
pauses automatically while <code>Ctrl</code>, <code>Alt</code>,
<code>Shift</code>, or <code>Win</code> is held (Windows) so stray shortcuts
cannot trigger.</li>
<li><b>Requirements:</b> requires the <b>faster-whisper</b> backend (not
available on OpenVINO or Parakeet). In <b>hold</b> mode, use a modifier-free
hotkey such as <code>F9</code> so holding the key does not block typing. The same
goes for the keybind of an app set to <b>Push-to-mute</b>.</li>
<li><b>Assistant note:</b> live typing skips Assistant post-processing because
text has already been typed at the cursor.</li>
</ul>
""",
    },
    {
        "id": "assistant",
        "category": "Features",
        "title": "Assistant (LLM) cleanup & connection setup",
        "body": f"""
<p>The optional Assistant sends finished transcripts to an OpenAI-compatible
<code>/chat/completions</code> endpoint (such as local
<a href="https://ollama.com">Ollama</a>, LM&nbsp;Studio, llama.cpp, OpenWebUI,
or a hosted API) to clean up punctuation, formatting, or meeting notes. It is
off by default.</p>
<ul>
<li><b>Shared connection, two independent profiles:</b> configure the API base
URL (default <code>http://localhost:11434/v1</code>), model, API key,
and, behind <b>Advanced</b>, temperature and <b>request timeout</b> (default
120&nbsp;s) once under <b>Settings → Assistant → Connection</b>. Then enable and
customize <b>Microphone dictation</b> and <b>System audio</b> independently &mdash; each
has its own switch and, behind <b>Instructions</b>, an editable system prompt
(with <b>Reset to default…</b>), and <b>System audio</b> also accepts an optional <b>model override</b>.</li>
<li><b>Verify before dictating:</b> pick a profile next to <b>Test connection</b>
to send a sample sentence and inspect the reply. <b>Cancel</b> appears while a
test runs and stops it at any time.</li>
<li><b>From the tray:</b> <b>Tray menu → Assistant post-processing</b> turns the
<b>Microphone dictation</b> profile on or off; when the assistant rewrote the
newest transcript, <b>Copy last transcript without the assistant</b> copies the
words as they were recognized — on the floating icon's menu too.</li>
<li><b>API key visibility:</b> click <b>Show</b> beside the key field to verify
what you pasted; it masks itself again as soon as you leave the page.</li>
<li><b>Ollama quick check:</b> install Ollama, pull your model (e.g.
<code>ollama pull llama3.2</code>), and ensure the Ollama service is running.</li>
<li><b>Safe fallback:</b> if the request times out or fails, {APP_NAME} inserts
the raw transcript and shows an actionable notification &mdash; your dictation
is never lost.</li>
</ul>
""",
    },
    {
        "id": "replacements",
        "category": "Features",
        "title": "Text replacements & silent-take filter",
        "body": f"""
<p>Two built-in post-processing guards under <b>Settings → Engine</b> keep
finished transcripts clean without needing an LLM.</p>
<ul>
<li><b>Text replacements:</b> enter one <code>heard =&gt; written</code> rule
per line. Matching is case-insensitive on whole words and inserts the right-hand
side verbatim. An inline status line below the box reports how many rules are
active and flags any ignored line (for example, a typo using <code>-&gt;</code>).
An empty right-hand side deletes the word; when that leaves nothing of a
transcript, nothing is inserted and a notification says so.
You can also highlight a misheard word in <b>Settings → History</b>, right-click
it, and choose <b>Add a text replacement for &ldquo;…&rdquo;</b>.</li>
<li><b>Silent takes (invented phrases):</b> Whisper models can hallucinate
closing phrases (&ldquo;Thank you.&rdquo;, &ldquo;Vielen Dank.&rdquo;, subtitle
credits) when given silence. {APP_NAME} checks the recording&rsquo;s audio level
first &mdash; a listed phrase is dropped <b>only</b> when the take itself was
silent or too quiet. Real speech is never filtered, so a dictated &ldquo;Thank
you.&rdquo; always lands at the cursor. Toggle the filter or edit its
<b>Phrases</b> under <b>Settings → Engine → Silent takes</b>.</li>
</ul>
""",
    },
    {
        "id": "mute-apps",
        "category": "Features",
        "title": "Mute other apps while recording",
        "body": """
<p>Under <b>Settings → Integrations</b>, enable <b>Mute other apps while
recording</b> so voice calls do not transmit your dictation while you speak.</p>
<ul>
<li><b>Ready-made presets:</b> Discord, Zoom, Slack, Microsoft Teams and OBS
Studio. Tick the ones you want; <b>Edit</b> opens an app&rsquo;s keybind and
mode. <b>Add app</b> adds any other app with a global mute keybind.</li>
<li><b>Push-to-mute (hold) vs Toggle mute:</b> match the mode to the target
app&rsquo;s keybind. <i>Push-to-mute</i> is stateless and self-correcting;
<i>Toggle mute</i> taps the key at start and stop.</li>
<li><b>Global keybind caveats:</b> Discord&rsquo;s <code>Ctrl+Shift+M</code>
works out of the box; Zoom and Slack require enabling global shortcuts in their
own settings; Microsoft Teams has no global mute keybind (try Windows&nbsp;11
<code>Win+Alt+K</code>).</li>
</ul>
""",
    },
    {
        "id": "overlay",
        "category": "Features",
        "title": "Floating status icon & cursor preview",
        "body": """
<p>The floating status icon shows live recording levels, transcribing status,
and how far a model or update download is. Click to start/stop, or right-click
for quick actions.</p>
<ul>
<li><b>Style:</b> choose Standard, Classic, Modern or Fancy under
<b>Settings → Overlay → Icon style</b>. Point at one to see it record.</li>
<li><b>Shape:</b> under <b>Icon shape</b>, <b>One line</b> and <b>Two lines</b>
make the icon three times as wide and show the text in it, without a bubble
beside it: the finished one after a recording, and the words while you speak
with <b>Live transcript preview while recording</b> on. How fast it runs, and
whether it is shown there at all or in the bubble instead, is set under <b>Icon
text</b>.</li>
<li><b>Size &amp; placement:</b> choose small (48&nbsp;px), normal (64&nbsp;px),
or large (96&nbsp;px) under <b>Settings → Overlay → Icon size</b>. The icon
remembers which monitor you dragged it to, and an always-on-top watchdog brings
it back if Windows hides it behind another window.</li>
<li><b>Lost the icon?</b> Choose <b>Reset floating icon position</b> from
<b>Tray menu → More</b> or the icon&rsquo;s right-click menu, or reset it on the
Overlay page.</li>
<li><b>Transcript bubble at the mouse pointer:</b> set <b>Settings → Overlay →
Show the transcript at</b> to <b>The mouse pointer</b> so the post-take flash and
experimental live preview follow your cursor across monitors. This works even
with the floating icon switched off, and clicks pass straight through the bubble.</li>
</ul>
""",
    },
    {
        "id": "history",
        "category": "Features",
        "title": "Transcript history, search & kept recordings",
        "body": """
<p>Every finished transcript is stored locally in <b>Settings → History</b>,
and with it the audio of the take, for the days set under <b>Keep recordings
for</b> (1&ndash;7, one by default) &mdash; then it is deleted automatically.
Turning the history off stores neither. These options are at the top of the
page, folded under <b>History settings</b>.</p>
<ul>
<li><b>Fast search (<code>Ctrl+F</code>):</b> search by words, exact
<code>"quoted phrases"</code>, exclusions (<code>-meeting</code>), or date/time
stamps (<code>2026-09-05</code>, <code>14:</code>, <code>yesterday</code>). Press <code>Esc</code> to
clear and <code>F5</code> to refresh. A long transcript shows the passage that
was found.</li>
<li><b>Copy &amp; export:</b> copy individual entries, <b>Copy all</b> matching
rows to the clipboard, or <b>Export…</b> them to a plain text file. The tray and
floating icon menus also include <b>Copy last transcript</b> and <b>Recent
transcripts</b> (last 5, numbered <code>1</code>&ndash;<code>5</code>).</li>
<li><b>Retention:</b> cap the number of entries with <b>Transcripts to keep</b>
or set <b>Delete transcripts after</b> a number of days (default <i>Never</i>).
Applying a lower limit deletes what is past it at once.</li>
<li><b>Play &amp; transcribe again:</b> a transcript whose recording is still
kept has <b>Play</b> and <b>Transcribe again</b> on its row &mdash; the new
transcript replaces the old one, or goes to the clipboard while the history is
off. The recording stays until it expires either way. Deleting the transcript
deletes its recording too.</li>
<li><b>Failed takes recovery:</b> a take whose transcription failed (it is tried
once more automatically, unless <b>Retry a failed transcription once
automatically</b> is off), found no speech, or was cut short by quitting the
app gets a row of its own &mdash; fix the engine or device and press
<b>Retry</b> there without re-recording.</li>
</ul>
""",
    },
    # ------------------------------------------------------- Troubleshooting
    {
        "id": "hotkey",
        "category": "Troubleshooting",
        "title": "The hotkey doesn't start recording",
        "body": f"""
<p>Another application may already use the same combination, or the global
listener could not grab it.</p>
<ul>
<li><b>Test or change it:</b> open <b>Settings → General → Global hotkey</b>,
click <b>Test hotkey</b> to verify the combination arrives, or click
<b>Change…</b> to pick another chord. Typing it works too, for example
<code>Ctrl + Alt + Space</code>.</li>
<li><b>Check if paused:</b> make sure <b>Pause hotkey</b> is not ticked in the
tray or floating icon menu.</li>
<li><b>Hold (push-to-talk) mode:</b> if a key release is missed, stop recording
via the floating icon, the tray <b>Stop recording</b> entry, or wait for the
maximum recording length.</li>
<li><b>Linux:</b> global hotkeys need an X11 session (Wayland restricts global
key grabbing). <b>macOS:</b> grant {APP_NAME} the <b>Accessibility</b> permission.</li>
<li>Confirm the app is running &mdash; its icon sits in the system tray.</li>
</ul>
""",
    },
    {
        "id": "insert",
        "category": "Troubleshooting",
        "title": "The transcribed text isn't inserted",
        "body": """
<p>The text is inserted into whatever field currently has focus, using the
method set in <b>Settings → General → Insert text by</b>.</p>
<ul>
<li>Click into the target field first so it has the cursor, then record.</li>
<li><b>Recorded from the Home page?</b> While this app itself is in front, there is
no field to insert into: the text goes to the clipboard and a notification says
so. Change to the target window while it is transcribed, or press
<b>Ctrl+V</b> there. The same happens while the Windows taskbar or desktop has
the focus.</li>
<li>Some apps block programmatic paste. Switch <b>Insert text by</b> from
<b>Paste via clipboard</b> to <b>Simulate typing</b>.</li>
<li><b>Spacing &amp; punctuation helpers:</b> under the same section you can
enable <b>Add a space after each transcript</b> (for sentence-by-sentence
dictation) or <b>Leave out the final period</b> (for chat boxes and search bars).</li>
<li><b>Linux:</b> clipboard paste needs <code>xclip</code> or <code>xsel</code>
installed.</li>
<li><b>Nothing is lost:</b> a transcript that could not be inserted is placed on
the clipboard so <b>Ctrl+V</b> recovers it. Configure when that happens under
<b>Settings → General → Copy the transcript to the clipboard</b> (only on
failure, always, or never). With <i>never</i> it is only in <b>Settings →
History</b>, and nowhere at all when the history is off too.</li>
<li>If no field had focus, set the option above to <b>Always</b> so every
transcript stays on the clipboard with a &ldquo;Copied to the clipboard: …&rdquo;
notification. While the history is on, every transcript is also kept under
<b>Settings → History</b>.</li>
</ul>
""",
    },
    {
        "id": "mic-diagnostics",
        "category": "Troubleshooting",
        "title": "Microphone & no-speech diagnostics",
        "body": """
<p>When a recording produces no text, {app} inspects the captured audio to tell
hardware problems apart from unrecognized speech.</p>
<ul>
<li><b>Dead microphone warning while speaking:</b> if a microphone take delivers
pure digital silence for its first 3&nbsp;seconds (wrong device, hardware mute
switch, or revoked permission), a notification alerts you while you are still
recording.</li>
<li><b>Test microphone (3&nbsp;s):</b> open <b>Settings → Audio → Test
microphone</b> to see a live level bar and an immediate verdict (<i>works</i>,
<i>too quiet</i>, or <i>no signal</i>).</li>
<li><b>Unplugged USB headset:</b> if your configured microphone disappears,
{app} records from the system default while it is gone and notifies you
rather than failing with an audio error. It stays selected and is used again once
it is plugged in. If a notification names a microphone that is not yours, select
yours again under <b>Settings → Audio</b>.</li>
<li><b>Quick switch:</b> change the active microphone directly from the
<b>Tray menu → Microphone</b> submenu without opening Settings.</li>
</ul>
""".replace("{app}", APP_NAME),
    },
    {
        "id": "autostart",
        "category": "Troubleshooting",
        "title": "The app doesn't start with Windows (or you just can't see it)",
        "body": f"""
<p><b>Start with the system</b> (<b>Settings → General → Startup</b>) registers
{APP_NAME} with your user account&rsquo;s autostart. The status line right below
the checkbox shows what the system actually has on file &mdash; if it says
<b>Registered with Windows: &hellip;</b>, the entry is in place.</p>

<p><b>Windows can switch the entry off.</b> Task Manager
(<code>Ctrl+Shift+Esc</code>) &rarr; <b>Startup apps</b> lists it as
<b>Disabled</b> then, and re-registering alone does not change that. Set it to
<b>Enabled</b> there, or press <b>Save</b> in {APP_NAME}&rsquo;s settings once
with the checkbox ticked to switch it back on. (The same toggle lives in
<b>Windows Settings → Apps → Startup</b>.)</p>

<p><b>It may be running and just invisible.</b> Windows&nbsp;11 hides new tray
icons in the overflow (<b>^</b>) next to the clock: open it and drag the
{APP_NAME} icon onto the taskbar to pin it. With
<b>Start minimized to the system tray</b> ticked, no window opens at logon by
design &mdash; clicking the tray icon brings the window back, and launching the
app a second time always focuses the running instance.</p>

<p><b>Running from a source checkout?</b> Autostart requires the package to be
installed in the environment (<code>pip install -e .</code>), because the system
starts the command without your <code>PYTHONPATH</code>.</p>

<p><b>Moved or replaced the program file?</b> Start {APP_NAME} once from the new
location and it automatically updates the registered autostart path.</p>

<p><b>Check the log:</b> open <b>Tray menu → More → Open log file</b> (or click any
&ldquo;see the log file&rdquo; notification) to inspect
<code>listen-to-me.log</code> directly &mdash; every launch writes a startup
line there.</p>
""",
    },
    {
        "id": "ssl",
        "category": "Troubleshooting",
        "title": "SSL certificate errors behind a corporate proxy",
        "body": f"""
<p>Corporate proxies often intercept HTTPS traffic with their own
(self-signed) certificate. {APP_NAME} does not trust it, so the model
download, the update check, the assistant and a cloud engine fail with errors like
<code>CERTIFICATE_VERIFY_FAILED</code> or <code>SSLError</code>.</p>
<ul>
<li>Enable <b>Settings → General → Ignore SSL certificate errors (corporate
proxy)</b>. It disables TLS certificate verification for all of
{APP_NAME}&rsquo;s connections (model downloads from Hugging Face, the GitHub
update check, the assistant API, the cloud engines) and takes effect immediately &mdash; no
restart needed.</li>
<li><b>Security note:</b> connections stay encrypted but are no longer
authenticated &mdash; a man-in-the-middle would not be detected. Only enable
this inside a network you trust, and leave it off otherwise.</li>
<li><b>This includes updates</b>, which replace {APP_NAME}&rsquo;s own program
file: with the option on, the downloaded exe is no longer proven to come from
GitHub. It must still arrive over HTTPS from a GitHub host and match the
release&rsquo;s size and SHA256 &mdash; but those come from the same response as
the download link, so they prove the file arrived intact, not that it is
genuine. The install dialog says so before the download starts; if you would
rather not take that trade, leave the option off and download releases
manually.</li>
</ul>
""",
    },
    {
        "id": "factory-reset",
        "category": "Troubleshooting",
        "title": "Start over: reset to factory settings",
        "body": f"""
<p>When a setting has been changed past the point of remembering what it was,
<b>Settings &rarr; General &rarr; Reset</b> puts all of them back to the values
{APP_NAME} shipped with and reopens the guided setup from the first launch.</p>
<ul>
<li>You are asked to confirm first &mdash; nothing happens until you do.</li>
<li>Hotkey, model, backend, microphone, floating icon, assistant and the app
integrations all go back to their defaults, and <b>autostart is switched
off</b>.</li>
<li><b>Kept:</b> the newest 200 transcripts of your history (the default for
<b>Transcripts to keep</b>) and every speech model already downloaded &mdash;
the setup does not download anything again.</li>
<li>Cancelling the wizard still leaves the defaults in place; the reset itself
cannot be undone.</li>
</ul>
""",
    },
]


def _ordered_categories() -> list[str]:
    """Return known categories in canonical order plus any extra topic categories."""
    seen: list[str] = list(HELP_CATEGORIES)
    for topic in HELP_TOPICS:
        category = topic.get("category", "General")
        if category not in seen:
            seen.append(category)
    return seen


def help_topic_choices() -> list[tuple[str, str]]:
    """Return ``[(topic_id, "Category: Title"), ...]`` for topic-jump dropdowns."""
    return [
        (topic["id"], f'{topic.get("category", "General")}: {topic["title"]}')
        for topic in HELP_TOPICS
    ]


def help_html() -> str:
    """Assemble the full Help document as a single HTML string.

    Starts with a short lead paragraph and a category-grouped table of contents,
    followed by every topic under its category heading and anchor. Suitable for
    ``QTextBrowser.setHtml`` (with ``setOpenExternalLinks(True)`` the external
    links open in the default browser and the in-page anchors scroll).
    """
    grouped: dict[str, list[dict]] = {}
    for topic in HELP_TOPICS:
        grouped.setdefault(topic.get("category", "General"), []).append(topic)

    categories = [cat for cat in _ordered_categories() if grouped.get(cat)]

    parts: list[str] = [
        '<a name="top"></a>',
        f"<p>Quick reference, feature guides, and troubleshooting for {APP_NAME}. "
        "External links open in your web browser.</p>",
        "<p><b>Jump to</b></p>",
    ]
    for category in categories:
        safe_cat = html.escape(category, quote=True)
        parts.append(f"<p><b>{safe_cat}</b></p>")
        parts.append("<ul>")
        for topic in grouped[category]:
            safe_title = html.escape(topic["title"], quote=True)
            parts.append(f'<li><a href="#{topic["id"]}">{safe_title}</a></li>')
        parts.append("</ul>")

    for category in categories:
        safe_cat = html.escape(category, quote=True)
        parts.append("<hr>")
        parts.append(f"<h2>{safe_cat}</h2>")
        for topic in grouped[category]:
            safe_title = html.escape(topic["title"], quote=True)
            parts.append(
                f'<h3><a name="{topic["id"]}"></a>'
                f"<small>[{safe_cat}]</small> {safe_title}</h3>"
            )
            parts.append(topic["body"].strip())
            parts.append('<p><small><a href="#top">Back to top</a></small></p>')

    parts.append("<hr>")
    parts.append(
        f'<p>Still stuck? Visit the <a href="{REPO_URL}">project page</a> or '
        f'<a href="{REPO_URL}/issues">open an issue</a>.</p>'
    )
    return "\n".join(parts)
