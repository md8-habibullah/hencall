#!/usr/bin/env bash
# Remove HenCall from your home folder: the program, the service, the Noctalia plugin and the two commands.
# It removes only what the installer created. A command called "hencall" or "alarm" that is not HenCall's is left
# alone. Your alarms are kept unless you pass --purge.
#
#   ./uninstall.sh           remove the program, service and Noctalia plugin
#   ./uninstall.sh --purge   also delete your alarms, timers and settings (~/.config/hencall) and saved counts
set -euo pipefail

prefix="${HENCALL_PREFIX:-$HOME/.local}"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
plugin_dir="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/hencall"
config_dir="${XDG_CONFIG_HOME:-$HOME/.config}/hencall"
state_dir="${XDG_STATE_HOME:-$HOME/.local/state}/hencall"
if [ -n "${XDG_RUNTIME_DIR:-}" ]; then runtime_dir="$XDG_RUNTIME_DIR/hencall"; else runtime_dir="${TMPDIR:-/tmp}/hencall-$(id -u)"; fi
purge=0
for arg in "$@"; do
  case "$arg" in
    --purge) purge=1 ;;
    -h|--help) awk 'NR > 1 && /^#/ {sub(/^# ?/, ""); print; next} NR > 1 {exit}' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "uninstall.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }

# Remove a command only if it is HenCall's (its launcher mentions hencall), or a link that leads nowhere.
remove_command() {
  local file="$1"
  [ -e "$file" ] || [ -L "$file" ] || return 0
  if [ ! -e "$file" ] || grep -qs hencall "$file"; then
    rm -f "$file"; say "Removed $file"
  else
    say "Left $file alone: it is not HenCall's."
  fi
}

if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user disable --now hencall.service 2>/dev/null || true
  systemctl --user disable --now hencall-update.timer 2>/dev/null || true   # only exists if you added the weekly update
fi
for unit in hencall.service hencall-update.service hencall-update.timer; do
  if [ -e "$unit_dir/$unit" ]; then rm -f "$unit_dir/$unit"; say "Removed $unit_dir/$unit"; fi
done
if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  systemctl --user daemon-reload
fi

if command -v noctalia >/dev/null && pgrep -x noctalia >/dev/null; then
  noctalia msg plugins disable local/hencall >/dev/null 2>&1 || true
fi
if [ -e "$plugin_dir" ] || [ -L "$plugin_dir" ]; then rm -rf "${plugin_dir:?}"; say "Removed the Noctalia plugin $plugin_dir"; fi

remove_command "$prefix/bin/hencall"
remove_command "$prefix/bin/alarm"
if [ -d "$prefix/share/hencall" ]; then rm -rf "${prefix:?}/share/hencall"; say "Removed $prefix/share/hencall"; fi
if [ -d "$runtime_dir" ]; then rm -rf "${runtime_dir:?}"; fi   # the socket and live state: in RAM, owner only

if [ "$purge" = 1 ]; then
  rm -rf "${config_dir:?}" "${state_dir:?}"
  say "Deleted your alarms, timers, settings and saved counts ($config_dir and $state_dir)."
else
  say "Kept your alarms and settings in $config_dir (use --purge to delete them)."
fi
if pgrep -f "hencall daemon" >/dev/null 2>&1; then
  say "A HenCall service that was started by hand is still running. Stop it with Ctrl-C in its terminal, or: pkill -f 'hencall daemon'"
fi
say "HenCall is removed. If you added [widget.alarm] to the Noctalia config, remove it and \"alarm\" from the bar list."
say "Log lines about past alarms stay in your system journal, which your system clears by its own rules."
