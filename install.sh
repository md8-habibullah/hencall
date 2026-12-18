#!/usr/bin/env bash
# Install HenCall for the current user. HenCall itself goes into your home folder and needs no root. If a
# system package it needs is missing, the installer shows the command, asks, and runs it with sudo, so you are
# asked for your password. Before it changes anything it checks that this is Linux and not root, and it never
# replaces a command of yours that it did not create.
#
#   ./install.sh --check      only look: is this system fine for HenCall? Changes nothing.
#   ./install.sh              copy everything into ~/.local (self-contained: the checkout can be deleted)
#   ./install.sh --link       symlink to this checkout instead (edits apply at once; for development)
#   ./install.sh --no-service do not create or start the systemd user service
#   ./install.sh --no-noctalia  do not install the Noctalia plugin even if Noctalia is present
#   ./install.sh --no-deps    never install system packages (and so never ask for a password)
#   HENCALL_PREFIX=/some/dir ./install.sh   install under another prefix (default ~/.local)
set -euo pipefail

repo="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
prefix="${HENCALL_PREFIX:-$HOME/.local}"
share="$prefix/share/hencall"
bindir="$prefix/bin"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
plugin_dir="${XDG_DATA_HOME:-$HOME/.local/share}/noctalia/plugins/hencall"

link=0 service=1 noctalia=auto deps=1 check=0
for arg in "$@"; do
  case "$arg" in
    --check) check=1 ;;
    --link) link=1 ;;
    --no-service) service=0 ;;
    --no-noctalia) noctalia=0 ;;
    --no-deps) deps=0 ;;
    -h|--help) awk 'NR > 1 && /^#/ {sub(/^# ?/, ""); print; next} NR > 1 {exit}' "${BASH_SOURCE[0]}"; exit 0 ;;
    *) echo "install.sh: unknown option '$arg' (try --help)" >&2; exit 2 ;;
  esac
done

say() { printf '%s\n' "$*"; }

# 0. Is this a machine HenCall can be installed on? Nothing is changed until this has passed ----------------
os="$(uname -s 2>/dev/null || echo unknown)"
if [ "$os" != Linux ]; then
  say "HenCall is made for Linux (it uses systemd, Wayland and /proc). This system is $os, so nothing was installed."
  exit 1
fi
if [ "$(id -u)" = 0 ]; then
  say "Run this as your normal user, not as root and not with sudo: HenCall goes into your own home folder."
  say "If a system package is missing it asks for your password itself. Nothing was installed."
  exit 1
fi

# Ask before a system change. Without a terminal to answer in, the answer is yes and run_root then only prints the command.
confirm() {
  [ -t 0 ] || return 0
  local reply
  read -r -p "$1 [Y/n] " reply
  case "$reply" in n|N|no|NO|No) return 1 ;; esac
  return 0
}

# Run a package command as root. sudo (or doas) asks for the password itself; without a terminal to type it
# in, nothing is installed and the command is shown instead.
run_root() {
  if [ "$(id -u)" = 0 ]; then "$@"
  elif [ -t 0 ] && command -v sudo >/dev/null; then sudo "$@"
  elif [ -t 0 ] && command -v doas >/dev/null; then doas "$@"
  else say "No terminal to ask for your password, so nothing was installed. Run it yourself: sudo $*"; return 1
  fi
}

if ! command -v python3 >/dev/null && [ "$deps" = 1 ] && [ "$check" = 0 ]; then
  say "Python 3 is missing. Installing it needs your password."
  if ! confirm "Install it now?"; then :
  elif command -v pacman >/dev/null; then run_root pacman -S --needed --noconfirm python || true
  elif command -v apt-get >/dev/null; then run_root apt-get install -y python3 || true
  elif command -v dnf >/dev/null; then run_root dnf install -y python3 || true
  fi
fi
command -v python3 >/dev/null || { say "Python 3 is required but was not found."; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' \
  || { say "Python 3.10 or newer is required (found $(python3 --version))."; exit 1; }

# A command with the same name that is not HenCall's is never replaced (it is yours).
ours() { [ -e "$1" ] || return 0; grep -qs hencall "$1"; }   # nothing there, a dead link, or a launcher of ours
keep_alarm=0
if ! ours "$bindir/hencall"; then
  say "$bindir/hencall already exists and is not HenCall's. Move or rename it, then run this again. Nothing was installed."
  exit 1
fi
if ! ours "$bindir/alarm"; then
  keep_alarm=1
  say "Note: $bindir/alarm is your own program, so it is left alone. Use 'hencall add ...' where the docs say 'alarm ...'."
fi

if [ "$noctalia" = auto ]; then
  if command -v noctalia >/dev/null; then noctalia=1; else noctalia=0; fi
fi

if [ "$check" = 1 ]; then
  say "Linux, normal user, Python $(python3 -c 'import platform; print(platform.python_version())'): fine."
  if command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
    say "systemd user session: fine. The service starts by itself and after every login."
  else
    say "systemd user session: not available. HenCall still works; start its service yourself with: hencall daemon"
  fi
  if [ -n "${WAYLAND_DISPLAY:-}" ] || [ "${XDG_SESSION_TYPE:-}" = wayland ]; then
    say "Wayland session: seen."
  else
    say "Wayland session: not seen from this terminal. Alarms, timers and notifications work; the popups and the idle detection need Wayland."
  fi
  if [ "$noctalia" = 1 ]; then say "Noctalia: found, so the bar button and the panel are installed."
  else say "Noctalia: not found. You use the commands (and the built-in popups, if GTK 4 is installed)."; fi
  popups=()
  [ "$noctalia" = 1 ] || popups=(--popups)
  rc=0
  need="$(PYTHONPATH="$repo/src" PYTHONDONTWRITEBYTECODE=1 python3 -m hencall.deps ${popups[@]+"${popups[@]}"})" || rc=$?
  case "$rc" in
    0) say "System packages: nothing missing." ;;
    10) say "System packages: some are missing. The installer would offer this command (and ask first): sudo $need" ;;
    *) say "System packages: not checked or not known for this distribution. ${need:-}" ;;
  esac
  say "Nothing was changed."
  exit 0
