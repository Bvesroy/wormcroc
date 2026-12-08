#!/bin/sh
# wormcroc 2.0 installer - macOS, Linux, Termux, WSL
#   curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh
#
# Env knobs:
#   WORMCROC_BIN=/custom/dir              install binary/wrapper somewhere else
#   WORMCROC_NO_PATH=1                    never touch your shell rc files
#   WORMCROC_MIRROR_URL=https://...       override/custom mirror base URL
#   WORMCROC_INSTALL_MODE=auto|binary|python  force binary or python mode
#   WORMCROC_INSTALL_ENGINES=croc|wormhole|both|none  auto-install engines
#   WORMCROC_NO_HANDLER=1                 skip OS wormcroc:// URL handler registration
#   WORMCROC_TERMUX_EXTERNAL_APPS=1       Termux: consent to allow-external-apps = true
set -eu

REPO="https://github.com/Bvesroy/wormcroc"
GH_RAW="https://raw.githubusercontent.com/Bvesroy/wormcroc/main"
GH_REL="https://github.com/Bvesroy/wormcroc/releases/latest/download"
GL_RAW="https://gitlab.com/Bvesroy/wormcroc/-/raw/main"
GL_REL="https://gitlab.com/Bvesroy/wormcroc/-/releases/permalink/latest/downloads"

say()  { printf '%s\n' "$*"; }
ok()   { printf '  \033[32mOK\033[0m   %s\n' "$*"; }
warn() { printf '  \033[33m!!\033[0m   %s\n' "$*"; }
err()  { printf '  \033[31merror\033[0m %s\n' "$*" >&2; }

TMPDIR_WORK="$(mktemp -d "${TMPDIR:-/tmp}/wormcroc-install.XXXXXX")"
cleanup() {
  rm -rf "$TMPDIR_WORK"
}
trap cleanup EXIT INT TERM

say ""
say "  wormcroc 2.0 installer"
say "  ------------------------------------------------------------"

# ---- OS & CPU architecture detection --------------------------------------
IS_TERMUX=0
case "${PREFIX:-}" in
  */com.termux/*) IS_TERMUX=1 ;;
esac
if [ "$IS_TERMUX" = "0" ] && [ -d "/data/data/com.termux/files/usr" ]; then
  IS_TERMUX=1
fi

UNAME_S="$(uname -s 2>/dev/null || echo unknown)"
UNAME_M="$(uname -m 2>/dev/null || echo unknown)"

PLATFORM="unknown"
BIN_OS=""
case "$UNAME_S" in
  Darwin)
    PLATFORM="macos"
    BIN_OS="macos"
    ;;
  Linux)
    if [ "$IS_TERMUX" = "1" ]; then
      PLATFORM="termux"
      BIN_OS=""
    elif [ -n "${WSL_DISTRO_NAME:-}" ] || [ -n "${WSL_INTEROP:-}" ] || grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null; then
      PLATFORM="wsl"
      BIN_OS="linux"
    else
      PLATFORM="linux"
      BIN_OS="linux"
    fi
    ;;
  *)
    PLATFORM="$UNAME_S"
    BIN_OS=""
    ;;
esac

ARCH=""
BIN_SUPPORTED=0
case "$UNAME_M" in
  x86_64|amd64|x64)
    ARCH="amd64"
    ;;
  aarch64|arm64)
    ARCH="arm64"
    ;;
  armv7l|armv6l|arm*)
    ARCH="arm"
    ;;
  i386|i686|x86)
    ARCH="386"
    ;;
  *)
    ARCH="$UNAME_M"
    ;;
esac

if [ -n "$BIN_OS" ] && { [ "$ARCH" = "amd64" ] || [ "$ARCH" = "arm64" ]; }; then
  BIN_SUPPORTED=1
fi

ok "platform: $PLATFORM ($ARCH)"

INSTALL_MODE="${WORMCROC_INSTALL_MODE:-auto}"
if [ "$INSTALL_MODE" = "binary" ] && [ "$BIN_SUPPORTED" != "1" ]; then
  warn "standalone binary is not supported on $PLATFORM ($ARCH); falling back to Python mode"
  INSTALL_MODE="python"
fi

# ---- install dir -----------------------------------------------------------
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
ok "install dir: $BIN"

if [ "$IS_TERMUX" = "1" ]; then
  DATA_DIR="$PREFIX/share/wormcroc"
else
  DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/wormcroc"
fi

# ---- download & SHA-256 helpers --------------------------------------------
fetch_url() {
  url="$1"
  out="$2"
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --connect-timeout 10 --max-time 30 --retry 2 "$url" -o "$out"
  elif command -v wget >/dev/null 2>&1; then
    wget -q --timeout=20 --tries=2 -O "$out" "$url"
  else
    err "neither curl nor wget is available"
    return 1
  fi
}

sha256_file() {
  file="$1"
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$file" | awk '{print tolower($1)}'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$file" | awk '{print tolower($1)}'
  elif command -v openssl >/dev/null 2>&1; then
    openssl dgst -sha256 "$file" | awk '{print tolower($NF)}'
  elif command -v python3 >/dev/null 2>&1; then
    python3 -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest().lower())' "$file"
  elif command -v python >/dev/null 2>&1; then
    python -c 'import hashlib,sys; print(hashlib.sha256(open(sys.argv[1],"rb").read()).hexdigest().lower())' "$file"
  else
    return 1
  fi
}

verify_sha256() {
  file="$1"
  sums_file="$2"
  expected_name="$3"

  expected_hash="$(awk -v name="$expected_name" '
    {
      gsub(/^\*/, "", $2);
      sub(/^\.\//, "", $2);
      if ($2 == name) { print tolower($1); exit }
    }
  ' "$sums_file")"

  if [ -z "$expected_hash" ]; then
    warn "SHA256SUMS does not contain an entry for $expected_name"
    return 1
  fi

  actual_hash="$(sha256_file "$file" || true)"
  if [ -z "$actual_hash" ]; then
    err "no sha256 tool available (sha256sum, shasum, openssl, or python)"
    return 1
  fi

  if [ "$actual_hash" != "$expected_hash" ]; then
    warn "SHA-256 mismatch for $expected_name (expected $expected_hash, got $actual_hash)"
    return 1
  fi
  return 0
}

