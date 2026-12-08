# wormcroc

**One command for [croc](https://github.com/schollz/croc) and [magic-wormhole](https://github.com/magic-wormhole/magic-wormhole) — with drag & drop, scannable QR codes, optional short links, safe receiving, and mirror fallback across macOS, Linux, Windows, WSL, and Termux.**

```sh
wormcroc send ~/Downloads/report.pdf
```

```
  wormcroc · croc  →  report.pdf (30.5 MB)

  ┌───────────────────────┐
  │  hence-antique-color  │
  └───────────────────────┘
  code copied to your clipboard (pbcopy)

  On the other machine, run:
    wormcroc get hence-antique-color
  Or open in a browser:
    https://getcroc.com/?code=hence-antique-color
```

On the receiving machine:

```sh
wormcroc get hence-antique-color
```

`wormcroc` is a lightweight wrapper that gives both peer-to-peer transfer engines the same verbs, repairs file paths mangled by terminal drag-and-drop, auto-detects which engine a code belongs to, generates terminal/SVG/PNG QR codes locally, and lands incoming files safely in your Downloads folder without silent overwrites.

---

## Install

### macOS / Linux / WSL / Termux (one-line installer)

```sh
curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh
```

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex
```

Open a **new** terminal afterwards so the `PATH` change takes effect.

### How the installer works

1. Detects your OS and CPU architecture (`amd64` / `arm64`).
2. Downloads `SHA256SUMS` and verifies every file's SHA-256 checksum before installing (never installs incomplete or corrupted downloads).
3. Falls back automatically from **GitHub** to the **GitLab mirror** if GitHub is unreachable.
4. Installs a standalone release binary when available for your platform, or sets up an isolated Python virtual environment (`~/.local/share/wormcroc/venv` on Unix, `%LOCALAPPDATA%\wormcroc\venv` on Windows) with `segno` for QR code generation.
5. Checks for `croc` and `magic-wormhole` and offers to install an engine if none is present.

### Installer environment variables

| Variable | Effect |
|---|---|
| `WORMCROC_MIRROR_URL` | Override the primary download base URL (checked before GitHub and GitLab). |
| `WORMCROC_BIN` | Override the install directory (default: `~/.local/bin`, `$PREFIX/bin` on Termux, `%LOCALAPPDATA%\wormcroc` on Windows). |
| `WORMCROC_NO_PATH` | Set to `1` to skip modifying shell profile / `PATH` files. |
| `WORMCROC_INSTALL_ENGINES` | Non-interactive engine install choice: `croc`, `wormhole`, `both`, or `none`. |

### Manual install (single file, no script)

```sh
curl -fsSLO https://raw.githubusercontent.com/Bvesroy/wormcroc/main/wormcroc.py
chmod +x wormcroc.py && mv wormcroc.py ~/.local/bin/wormcroc
```

*(For QR code support in manual single-file mode, install `segno`: `pip install segno`.)*

---

## Platform Compatibility Matrix

| Platform | Architecture | Standalone Binary | Python Mode (3.8+) | Notes |
|---|---|---|---|---|
| **macOS** (Apple Silicon) | `arm64` | Yes | Yes | `brew install croc magic-wormhole` |
| **macOS** (Intel) | `amd64` (`x86_64`) | Yes | Yes | `brew install croc magic-wormhole` |
| **Linux** | `amd64` (`x86_64`) | Yes | Yes | Isolated venv avoids PEP 668 errors |
| **Linux** | `arm64` (`aarch64`) | Yes | Yes | Isolated venv avoids PEP 668 errors |
| **Windows** | `amd64` (`x86_64`) | Yes | Yes | PowerShell `install.ps1` |
| **WSL** (Windows Subsystem for Linux) | `amd64` / `arm64` | Yes | Yes | Uses Linux installer (`install.sh`) |
| **Android Termux** | `arm64` / `arm` | — | Yes | `pkg install python croc`; run `termux-setup-storage` for `/sdcard` |

---

## Engine Selection & Persistent Configuration

When both `croc` and `magic-wormhole` are installed, `wormcroc` defaults to `preferred_engine = "ask"`:

- In interactive sessions (`wormcroc`, drag-and-drop, or `wormcroc send` in a terminal), it prompts you to choose between `[1] croc` and `[2] magic-wormhole` instead of silently forcing one engine.
- If only one engine is installed, it uses that engine automatically.
- You can always override per command with `--croc` or `--wormhole`.

### Persistent configuration (`wormcroc config`)

Settings are stored in `~/.config/wormcroc/config.json` (or `%APPDATA%\wormcroc\config.json` on Windows, overrideable via `WORMCROC_CONFIG`).

```sh
wormcroc config list                                  # show all settings
wormcroc config get preferred_engine                  # read a single key
wormcroc config set preferred_engine croc             # ask | croc | wormhole
wormcroc config set default_receive_dir ~/Transfers   # default destination for get
wormcroc config set overwrite_policy rename           # rename | ask | overwrite | skip
wormcroc config set qr_auto true                      # auto-print QR on send
wormcroc config set qr_format svg                     # svg | png | both
wormcroc config reset                                 # restore defaults
```

---

## Drag & Drop

Run `wormcroc` with no arguments and drag files or folders straight into the terminal:

```
  wormcroc › /Users/me/Invoices/Q3\ report.pdf
```

`wormcroc` normalizes backslash escapes, single/double quotes, PowerShell `& '...'` wrappers, `file://` URIs, `$HOME`, and multiple dropped paths at once (automatically zipping multiple files when sending with `magic-wormhole`). If a path has a typo, `wormcroc` suggests the closest match instead of crashing.

---

## QR Code Sharing & Receiving

`wormcroc` generates scannable QR codes **100% locally** using the open-source Python [`segno`](https://pypi.org/project/segno/) library — transfer codes are never sent to external QR-code websites.

```sh
wormcroc send report.pdf --qr           # print terminal QR + save SVG
wormcroc send report.pdf --qr-png       # print terminal QR + save PNG
wormcroc send report.pdf --no-qr        # suppress auto-QR for this transfer
wormcroc qr hence-antique-color         # generate QR for an existing code
wormcroc qr 4-purple-horse --png out.png --no-terminal
```

### croc QR vs. magic-wormhole QR

| Engine | QR Payload | What happens when scanned |
|---|---|---|
| **croc** | `https://getcroc.com/?code=<code_phrase>` (or your `--short-link` URL) | Opens the `getcroc.com` browser receiver or lets a mobile app extract the code |
| **magic-wormhole** | `<code_phrase>` (raw code) | Copies/displays the exact wormhole code; `wormcroc` never invents a fake browser URL for wormhole |

Exported SVG and PNG files are saved to `~/.local/share/wormcroc/qr/` (or `%LOCALAPPDATA%\wormcroc\qr\` on Windows) unless overridden by `qr_export_dir` or `--svg`/`--png`.

---

## Automatic Short Links (Shlink & YOURLS)

For `croc` transfers, `wormcroc` can shorten the `https://getcroc.com/?code=...` browser link using your own **Shlink** or **YOURLS** instance:

```sh
# Configure Shlink
wormcroc config set shortlink.provider shlink
wormcroc config set shortlink.endpoint https://s.example.com
wormcroc config set shortlink.api_key YOUR_SHLINK_API_KEY
wormcroc config set shortlink.domain s.example.com      # optional

# Or configure YOURLS
wormcroc config set shortlink.provider yourls
wormcroc config set shortlink.endpoint https://sho.rt
wormcroc config set shortlink.api_key YOUR_YOURLS_SIGNATURE
```

Then shorten on demand or automatically:

```sh
wormcroc send report.pdf --short-link
# or enable globally:
wormcroc config set shortlink.auto true
```

Environment variables `WORMCROC_SHORTLINK_PROVIDER`, `WORMCROC_SHORTLINK_ENDPOINT`, `WORMCROC_SHORTLINK_TOKEN`, and `WORMCROC_SHORTLINK_DOMAIN` override the saved config.

> [!WARNING]
> **Transfer codes are credentials.** Anyone who can read the short link or your shortener's click logs can derive the transfer key. Only use a shortener you trust, and avoid `--short-link` for sensitive files.
>
> - **Fallback behavior:** If the shortener is unconfigured, unreachable, times out, or returns an error, `wormcroc` warns and falls back cleanly to the canonical `https://getcroc.com/?code=...` link so your transfer is never blocked.
> - **magic-wormhole:** `wormcroc` never sends `magic-wormhole` codes to a URL shortener.

---

## Better Receiving Workflow

Receiving a file (`wormcroc get <code>` or pasting a bare code) is designed to be predictable and safe:

1. **Destination selection:**
   - Explicit `-o DIR` / `--out DIR` always wins.
   - Non-interactive `wormcroc get <code>` uses `default_receive_dir` (which defaults to `~/Downloads`, or `~/storage/shared/Download` on Termux).
   - Interactive mode (`wormcroc` menu → Receive) lets you pick `[1]` Default downloads, `[2]` Current directory, or `[3]` Custom directory.
   - The absolute destination path is printed before the transfer starts.
2. **Safe staging & collision handling:**
   - Incoming files land in a temporary staging directory inside the destination first, so interrupted transfers never leave partial files or overwrite existing data.
   - On completion, files are moved into place according to `overwrite_policy` (`rename` by default → `report (1).pdf`, or `ask` / `overwrite` / `skip`). Override per command with `--rename`, `--ask`, `--overwrite`, or `--skip`.

---

## Updating & Mirror Fallback

```sh
wormcroc update
```

- Checks **GitHub** (`raw.githubusercontent.com/Bvesroy/wormcroc/main`) first and falls back to the **GitLab mirror** (`gitlab.com/Bvesroy/wormcroc/-/raw/main`) or `WORMCROC_MIRROR_URL` if set.
- Verifies `SHA256SUMS` before replacing the executable.
- Validates Python syntax and runs a `--version` smoke test after replacing; automatically rolls back from `.bak` if anything fails.

---

## Complete CLI Reference

```
wormcroc                              Interactive menu (drag & drop lives here)
wormcroc <path>                       Shorthand: send file or folder
wormcroc <code>                       Shorthand: receive (engine auto-detected)
wormcroc https://getcroc.com/?code=…  Shorthand: receive via croc URL

wormcroc send <paths...>              Send files or a folder
  --croc / --wormhole                 Force transfer engine
  --text "message"                    Send a short text message
  --code <phrase>                     Use a custom transfer code
  --qr / --no-qr                      Print terminal QR + save SVG
  --qr-png                            Also save QR as PNG
  --short-link                        Shorten croc browser URL (Shlink/YOURLS)

wormcroc get <code>                   Receive transfer (auto-detects engine)
  -o, --out DIR                       Receive into DIR
  --croc / --wormhole                 Force transfer engine
  --rename / --ask / --overwrite / --skip
                                      Filename collision policy

wormcroc qr <code>                    Generate QR code for an existing code
  --engine croc|wormhole              Override engine detection
  --svg PATH / --png PATH             Custom output file path
  --no-terminal                       Skip terminal QR output

wormcroc config list                  Show current configuration
wormcroc config get <key>             Get a config value (supports dotted keys)
wormcroc config set <key> <value>     Set a config value
wormcroc config reset                 Reset configuration to defaults

wormcroc doctor [--no-net]            Check engines, segno, clipboard, relays, mirrors
wormcroc update [--force]             Self-update with SHA-256 & mirror fallback
wormcroc --version                    Print wormcroc version
```

---

## Security Notes

- **End-to-end encrypted:** Neither `croc` nor `magic-wormhole` uploads your files to cloud storage. Files transfer directly between peers (or as encrypted ciphertext through a relay if NAT traversal requires it) using PAKE-derived keys from the transfer code.
- **No command-line secret leaks:** On `croc` 11.7+, `wormcroc` passes codes via `CROC_SECRET` instead of command-line arguments so codes do not linger in shell history or process lists.
- **No external QR leaks:** QR codes are generated offline with `segno`.
- **Verified updates:** Both `install.sh` / `install.ps1` and `wormcroc update` verify `SHA256SUMS` before installing.
- **Zero telemetry:** `wormcroc` never phones home; network calls are limited to the transfer engines, `wormcroc update`, `wormcroc doctor` (unless `--no-net`), and your configured short-link server when requested.

---

## Documentation & Troubleshooting

- **[Troubleshooting Guide](docs/TROUBLESHOOTING.md)** — fixes for missing engines, Python/venv issues, Termux storage, Windows execution policy, firewalls, clipboard tools, QR scanning, short links, and mirror fallback.
- **[GitLab Mirror Setup](docs/GITLAB_MIRROR.md)** — one-time maintainer guide for configuring GitHub → GitLab repository and release mirroring.

## License

MIT — see [LICENSE](LICENSE). `croc` and `magic-wormhole` are separate projects under their own licenses.
