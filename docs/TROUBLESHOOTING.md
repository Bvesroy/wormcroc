# Troubleshooting

Run `wormcroc doctor` first (or `wormcroc doctor --no-net` when offline). It checks your platform, Python version, installed engines (`croc` / `magic-wormhole`), `segno`, clipboard tool, config file, relay reachability, and mirror reachability.

---

## 1. Missing transfer engines (`croc` / `magic-wormhole`)

**Symptom:** `neither croc nor magic-wormhole is installed` or `requested engine is not installed`.

Install at least one engine for your platform:

| Platform | `croc` | `magic-wormhole` |
|---|---|---|
| **macOS** | `brew install croc` | `brew install magic-wormhole` |
| **Linux** | `curl https://getcroc.schollz.com \| bash` | `pipx install magic-wormhole` |
| **Windows** | `winget install schollz.croc` | `pip install magic-wormhole` |
| **Android Termux** | `pkg install croc` | `pkg install rust binutils libffi openssl && pip install magic-wormhole` |

If you want `wormcroc` to always use the engine you have without prompting:

```sh
wormcroc config set preferred_engine croc      # or wormhole
```

---

## 2. Missing Python or PEP 668 (`externally-managed-environment`)

**Symptom:** Python 3.8+ is not found, or `pip install segno` fails with `error: externally-managed-environment`.

- **Recommended fix:** Re-run the official installer (`install.sh` or `install.ps1`). On platforms without a standalone binary, it automatically creates an isolated virtual environment at `~/.local/share/wormcroc/venv` (or `%LOCALAPPDATA%\wormcroc\venv` on Windows) and installs `segno` inside it — avoiding PEP 668 system-Python errors.
- **Install Python 3.8+ manually if needed:**
  - macOS: `brew install python3`
  - Debian / Ubuntu: `sudo apt update && sudo apt install -y python3 python3-venv`
  - Fedora: `sudo dnf install -y python3`
  - Arch: `sudo pacman -S python`
  - Termux: `pkg install python`
  - Windows: `winget install Python.Python.3.12`

---

## 3. Command not found after install

**Symptom:** `wormcroc: command not found` right after running `install.sh` or `install.ps1`.

- Open a **new** terminal window so your updated `PATH` is loaded.
- On macOS/Linux/WSL, if you use a custom shell or `WORMCROC_NO_PATH=1`, add `~/.local/bin` to your `PATH`:
  ```sh
  export PATH="$HOME/.local/bin:$PATH"
  ```
- On Windows, verify `%LOCALAPPDATA%\wormcroc` is in your User `PATH` environment variable.

---

## 4. Termux storage permissions

**Symptom:** Termux cannot read `/sdcard` or `~/storage/shared/Download`.

Run once inside Termux and grant the Android storage permission prompt:

```sh
termux-setup-storage
```

Afterwards, `wormcroc` automatically uses `~/storage/shared/Download` as the default receive directory and can send files from `~/storage/shared/...`.

---

## 5. Windows PowerShell execution policy

**Symptom:** `install.ps1` or `wormcroc.ps1` fails with `running scripts is disabled on this system`.

1. Allow local/signed scripts for the current user:
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
   ```
2. Or run `wormcroc` directly via Python or the `.cmd` shim:
   ```powershell
   python "$env:LOCALAPPDATA\wormcroc\wormcroc.py" --version
   ```

---

## 6. Relay firewalls & stalled transfers

**Symptom:** `wormcroc doctor` reports a relay unreachable, or a transfer stalls at `0%`.

- **Corporate / restrictive firewall:** One engine's relay port may be blocked while the other is open. Switch engines:
  ```sh
  wormcroc send --wormhole file.pdf
  # or
  wormcroc send --croc file.pdf
  ```
- **Symmetric NAT on both peers:** `croc` and `magic-wormhole` automatically fall back from direct peer-to-peer to their relay server. Give it a few seconds to complete the relay handshake.

---

## 7. Clipboard tools not working

**Symptom:** `wormcroc doctor` reports no clipboard tool found, or codes are not copied automatically.

`wormcroc` uses your OS clipboard utility:

- **macOS:** `pbcopy` (built-in)
- **Windows:** `clip` (built-in)
- **Linux (Wayland):** install `wl-clipboard` (`wl-copy`)
- **Linux (X11):** install `xclip` or `xsel`
- **Termux:** install `termux-api` (`pkg install termux-api`) and the Termux:API companion app

You can always copy the code printed in the terminal box manually if no clipboard helper is available.

---

## 8. QR code scanning & generation issues

**Symptom:** `segno is not installed` or phone camera won't scan the terminal QR code.

- **Missing `segno`:**
  - If using the installer's venv, re-run `install.sh` / `install.ps1`.
  - If using single-file `wormcroc.py` manually, run `pip install segno` (or `pipx inject ... segno`).
- **Phone camera can't read terminal QR:**
  - Increase terminal font line-height/zoom slightly, or ensure your terminal uses a crisp monospace font without ligature distortion.
  - Open the exported SVG or PNG file directly from `~/.local/share/wormcroc/qr/` (or `%LOCALAPPDATA%\wormcroc\qr\`), or pass `--qr-png` to save a high-contrast PNG.
- **Scanning a `magic-wormhole` QR opens text, not a browser link:**
  - This is intentional. `magic-wormhole` has no browser receiver, so `wormcroc` encodes the raw code (`4-purple-horse`) rather than a fake URL.

---

## 9. Short-link errors (Shlink / YOURLS)

**Symptom:** `short-link failed (...), falling back to canonical URL`.

- Verify your configuration with `wormcroc config list`:
  - `shortlink.provider` must be `shlink` or `yourls`.
  - `shortlink.endpoint` must include `https://` (e.g. `https://s.example.com`).
  - `shortlink.api_key` must be a valid Shlink REST v3 API key or YOURLS signature token.
- Test connectivity to your endpoint (`curl -I https://s.example.com`).
- Remember: `wormcroc` intentionally falls back to `https://getcroc.com/?code=...` on any shortener error so transfers are never blocked, and it never shortens `magic-wormhole` codes.

---

## 10. Mirror fallback & SHA-256 verification failures

**Symptom:** GitHub is blocked/unreachable, or `wormcroc update` / installer reports a checksum mismatch.

- **Automatic fallback:** Both `install.sh` / `install.ps1` and `wormcroc update` automatically try GitHub first and fall back to the GitLab mirror (`https://gitlab.com/Bvesroy/wormcroc/-/raw/main`).
- **Custom mirror:** Point to your own mirror or local server:
  ```sh
  WORMCROC_MIRROR_URL="https://gitlab.com/Bvesroy/wormcroc/-/raw/main" wormcroc update
  ```
- **Checksum mismatch:** Never bypass SHA-256 verification on untrusted networks. A mismatch usually means a captive portal, proxy HTML error page, or truncated download. Retry on a clean connection or test mirror reachability with `wormcroc doctor`.
- **Automatic rollback:** If `wormcroc update` downloads a file that fails syntax or `--version` checks, it automatically restores `wormcroc.py.bak`.
