#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/ryoku-omi"
PIPER_DIR="$DATA_DIR/models/piper"
WHISPER_DIR="$DATA_DIR/models/whisper"
VOICE="${OMI_PIPER_VOICE:-es_MX-ald-medium}"
WHISPER_MODEL="${OMI_WHISPER_MODEL:-small}"

mkdir -p "$PIPER_DIR" "$WHISPER_DIR"

echo "==> Downloading Piper Spanish voice ($VOICE)..."
cd "$ROOT_DIR/daemon"
uv run python -m piper_tts.download_voices --download-dir "$PIPER_DIR" "$VOICE"

echo "==> Pre-warming Faster-Whisper model ($WHISPER_MODEL, int8)..."
uv run python -c "
from faster_whisper import WhisperModel
WhisperModel('$WHISPER_MODEL', device='cpu', compute_type='int8', cpu_threads=8, download_root='$WHISPER_DIR')
print('Whisper model ready at $WHISPER_DIR')
"

echo "==> Pre-warming Supertonic-3 ONNX TTS..."
uv run python -c "
from supertonic import TTS
tts = TTS(model='supertonic-3', auto_download=True)
tts.get_voice_style(voice_name='M1')
print('Supertonic-3 ready')
"

KOKORO_DIR="$DATA_DIR/models/kokoro"
mkdir -p "$KOKORO_DIR"
echo "==> Downloading Kokoro-82M ONNX v1.0 model and voices..."
curl -fL -C - -o "$KOKORO_DIR/kokoro-v1.0.onnx" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/kokoro-v1.0.onnx"
curl -fL -C - -o "$KOKORO_DIR/voices-v1.0.bin" \
  "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/voices-v1.0.bin"

echo "==> Models ready:"
ls -lh "$PIPER_DIR"
