#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TINYASR_MODELS="/home/chetanya/test/telegram/tinyasr/models"

echo "==> Building steepspeech-engine..."
make -C "$SCRIPT_DIR"

chmod +x "$SCRIPT_DIR/steepspeech"

if [[ -f "$TINYASR_MODELS/tinypar.tpar.gz" && ! -f "$TINYASR_MODELS/tinypar.tpar" ]]; then
    echo "==> Decompressing tinypar.tpar (automatic paragraph formatting)..."
    gzip -dk "$TINYASR_MODELS/tinypar.tpar.gz"
fi

mkdir -p "$HOME/.local/bin"
ln -sf "$SCRIPT_DIR/steepspeech" "$HOME/.local/bin/steepspeech"
echo "==> Symlinked ~/.local/bin/steepspeech -> $SCRIPT_DIR/steepspeech"

echo "==> Verifying engine..."
"$SCRIPT_DIR/bin/steepspeech-engine" \
    --model "$TINYASR_MODELS/en-es-it-pt.tzf" \
    --vad "$TINYASR_MODELS/silero_vad.onnx" \
    --list-langs

echo ""
echo "SteepSpeech is ready!"
echo "  Run floating HUD:         steepspeech gui"
echo "  Toggle dictation:         steepspeech toggle"
echo "  Install GNOME hotkey:     steepspeech install-shortcut"
echo "  Transcribe a file:        steepspeech transcribe audio.mp3"
echo "  Check available langs:    steepspeech lang"
