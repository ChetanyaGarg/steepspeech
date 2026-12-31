# SteepSpeech

> A minimalist, obsidian-glass, local **Wispr Flow–style** voice dictation studio & floating pill HUD for Linux (Wayland/GNOME), powered by [`tinyasr`](https://github.com/dkaraush/tinyasr). (telegram voice to text model)
>
> **100% on-device. Zero cloud. Zero API keys. Fully vibe coded.** ✨

---

## ⚡ Vibe-Coded Disclaimer

This entire project — the native C wrapper, background daemon, real-time RMS audio metering, synthesized sound cues, Cairo ambient-aura UI, compact pill mode, searchable 73-language picker, and this README — was **fully vibe coded** in one iterative AI pair-programming session. It works smoothly on GNOME Wayland with `tinyasr`, and PRs / forks / experiments are warmly welcome!

---

## ✨ Features

- **Obsidian Glass UI + Reactive Ambient Aura**
  - Frameless, RGBA-rounded dark card with a hairline specular border and a soft Cairo radial glow that breathes with your voice and shifts hue by state (ice-blue idle → crimson listening → amber refining → mint flash on copy).
- **Two Seamless Modes** (`⤡` / `⤢` or `Ctrl+M`)
  - **Studio Mode** (`580×345`): spacious dictation canvas with **live word-by-word locking** (committed words crisp alabaster white; in-progress streaming words softly dimmed & italic) plus live `words · WPM · duration` stats.
  - **Compact Floating Pill Mode** (`410×64`): unobtrusive always-on-top capsule with glowing status dot, live waveform, single-line preview, expand button, and Record/Stop pill.
- **Live Cairo Waveform & Audio Chimes**
  - Real-time microphone RMS levels drive smooth capsule bars while you speak.
  - Subtle, click-free synthesized chimes on start, stop, and completion (toggleable in Settings).
- **73 Languages by Full Name** (`Ctrl+K`)
  - Searchable popover with full human-readable language names (e.g., *English*, *Hindi*, *Japanese*, *French*, *German*, *Arabic*, *Spanish*, *Marathi*, *Tamil*, *Ukrainian*, …).
  - Separates **Ready** models (instant hot-reload in RAM) from **Available to Enable** (one click unpacks `.tzf.gz` and loads it automatically — no terminal needed).
- **Built-In Settings Popover (`⚙`)** — zero JSON editing
  - Accuracy selector (`Fast` / `Balanced` / `Max` beam width)
  - Auto-copy to clipboard toggle
  - Auto-paste into focused app toggle (supports `wtype`, `ydotool`, or `xdotool`)
  - Sound cues & desktop notifications toggles
  - One-click **Enable Global Hotkey** (`Super+Shift+Space` on GNOME)
- **File Transcription (`File`)**
  - Transcribe `.mp3`, `.wav`, `.m4a`, `.ogg`, `.flac`, `.opus`, `.webm`, `.mp4`, or `.mkv` directly via `ffmpeg` + `tinyasr` full-context mode.
- **Searchable History (`History` / `Ctrl+H`)**
  - Filter by text or language name, view word counts and timestamps, and one-click **Load**, **Copy**, or **Clear all**.

---

## 🛠️ Tech Stack — Everything It Uses

| Layer | Technology | Role |
|---|---|---|
| **ASR Engine** | [`tinyasr`](https://github.com/dkaraush/tinyasr) (Apache-2.0) | Quantized INT4 Zipformer multilingual speech recognition (~30–48 MB/model) |
| **VAD** | [Silero VAD](https://github.com/snakers4/silero-vad) (MIT) | Voice activity detection (`silero_vad.onnx`) |
| **Formatting** | `tinypar` (bundled with `tinyasr`) | Automatic paragraph & line-break formatting (`tinypar.tpar`) |
| **Native Wrapper** | C (`engine/steepspeech_engine.c`) + `gcc` | Links against `libtinyasr.a`, keeps models warm in RAM, speaks line-delimited JSON over a Unix socket |
| **Daemon & CLI** | Python 3 (stdlib only) | Persistent engine lifecycle, hot model reload, RMS metering, clipboard, notifications, history, `ffmpeg` piping |
| **Desktop UI** | GTK 3 + PyGObject (`gi`) + Cairo | Frameless obsidian glass window, ambient aura, live waveform, popovers, dual Studio/Pill modes |
| **Audio Capture** | `pw-record` (PipeWire) / `parecord` / `arecord` | Streams 16 kHz mono `s16le` PCM with low latency |
| **Audio Chimes** | Pure Python `wave` + `math` + `pw-play` / `paplay` / `aplay` | Zero-asset synthesized start/stop/done chimes |
| **Media Decoding** | `ffmpeg` | Decodes any audio/video file to 16 kHz mono `s16le` PCM |
| **Clipboard & Paste** | `wl-copy` (Wayland) / `xclip` / `xsel`, optional `wtype` / `ydotool` / `xdotool` | Instant clipboard copy and optional hands-free auto-typing |
| **Notifications & Hotkey** | `notify-send` + GNOME `gsettings` | Desktop status notifications and global custom keybinding |

> **Zero `pip` dependencies!** Everything runs on Python's standard library and standard Linux system packages.

---

## 🏗️ Architecture

```
┌──────────────────┐   Unix socket   ┌──────────────────┐   Unix socket   ┌────────────────────┐
│  SteepSpeech GUI │ ◄─────────────► │   Python Daemon  │ ◄─────────────► │ steepspeech-engine │
│  (GTK3 + Cairo)  │   live events   │  (app/daemon.py) │  PCM / JSON     │  (C + libtinyasr.a)│
└──────────────────┘   & controls    └────────┬─────────┘                 └────────────────────┘
                                              │
                              ┌───────────────┼───────────────┐
                              ▼               ▼               ▼
                          pw-record        wl-copy       notify-send
                         (16 kHz PCM)    (clipboard)   (notifications)
```

---

## 📦 Quick Start (Beginner-Friendly)

> **Important:** Speech models are **not** bundled inside this repository (all 73 languages together are ~1.5+ GB). They come directly from [`tinyasr`](https://github.com/dkaraush/tinyasr) when you clone it below. SteepSpeech automatically finds them and lets you enable any language with one click inside the app.

### 1. Install system packages (Debian / Ubuntu)

```bash
sudo apt install git gcc make python3 python3-gi gir1.2-gtk-3.0 python3-cairo \
    pipewire-bin wl-clipboard ffmpeg libnotify-bin
```

If you don't have Rust (`cargo`) installed yet:

```bash
curl --proto '=https' --tlsv1.2 -sSf https://sh.rustup.rs | sh
source "$HOME/.cargo/env"
```

*(Optional for hands-free auto-typing on Wayland: `sudo apt install wtype` or `ydotool`.)*

### 2. Clone & build `tinyasr` and `steepspeech` side-by-side

```bash
# Put both folders in the same directory (SteepSpeech auto-detects ../tinyasr)
git clone https://github.com/dkaraush/tinyasr.git
cd tinyasr
cargo build --release --features c-api
cd ..

git clone https://github.com/ChetanyaGarg/steepspeech.git
cd steepspeech
./install.sh
```

`install.sh` automatically:
1. Compiles `bin/steepspeech-engine` against `../tinyasr/target/release/libtinyasr.a`.
2. Decompresses `silero_vad.onnx`, `tinypar.tpar`, and the starter model `en-es-it-pt.tzf` (English, Spanish, Italian, Portuguese).
3. Symlinks `~/.local/bin/steepspeech` → `./steepspeech`.
4. Adds **SteepSpeech** (with icon) to your GNOME application menu.
5. Verifies the engine loads cleanly.

*(If your `tinyasr` folder is somewhere else, run `TINYASR_DIR=/path/to/tinyasr ./install.sh`.)*

### 3. Launch SteepSpeech

Search **SteepSpeech** in your GNOME app menu, or run:

```bash
~/.local/bin/steepspeech gui
```

### Usage

```bash
# Open the floating dictation studio (auto-starts the background daemon)
steepspeech gui

# Toggle dictation on/off (ideal for a global hotkey)
steepspeech toggle

# Install GNOME global keyboard shortcut (default: Super+Shift+Space)
steepspeech install-shortcut
# or custom:
steepspeech install-shortcut "<Ctrl><Alt>d"

# Check or switch language from the CLI
steepspeech lang
steepspeech lang hi

# Transcribe any audio/video file
steepspeech transcribe recording.mp3 --lang en --copy
steepspeech transcribe recording.wav --json

# Daemon controls & history
steepspeech status
steepspeech history
steepspeech quit
```

---

## ⌨️ In-App Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+R` | Start / stop recording |
| `Ctrl+K` | Open searchable language picker (73 languages) |
| `Ctrl+H` | Open searchable history popover |
| `Ctrl+M` | Toggle Compact Pill ↔ Studio mode |
| `Ctrl+Shift+C` | Copy transcript to clipboard |
| `Esc` | Stop recording |

---

## ⚙️ Configuration

Stored at `~/.config/steepspeech/config.json` (also editable directly from the in-app **⚙ Settings** popover):

```json
{
  "models_dir": "/home/chetanya/test/telegram/tinyasr/models",
  "vad_path": "/home/chetanya/test/telegram/tinyasr/models/silero_vad.onnx",
  "para_path": "/home/chetanya/test/telegram/tinyasr/models/tinypar.tpar",
  "language": "en",
  "threads": 4,
  "beam": 4,
  "auto_copy": true,
  "auto_paste": false,
  "sound_cues": true,
  "notifications": true,
  "compact_mode": false,
  "shortcut": "<Super><Shift>space",
  "audio_backend": "auto"
}
```

---

## 📄 License & Attribution

- **SteepSpeech**: [MIT License](LICENSE)
- **tinyasr**: [Apache License 2.0](https://github.com/dkaraush/tinyasr)
- **Silero VAD**: [MIT License](https://github.com/snakers4/silero-vad)