# Build mirror list: label|raw_base|release_base
MIRRORS=""
if [ -n "${WORMCROC_MIRROR_URL:-}" ]; then
  CUSTOM_BASE="${WORMCROC_MIRROR_URL%/}"
  MIRRORS="custom|$CUSTOM_BASE|$CUSTOM_BASE"
else
  MIRRORS="github|$GH_RAW|$GH_REL
gitlab|$GL_RAW|$GL_REL"
fi

download_verified() {
  kind="$1"       # "release" or "raw"
  filename="$2"
  dest="$3"
  used_mirror=""

  OLD_IFS="$IFS"
  IFS='
'
  for entry in $MIRRORS; do
    IFS="$OLD_IFS"
    label="${entry%%|*}"
    rest="${entry#*|}"
    raw_base="${rest%%|*}"
    rel_base="${rest#*|}"

    if [ "$kind" = "release" ]; then
      base="$rel_base"
    else
      base="$raw_base"
    fi

    art_tmp="$TMPDIR_WORK/$filename.$label"
    sums_tmp="$TMPDIR_WORK/SHA256SUMS.$label"

    if fetch_url "$base/$filename" "$art_tmp" 2>/dev/null; then
      if ! fetch_url "$base/SHA256SUMS" "$sums_tmp" 2>/dev/null; then
        # Fallback: try raw_base for SHA256SUMS if release base didn't serve it
        if [ "$kind" = "release" ] && [ "$raw_base" != "$rel_base" ]; then
          fetch_url "$raw_base/SHA256SUMS" "$sums_tmp" 2>/dev/null || true
        fi
      fi
      if [ -s "$sums_tmp" ] && verify_sha256 "$art_tmp" "$sums_tmp" "$filename"; then
        mv "$art_tmp" "$dest"
        ok "downloaded $filename from $label mirror ($base)"
        ok "SHA-256 verified ($filename)"
        used_mirror="$label"
        return 0
      else
        warn "verification failed from $label mirror; trying next mirror"
        rm -f "$art_tmp" "$sums_tmp"
      fi
    else
      rm -f "$art_tmp" "$sums_tmp"
    fi
  done
  IFS="$OLD_IFS"
  return 1
}

