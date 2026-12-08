#!/bin/sh
# wormcroc installer - macOS, Linux, Termux, WSL
#   curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh
#
# Env knobs:
#   WORMCROC_BIN=/custom/dir    install somewhere else
#   WORMCROC_NO_PATH=1          never touch your shell rc files
set -eu

RAW="https://raw.githubusercontent.com/Bvesroy/wormcroc/main/wormcroc.py"
REPO="https://github.com/Bvesroy/wormcroc"

say()  { printf '%s\n' "$*"; }
ok()   { printf '  \033[32mOK\033[0m   %s\n' "$*"; }
warn() { printf '  \033[33m!!\033[0m   %s\n' "$*"; }
err()  { printf '  \033[31merror\033[0m %s\n' "$*" >&2; }

say ""
say "  wormcroc installer"
say "  ------------------------------------------------------------"

# ---- python --------------------------------------------------------------
PY=""
for c in python3 python; do
  if command -v "$c" >/dev/null 2>&1; then
    if "$c" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,8) else 1)' 2>/dev/null; then
      PY="$c"; break
    fi
  fi
done
if [ -z "$PY" ]; then
  err "python 3.8+ not found"
  say "   termux : pkg install python"
  say "   debian : sudo apt install python3"
  say "   rhel   : sudo dnf install python3"
  say "   macos  : brew install python3"
  exit 1
fi
ok "python $("$PY" -c 'import platform;print(platform.python_version())') ($PY)"

# ---- where to install ----------------------------------------------------
IS_TERMUX=0
case "${PREFIX:-}" in
  */com.termux/*) IS_TERMUX=1 ;;
esac

if [ -n "${WORMCROC_BIN:-}" ]; then
  BIN="$WORMCROC_BIN"
elif [ "$IS_TERMUX" = "1" ]; then
  BIN="$PREFIX/bin"
elif [ -w /usr/local/bin ] 2>/dev/null; then
  BIN="/usr/local/bin"
else
  BIN="$HOME/.local/bin"
fi
mkdir -p "$BIN"
ok "install dir $BIN"

# ---- download ------------------------------------------------------------
TARGET="$BIN/wormcroc"
TMP="$TARGET.tmp.$$"
fetch() {
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL "$RAW" -o "$TMP"
  elif command -v wget >/dev/null 2>&1; then
    wget -qO "$TMP" "$RAW"
  else
    err "neither curl nor wget is available"
    exit 1
  fi
}
fetch || { err "download failed: $RAW"; exit 1; }
chmod 755 "$TMP"
mv "$TMP" "$TARGET"
ok "installed $TARGET"

# ---- PATH ---------------------------------------------------------------
if ! command -v wormcroc >/dev/null 2>&1; then
  case ":$PATH:" in
    *":$BIN:"*) : ;;
    *)
      if [ "${WORMCROC_NO_PATH:-0}" != "1" ] && [ -z "${PREFIX:-}" ]; then
        LINE="export PATH=\"$BIN:\$PATH\""
        MARK="# added by wormcroc installer"
        for rc in "$HOME/.zshrc" "$HOME/.bashrc" "$HOME/.profile"; do
          [ -e "$rc" ] || continue
          grep -q "added by wormcroc installer" "$rc" 2>/dev/null && continue
          printf '\n%s\n%s\n' "$MARK" "$LINE" >> "$rc"
          ok "added $BIN to PATH in $rc"
        done
      fi
      warn "$BIN is not on your PATH yet"
      say "   run: export PATH=\"$BIN:\$PATH\"   (or open a new terminal)"
      ;;
  esac
fi

# ---- engines -------------------------------------------------------------
say ""
for spec in "croc:croc" "wormhole:magic-wormhole"; do
  bin="${spec%%:*}"
  pkg="${spec##*:}"
  if command -v "$bin" >/dev/null 2>&1; then
    ok "$bin $("$bin" --version 2>&1 | head -1)"
  else
    warn "$bin is not installed - you will need at least one engine"
    if [ "$IS_TERMUX" = "1" ]; then
      if [ "$bin" = "croc" ]; then
        say "   pkg install croc"
      else
        say "   pkg install python && pip install magic-wormhole"
      fi
    elif [ "$(uname -s)" = "Darwin" ]; then
      say "   brew install $pkg"
    else
      if [ "$bin" = "croc" ]; then
        say "   curl https://getcroc.schollz.com | bash"
      else
        say "   pipx install magic-wormhole"
      fi
    fi
  fi
done

# ---- verify --------------------------------------------------------------
say ""
if "$PY" "$TARGET" --version >/dev/null 2>&1; then
  ok "$("$TARGET" --version 2>/dev/null || "$PY" "$TARGET" --version) is working"
else
  err "the installed file did not run - please report at $REPO/issues"
  exit 1
fi
say "  ------------------------------------------------------------"
say "  done.  start with:  wormcroc"
say "  docs: $REPO"
say ""