fi

# 0. What the system has to provide -----------------------------------------------------------
if [ "$deps" = 1 ]; then
  py=python3
  [ -x /usr/bin/python3 ] && py=/usr/bin/python3   # system packages are installed for this one
  popups=()
  [ "$noctalia" = 1 ] || popups=(--popups)          # without the plugin HenCall draws its own windows
  rc=0
  need="$(PYTHONPATH="$repo/src" PYTHONDONTWRITEBYTECODE=1 "$py" -m hencall.deps ${popups[@]+"${popups[@]}"})" || rc=$?
  if [ "$rc" = 10 ]; then
    say "Some packages are missing. This command installs them and asks for your password:"
    say "    sudo $need"
    read -r -a words <<<"$need"
    if confirm "Install them now?"; then
      run_root "${words[@]}" || say "Not installed. HenCall still works with fewer features; see: hencall doctor"
    else
      say "Skipped. HenCall still works with fewer features; see: hencall doctor"
    fi
  elif [ "$rc" = 11 ]; then
    say "$need"
  elif [ "$rc" != 0 ]; then
    say "Could not check which packages are missing; continuing."
  fi
fi

mkdir -p "$bindir"

# 1. The program ---------------------------------------------------------------------------
if [ "$link" = 1 ]; then
  ln -sfn "$repo/bin/hencall" "$bindir/hencall"
  [ "$keep_alarm" = 1 ] || ln -sfn "$repo/bin/alarm" "$bindir/alarm"
  say "Linked hencall (and alarm, unless it is yours) in $bindir to this checkout."
else
  rm -rf "${share:?}/lib" "${share:?}/bin"
  mkdir -p "$share/lib" "$share/bin"
  cp -R "$repo/src/hencall" "$share/lib/hencall"
  find "$share/lib" -name __pycache__ -type d -prune -exec rm -rf {} +
  cp "$repo/bin/hencall" "$repo/bin/alarm" "$share/bin/"
  chmod +x "$share/bin/hencall" "$share/bin/alarm"
  ln -sfn "$share/bin/hencall" "$bindir/hencall"
  [ "$keep_alarm" = 1 ] || ln -sfn "$share/bin/alarm" "$bindir/alarm"
  say "Installed the program to $share and linked hencall (and alarm, unless it is yours) in $bindir."
fi
# Write down where this came from and how, so that  hencall update  can pull and install again the same way.
if [ "$link" = 0 ]; then
  opts=()
  for arg in "$@"; do [ "$arg" = --no-deps ] || opts+=("$arg"); done
  printf '%s\n%s\n' "$repo" "${opts[*]-}" > "$share/source"
fi
case ":$PATH:" in
  *":$bindir:"*) ;;
  *) say "Note: $bindir is not on your PATH. Add it to your shell profile to use 'hencall' and 'alarm'." ;;
esac

# 2. The background service ------------------------------------------------------------------
if [ "$service" = 1 ] && command -v systemctl >/dev/null && systemctl --user show-environment >/dev/null 2>&1; then
  mkdir -p "$unit_dir"
  sed "s|@BIN@|$bindir/hencall|" "$repo/integrations/systemd/hencall.service.in" > "$unit_dir/hencall.service"
  systemctl --user daemon-reload
  systemctl --user enable hencall.service >/dev/null 2>&1 || true
  systemctl --user restart hencall.service
  say "Service hencall.service is enabled and running."
else
  say "Skipped the systemd service. Start the daemon yourself with: hencall daemon"
fi

# 3. The Noctalia plugin (bar button, panel, popup) --------------------------------------------
if [ "$noctalia" = 1 ]; then
  mkdir -p "$(dirname "$plugin_dir")"
  rm -rf "${plugin_dir:?}"
  if [ "$link" = 1 ]; then
    ln -sfn "$repo/integrations/noctalia/hencall" "$plugin_dir"
  else
    cp -R "$repo/integrations/noctalia/hencall" "$plugin_dir"
  fi
  say "Installed the Noctalia plugin to $plugin_dir."
  if pgrep -x noctalia >/dev/null; then
    if noctalia msg plugins enable local/hencall >/dev/null 2>&1; then
      say "Enabled the plugin in the running Noctalia."
      if [ "$service" = 1 ]; then   # give it a moment to report in, so the checks below name it
        for _ in 1 2 3 4 5 6 7 8 9 10; do
          "$bindir/hencall" doctor 2>/dev/null | grep -q "the Noctalia plugin" && break
          sleep 0.5
        done
      fi
    else
      say "Could not enable it automatically: run  noctalia msg plugins enable local/hencall"
    fi
  else
    say "Noctalia is not running. Once it is: noctalia msg plugins enable local/hencall"
  fi
  cat <<'EOF'

To put the alarm button on the bar, add this to ~/.config/noctalia/config.toml and put "alarm" in a
bar list (for example in `center` or `end` under [bar.default]):

    [widget.alarm]
    type = "local/hencall:bar"
    color = "primary"

Then run:  noctalia msg config-reload
EOF
fi

say ""
"$bindir/hencall" doctor || true