# ---- Step 1: Try standalone binary first -----------------------------------
INSTALLED_MODE=""
TARGET="$BIN/wormcroc"

if [ "$INSTALL_MODE" != "python" ] && [ "$BIN_SUPPORTED" = "1" ]; then
  BIN_NAME="wormcroc-${BIN_OS}-${ARCH}"
  BIN_TMP="$TMPDIR_WORK/$BIN_NAME"
  if download_verified "release" "$BIN_NAME" "$BIN_TMP"; then
    chmod 755 "$BIN_TMP"
    mv "$BIN_TMP" "$TARGET"
    ok "installed standalone binary: $TARGET"
    INSTALLED_MODE="binary"
  else
    if [ "$INSTALL_MODE" = "binary" ]; then
      warn "standalone binary $BIN_NAME unavailable; falling back to Python mode"
    else
      warn "standalone binary $BIN_NAME not available; using Python mode"
    fi
  fi
elif [ "$INSTALL_MODE" != "python" ] && [ "$BIN_SUPPORTED" != "1" ]; then
  warn "no standalone binary for $PLATFORM ($ARCH); using Python mode"
fi

# ---- Step 2: Python venv fallback ------------------------------------------
find_python() {
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1; then
      if "$c" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3,8) else 1)' 2>/dev/null; then
        printf '%s\n' "$c"
        return 0
      fi
    fi
  done
  return 1
}

if [ -z "$INSTALLED_MODE" ]; then
  PY="$(find_python || true)"
  if [ -z "$PY" ]; then
    warn "python 3.8+ not found"
    if [ -t 0 ]; then
      if [ "$IS_TERMUX" = "1" ] && command -v pkg >/dev/null 2>&1; then
        printf '  Install python via pkg now? [Y/n] '
        read -r ans || ans="n"
        case "$ans" in
          ""|[Yy]*) pkg install -y python && PY="$(find_python || true)" ;;
        esac
      elif [ "$PLATFORM" = "macos" ] && command -v brew >/dev/null 2>&1; then
        printf '  Install python3 via Homebrew now? [Y/n] '
        read -r ans || ans="n"
        case "$ans" in
          ""|[Yy]*) brew install python3 && PY="$(find_python || true)" ;;
        esac
      fi
    fi
  fi

  if [ -z "$PY" ]; then
    err "python 3.8+ is required for Python mode"
    say "   termux : pkg install python"
    say "   debian : sudo apt install python3 python3-venv"
    say "   rhel   : sudo dnf install python3"
    say "   arch   : sudo pacman -S python"
    say "   macos  : brew install python3"
    exit 1
  fi
  ok "python $("$PY" -c 'import platform;print(platform.python_version())') ($PY)"

  mkdir -p "$DATA_DIR"
  VENV_DIR="$DATA_DIR/venv"
  RUN_PY="$PY"

  if [ ! -x "$VENV_DIR/bin/python" ]; then
    if "$PY" -m venv "$VENV_DIR" 2>/dev/null; then
      ok "created isolated venv: $VENV_DIR"
      RUN_PY="$VENV_DIR/bin/python"
    else
      warn "could not create venv (missing python3-venv?); using system $PY"
    fi
  else
    RUN_PY="$VENV_DIR/bin/python"
    ok "using existing venv: $VENV_DIR"
  fi

  if [ "$RUN_PY" = "$VENV_DIR/bin/python" ]; then
    if "$RUN_PY" -m pip install --quiet --upgrade segno >/dev/null 2>&1; then
      ok "installed segno in venv (QR support enabled)"
    else
      warn "could not install segno (offline?); QR terminal/PNG may be limited"
    fi
  fi

  SCRIPT_TMP="$TMPDIR_WORK/wormcroc.py"
  if ! download_verified "raw" "wormcroc.py" "$SCRIPT_TMP"; then
    err "failed to download and verify wormcroc.py from all mirrors"
    exit 1
  fi

  SCRIPT_DEST="$DATA_DIR/wormcroc.py"
  chmod 755 "$SCRIPT_TMP"
  mv "$SCRIPT_TMP" "$SCRIPT_DEST"

  WRAPPER_TMP="$TMPDIR_WORK/wormcroc.wrapper"
  cat > "$WRAPPER_TMP" <<EOF
