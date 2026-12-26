#!/bin/bash
# VoiceAICloner launcher for macOS (Apple Silicon) and Linux.
# First run: installs a private runtime (uv, Python, PyTorch) inside this folder. Then starts the app.
# Nothing is installed system-wide; delete the folder to remove everything.
set -u -o pipefail

UV_VERSION="0.14.0"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUNTIME="$ROOT/.runtime"
UV="$RUNTIME/uv/uv"
VENV="$ROOT/.venv"
PY="$VENV/bin/python"
STAMP="$RUNTIME/synced.hash"
LOGDIR="$ROOT/data/logs"
LOG="$LOGDIR/launcher.log"

export UV_PYTHON_INSTALL_DIR="$RUNTIME/python"
export UV_CACHE_DIR="$RUNTIME/cache"
export UV_PYTHON_PREFERENCE=only-managed
export UV_PROJECT_ENVIRONMENT="$VENV"
export UV_NO_MODIFY_PATH=1

mkdir -p "$RUNTIME/uv" "$LOGDIR"
cd "$ROOT" || exit 1

log() { printf '%s %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$1" >> "$LOG" 2>/dev/null; }
say() { printf '\033[%sm%s\033[0m\n' "${2:-0}" "$1"; log "$1"; }
fail() {
  echo
  say "  Something went wrong: $1" 31
  [ -n "${2:-}" ] && say "  $2" 33
  echo "  Details: $LOG"
  log "ERROR: $1"
  exit 1
}
python_ok() { [ -x "$PY" ] && "$PY" -c "import voiceaicloner" 2>/dev/null; }
sha256() { if command -v shasum >/dev/null 2>&1; then shasum -a 256 "$1"; else sha256sum "$1"; fi | cut -d' ' -f1; }

echo
say "  VoiceAICloner" 35
echo
log "Launch from $ROOT"

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64) TARGET=aarch64-apple-darwin ;;
  Linux-x86_64) TARGET=x86_64-unknown-linux-gnu ;;
  Darwin-x86_64)
    if [ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" = "1" ]; then
      fail "Terminal is running in Intel (Rosetta) mode." "Turn off \"Open using Rosetta\" for Terminal and try again."
    fi
    fail "Intel Macs aren't supported." "VoiceAICloner needs an Apple Silicon Mac (M1 or newer)." ;;
  *) fail "this kind of computer ($(uname -s) $(uname -m)) isn't supported yet." ;;
esac

# 1. The installer tool (uv), downloaded once into .runtime/uv
if [ ! -x "$UV" ]; then
  say "Setting up VoiceAICloner for the first time. This only happens once." 36
  say "Downloading the installer tool (uv $UV_VERSION)..."
  curl -fLsS "https://github.com/astral-sh/uv/releases/download/$UV_VERSION/uv-$TARGET.tar.gz" \
    | tar -xz --strip-components=1 -C "$RUNTIME/uv" \
    || fail "couldn't download uv." "Check your internet connection and try again."
  [ -x "$UV" ] || fail "uv is missing after download." "Delete the .runtime folder and try again."
fi

# 2. Python + packages, (re)installed when uv.lock changes or the environment is broken
HASH="$(sha256 "$ROOT/uv.lock")"
SYNCED=0
[ -f "$STAMP" ] && [ "$(cat "$STAMP")" = "$HASH" ] && SYNCED=1
HEALTHY=0
python_ok && HEALTHY=1
if [ "$SYNCED" = 0 ] || [ "$HEALTHY" = 0 ]; then
  FIRST=0
  [ -x "$PY" ] || FIRST=1
  if [ -d "$VENV" ] && [ "$HEALTHY" = 0 ]; then
    # Usually means the folder was moved; the environment is rebuilt from the local cache.
    log "Environment is broken; recreating it"
    rm -rf "$VENV"
  fi
  if [ "$FIRST" = 1 ]; then
    say "Installing the AI runtime (Python, PyTorch and friends)." 36
    say "This downloads a few hundred MB and takes a few minutes." 36
  else
    say "Updating the runtime..." 36
  fi
  "$UV" sync --frozen \
    || fail "installing the runtime failed (see the messages above)." "Check your internet connection and free disk space, then start VoiceAICloner again. It continues where it left off."
  python_ok || fail "the runtime was installed but does not start." "Delete the .venv folder and start VoiceAICloner again."
  echo "$HASH" > "$STAMP"
  say "Runtime ready." 32
fi

# 3. Run. The app opens its own window; closing this Terminal window (or Ctrl+C) quits it.
log "Starting the app"
"$PY" -m voiceaicloner serve "$@"
code=$?
if [ "$code" -ne 0 ] && [ "$code" -ne 130 ]; then
  fail "VoiceAICloner stopped unexpectedly (exit code $code)." "The app log is in $LOGDIR/app.log"
fi
exit 0
