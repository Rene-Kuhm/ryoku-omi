#!/usr/bin/env bash
set -euo pipefail

CFG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}"

systemctl --user disable --now ryoku-omi.service 2>/dev/null || true
rm -f "$CFG_HOME/systemd/user/ryoku-omi.service"
rm -f "$CFG_HOME/systemd/user/ryoku-shell.service.d/omi-plugins.conf"
rm -f "$CFG_HOME/environment.d/90-ryoku-omi.conf"
rm -f "$HOME/.local/bin/omi-ctl"

if [ -s "$CFG_HOME/ryoku/plugins.json" ]; then
  tmp_json="$(mktemp)"
  jq 'del(.omi)' "$CFG_HOME/ryoku/plugins.json" > "$tmp_json" && mv "$tmp_json" "$CFG_HOME/ryoku/plugins.json"
fi

systemctl --user daemon-reload
systemctl --user restart ryoku-shell.service || true
echo "==> Ryoku Omi uninstalled cleanly (models in ~/.local/share/ryoku-omi were preserved)."