#!/bin/sh
exec "$RUN_PY" "$SCRIPT_DEST" "\$@"
EOF
  chmod 755 "$WRAPPER_TMP"
  mv "$WRAPPER_TMP" "$TARGET"
  ok "installed $TARGET -> $SCRIPT_DEST"
  INSTALLED_MODE="python"
fi

# ---- PATH ------------------------------------------------------------------
if ! command -v wormcroc >/dev/null 2>&1; then
  case ":$PATH:" in
    *":$BIN:"*) : ;;
    *)
      if [ "${WORMCROC_NO_PATH:-0}" != "1" ] && [ "$IS_TERMUX" = "0" ]; then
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

# ---- engines ---------------------------------------------------------------
install_engine() {
  eng="$1"
  if [ "$eng" = "croc" ]; then
    if [ "$IS_TERMUX" = "1" ] && command -v pkg >/dev/null 2>&1; then
      pkg install -y croc
    elif [ "$PLATFORM" = "macos" ] && command -v brew >/dev/null 2>&1; then
      brew install croc
    elif command -v curl >/dev/null 2>&1; then
      if command -v bash >/dev/null 2>&1; then
        curl -fsSL https://getcroc.schollz.com | bash
      else
        curl -fsSL https://getcroc.schollz.com | sh
      fi
    else
      return 1
    fi
  elif [ "$eng" = "wormhole" ]; then
    if [ "$IS_TERMUX" = "1" ] && command -v pkg >/dev/null 2>&1; then
      pkg install -y python && pip install magic-wormhole
    elif [ "$PLATFORM" = "macos" ] && command -v brew >/dev/null 2>&1; then
      brew install magic-wormhole
    elif command -v pipx >/dev/null 2>&1; then
      pipx install magic-wormhole
    elif command -v python3 >/dev/null 2>&1; then
      python3 -m pip install --user magic-wormhole
    else
      return 1
    fi
  fi
}

print_engine_hint() {
  eng="$1"
  if [ "$IS_TERMUX" = "1" ]; then
    if [ "$eng" = "croc" ]; then
      say "   pkg install croc"
    else
      say "   pkg install python && pip install magic-wormhole"
    fi
  elif [ "$PLATFORM" = "macos" ]; then
    if [ "$eng" = "croc" ]; then
      say "   brew install croc"
    else
      say "   brew install magic-wormhole"
    fi
  else
    if [ "$eng" = "croc" ]; then
      say "   curl https://getcroc.schollz.com | bash"
    else
      say "   pipx install magic-wormhole"
    fi
  fi
}

say ""
HAVE_CROC=0
HAVE_WORMHOLE=0
if command -v croc >/dev/null 2>&1; then
  HAVE_CROC=1
  ok "croc $(croc --version 2>&1 | head -1)"
else
  warn "croc is not installed"
fi
if command -v wormhole >/dev/null 2>&1; then
  HAVE_WORMHOLE=1
  ok "wormhole $(wormhole --version 2>&1 | head -1)"
else
  warn "wormhole is not installed"
fi

