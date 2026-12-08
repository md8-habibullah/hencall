#!/usr/bin/env bash
# Remove HenCall from your home folder. Your alarms are kept unless you pass --purge.
#
#   ./uninstall.sh           remove the program, service and Noctalia plugin
#   ./uninstall.sh --purge   also delete your alarms and settings (~/.config/hencall)
set -euo pipefail

prefix="${HENCALL_PREFIX:-$HOME/.local}"
unit="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/hencall.service"
plugin_dir="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/hencall"
purge=0
[ "${1:-}" = "--purge" ] && purge=1

if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user disable --now hencall.service 2>/dev/null || true
  rm -f "$unit"
  systemctl --user daemon-reload
fi
if command -v noctalia >/dev/null && pgrep -x noctalia >/dev/null; then
  noctalia msg plugins disable local/hencall >/dev/null 2>&1 || true
fi
rm -rf "${plugin_dir:?}"
rm -f "$prefix/bin/hencall" "$prefix/bin/alarm"
rm -rf "${prefix:?}/share/hencall"
if [ "$purge" = 1 ]; then
  rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/hencall" "${XDG_STATE_HOME:-$HOME/.local/state}/hencall"
  echo "Deleted your alarms and settings."
else
  echo "Kept your alarms and settings in ${XDG_CONFIG_HOME:-$HOME/.config}/hencall (use --purge to delete them)."
fi
echo "HenCall is removed. If you added [widget.alarm] to the Noctalia config, remove it and \"alarm\" from the bar list."
