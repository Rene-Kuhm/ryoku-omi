#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/ryoku-omi"
WHISPER_DIR="$DATA_DIR/models/whisper"
KOKORO_DIR="$DATA_DIR/models/kokoro"
WHISPER_MODEL="${OMI_WHISPER_MODEL:-small}"

mkdir -p "$WHISPER_DIR" "$KOKORO_DIR"

echo "==> Downloading Kokoro-82M ONNX v1.0 model and voices..."
curl -fL -C - -o "$KOKORO_DIR/kokoro-v1.0.onnx" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
curl -fL -C - -o "$KOKORO_DIR/voices-v1.0.bin" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"

echo "==> Pre-warming Faster-Whisper model ($WHISPER_MODEL, int8)..."
cd "$ROOT_DIR/daemon"
uv run python -c "
from faster_whisper import WhisperModel
WhisperModel('$WHISPER_MODEL', device='cpu', compute_type='int8', cpu_threads=12, download_root='$WHISPER_DIR')
print('Whisper model ready at $WHISPER_DIR')
"

echo "==> Models ready:"
ls -lh "$KOKORO_DIR"