ENG_PREF="${WORMCROC_INSTALL_ENGINES:-}"
if [ "$HAVE_CROC" = "0" ] || [ "$HAVE_WORMHOLE" = "0" ]; then
  if [ "$ENG_PREF" = "none" ]; then
    :
  elif [ "$ENG_PREF" = "croc" ] || [ "$ENG_PREF" = "wormhole" ] || [ "$ENG_PREF" = "both" ]; then
    if [ "$ENG_PREF" = "croc" ] || [ "$ENG_PREF" = "both" ]; then
      [ "$HAVE_CROC" = "0" ] && { install_engine croc && ok "installed croc" || warn "failed to auto-install croc"; }
    fi
    if [ "$ENG_PREF" = "wormhole" ] || [ "$ENG_PREF" = "both" ]; then
      [ "$HAVE_WORMHOLE" = "0" ] && { install_engine wormhole && ok "installed wormhole" || warn "failed to auto-install wormhole"; }
    fi
  elif [ -t 0 ]; then
    if [ "$HAVE_CROC" = "0" ] && [ "$HAVE_WORMHOLE" = "0" ]; then
      say "   Neither croc nor wormhole is installed (at least one is required)."
      say "   [1] Install croc (recommended)  [2] Install magic-wormhole  [3] Both  [N] Skip"
      printf '   choice [1/2/3/N] › '
      read -r choice || choice="n"
      case "$choice" in
        1) install_engine croc && ok "installed croc" || warn "failed to install croc" ;;
        2) install_engine wormhole && ok "installed wormhole" || warn "failed to install wormhole" ;;
        3)
          install_engine croc && ok "installed croc" || warn "failed to install croc"
          install_engine wormhole && ok "installed wormhole" || warn "failed to install wormhole"
          ;;
        *) print_engine_hint croc; print_engine_hint wormhole ;;
      esac
    elif [ "$HAVE_CROC" = "0" ]; then
      printf '   Install croc as well? [y/N] '
      read -r choice || choice="n"
      case "$choice" in
        [Yy]*) install_engine croc && ok "installed croc" || warn "failed to install croc" ;;
        *) print_engine_hint croc ;;
      esac
    elif [ "$HAVE_WORMHOLE" = "0" ]; then
      printf '   Install magic-wormhole as well? [y/N] '
      read -r choice || choice="n"
      case "$choice" in
        [Yy]*) install_engine wormhole && ok "installed wormhole" || warn "failed to install wormhole" ;;
        *) print_engine_hint wormhole ;;
      esac
    fi
  else
    [ "$HAVE_CROC" = "0" ] && print_engine_hint croc
    [ "$HAVE_WORMHOLE" = "0" ] && print_engine_hint wormhole
  fi
fi

# ---- verify ----------------------------------------------------------------
say ""
if VER="$("$TARGET" --version 2>/dev/null)"; then
  ok "$VER is working ($INSTALLED_MODE mode)"
else
  err "the installed file did not run - please report at $REPO/issues"
  exit 1
fi

"$TARGET" doctor --no-net >/dev/null 2>&1 && ok "wormcroc doctor --no-net passed" || warn "wormcroc doctor --no-net reported warnings (run 'wormcroc doctor' for details)"

# ---- URL handler -----------------------------------------------------------
if [ "${WORMCROC_NO_HANDLER:-0}" != "1" ]; then
  if [ "$IS_TERMUX" = "1" ]; then
    TERMUX_CONSENT=0
    if [ "${WORMCROC_TERMUX_EXTERNAL_APPS:-0}" = "1" ]; then
      TERMUX_CONSENT=1
    elif [ -t 0 ]; then
      printf '   Enable allow-external-apps = true in ~/.termux/termux.properties for one-scan QR links? [y/N] '
      read -r ans || ans="n"
      case "$ans" in
        [Yy]*) TERMUX_CONSENT=1 ;;
      esac
    fi
    if [ "$TERMUX_CONSENT" = "1" ]; then
      if "$TARGET" register-handler --termux-consent >/dev/null 2>&1; then
        ok "registered wormcroc:// URL handler (Termux)"
      else
        warn "could not register wormcroc:// URL handler on Termux (run 'wormcroc register-handler --termux-consent' later)"
      fi
    else
      if "$TARGET" register-handler >/dev/null 2>&1; then
        ok "registered wormcroc:// URL handler (Termux)"
      else
        warn "could not register wormcroc:// URL handler on Termux (run 'wormcroc register-handler' later)"
      fi
      say "   note: to open wormcroc:// links from a browser/camera on Termux, set"
      say "         allow-external-apps = true in ~/.termux/termux.properties"
      say "         (or run: wormcroc register-handler --termux-consent)"
    fi
  else
    if "$TARGET" register-handler >/dev/null 2>&1; then
      ok "registered wormcroc:// URL handler"
    else
      warn "could not register wormcroc:// URL handler (headless/no desktop? run 'wormcroc register-handler' later)"
    fi
  fi
fi

say "  ------------------------------------------------------------"
say "  done.  start with:  wormcroc"
say "  docs: $REPO"
say ""
