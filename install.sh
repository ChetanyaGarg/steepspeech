#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

if [[ -n "${TINYASR_DIR:-}" ]]; then
    TINYASR_ROOT="$TINYASR_DIR"
elif [[ -d "$SCRIPT_DIR/../tinyasr" ]]; then
    TINYASR_ROOT="$(cd "$SCRIPT_DIR/../tinyasr" && pwd)"
else
    TINYASR_ROOT="/home/chetanya/test/telegram/tinyasr"
fi

TINYASR_MODELS="$TINYASR_ROOT/models"

if [[ ! -f "$TINYASR_ROOT/target/release/libtinyasr.a" ]]; then
    echo "Error: libtinyasr.a not found at $TINYASR_ROOT/target/release/libtinyasr.a" >&2
    echo "Build tinyasr first:" >&2
    echo "  cd \"$TINYASR_ROOT\" && cargo build --release --features c-api" >&2
    exit 1
fi

echo "==> Building steepspeech-engine (using $TINYASR_ROOT)..."
make -C "$SCRIPT_DIR" TINYASR_DIR="$TINYASR_ROOT"

chmod +x "$SCRIPT_DIR/steepspeech"

if [[ -f "$TINYASR_MODELS/tinypar.tpar.gz" && ! -f "$TINYASR_MODELS/tinypar.tpar" ]]; then
    echo "==> Decompressing tinypar.tpar (automatic paragraph formatting)..."
    gzip -dk "$TINYASR_MODELS/tinypar.tpar.gz"
fi

if [[ -f "$TINYASR_MODELS/silero_vad.onnx.gz" && ! -f "$TINYASR_MODELS/silero_vad.onnx" ]]; then
    echo "==> Decompressing silero_vad.onnx (voice activity detection)..."
    gzip -dk "$TINYASR_MODELS/silero_vad.onnx.gz"
fi

if [[ -f "$TINYASR_MODELS/en-es-it-pt.tzf.gz" && ! -f "$TINYASR_MODELS/en-es-it-pt.tzf" ]]; then
    echo "==> Decompressing starter model en-es-it-pt.tzf (English, Spanish, Italian, Portuguese)..."
    gzip -dk "$TINYASR_MODELS/en-es-it-pt.tzf.gz"
fi

mkdir -p "$HOME/.local/bin"
ln -sf "$SCRIPT_DIR/steepspeech" "$HOME/.local/bin/steepspeech"
echo "==> Symlinked ~/.local/bin/steepspeech -> $SCRIPT_DIR/steepspeech"

# Install GNOME desktop entry so SteepSpeech appears in the app menu
APP_DIR="$HOME/.local/share/applications"
mkdir -p "$APP_DIR"
cat > "$APP_DIR/steepspeech.desktop" <<EOF
[Desktop Entry]
Name=SteepSpeech
Comment=Local dictation powered by tinyasr
Exec=$HOME/.local/bin/steepspeech gui
Icon=$SCRIPT_DIR/app/steepspeech.svg
Terminal=false
Type=Application
Categories=Utility;AudioVideo;Audio;
Keywords=voice;dictation;speech;asr;whisper;tinyasr;
StartupNotify=true
EOF
update-desktop-database "$APP_DIR" 2>/dev/null || true
echo "==> Installed desktop launcher at $APP_DIR/steepspeech.desktop"

echo "==> Verifying engine..."
if [[ -f "$TINYASR_MODELS/en-es-it-pt.tzf" && -f "$TINYASR_MODELS/silero_vad.onnx" ]]; then
    "$SCRIPT_DIR/bin/steepspeech-engine" \
        --model "$TINYASR_MODELS/en-es-it-pt.tzf" \
        --vad "$TINYASR_MODELS/silero_vad.onnx" \
        --list-langs
fi

echo ""
echo "SteepSpeech is ready!"
echo "  Run floating HUD:         ~/.local/bin/steepspeech gui"
echo "  Toggle dictation:         ~/.local/bin/steepspeech toggle"
echo "  Install GNOME hotkey:     ~/.local/bin/steepspeech install-shortcut"
echo "  Transcribe a file:        ~/.local/bin/steepspeech transcribe audio.mp3"
echo "  Check available langs:    ~/.local/bin/steepspeech lang"
