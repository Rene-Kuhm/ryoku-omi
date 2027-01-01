#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
CFG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"
BIN_DIR="$HOME/.local/bin"

echo "==> Installing Python daemon dependencies..."
(cd "$ROOT_DIR/daemon" && uv sync --extra dev)

echo "==> Linking omi-ctl into $BIN_DIR..."
mkdir -p "$BIN_DIR"
ln -sf "$ROOT_DIR/daemon/.venv/bin/omi-ctl" "$BIN_DIR/omi-ctl"

echo "==> Installing systemd user service and Ryoku plugin drop-in..."
mkdir -p "$CFG_HOME/systemd/user/ryoku-shell.service.d" "$CFG_HOME/environment.d"
sed "s|__ROOT_DIR__|$ROOT_DIR|g" "$ROOT_DIR/systemd/ryoku-omi.service.template" \
  > "$CFG_HOME/systemd/user/ryoku-omi.service"

cat > "$CFG_HOME/systemd/user/ryoku-shell.service.d/omi-plugins.conf" <<EOF
[Service]
Environment=RYOSTORE_PLUGINS_DIR=$ROOT_DIR/plugin
EOF

cat > "$CFG_HOME/environment.d/90-ryoku-omi.conf" <<EOF
RYOSTORE_PLUGINS_DIR=$ROOT_DIR/plugin
EOF

echo "==> Enabling omi in $CFG_HOME/ryoku/plugins.json..."
mkdir -p "$CFG_HOME/ryoku"
PLUGINS_JSON="$CFG_HOME/ryoku/plugins.json"
if [ ! -s "$PLUGINS_JSON" ]; then
  printf '{}\n' > "$PLUGINS_JSON"
fi
tmp_json="$(mktemp)"
jq '.omi = (.omi // {}) + {
  "enabled": true,
  "host": "framePopout",
  "framePopout": {"edge": "center", "width": 560, "height": 480, "autoDismiss": false},
  "settings": {"autoListen": true}
}' "$PLUGINS_JSON" > "$tmp_json" && mv "$tmp_json" "$PLUGINS_JSON"

echo "==> Reloading user systemd services..."
systemctl --user daemon-reload
systemctl --user enable --now ryoku-omi.service
systemctl --user restart ryoku-shell.service || true

echo "==> Done. Run ./scripts/download-models.sh if models are not downloaded yet."
