# wormcroc

**One unified CLI for P2P, LAN, and relay file transfers — combining `croc`, `magic-wormhole`, `LocalSend v2`, `lightning-p2p`, and `fsend`, plus optional `Syncthing` sync and `FilePizza` browser gateway, with intelligent auto-routing, BLAKE3 verification, checkpointed resume, drag & drop, scannable QR deep links, and mirror fallback across macOS, Linux, Windows, WSL, and Termux.**

```sh
wormcroc send ~/Downloads/report.pdf
```

```
  wormcroc · croc  →  report.pdf (30.5 MB)
  Selected: croc | Reason: Selected croc (score 84.0): croc (relay/P2P, native folder & resume support)

  ┌───────────────────────┐
  │  hence-antique-color  │
  └───────────────────────┘
  code copied to your clipboard (pbcopy)

  On the other machine, run:
    wormcroc get hence-antique-color
  Or scan the QR code / open:
    wormcroc://receive?engine=croc&code=hence-antique-color&v=1
```

On the receiving machine:

```sh
wormcroc get hence-antique-color
```

`wormcroc` 3.0 wraps five one-shot transfer engines and two companion integrations under a single command surface, repairs file paths mangled by terminal drag-and-drop, evaluates the best route automatically (`--engine auto`), verifies integrity with BLAKE3 (or BLAKE2b fallback) + SHA-256, tracks transfers in a local SQLite WAL checkpoint store, generates terminal/SVG/PNG QR codes locally, and lands incoming files safely in your Downloads folder without silent overwrites.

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

### npm (Node.js 14+ + Python 3.8+)

```sh
npm install -g wormcroc
# or run without installing globally:
npx wormcroc
```

**Termux:** `pkg install nodejs` first, then `npm install -g wormcroc`. On Termux the npm `postinstall` (and, as a fallback, the first `wormcroc` run) automatically installs Python via `pkg install -y python` and creates an isolated venv with `segno` at `$PREFIX/share/wormcroc/venv`, so the npm package works standalone. Set `WORMCROC_NO_AUTO_INSTALL=1` to opt out of this auto-provisioning.

### Optional: BLAKE3 hardware-accelerated hashing

```sh
pip install "wormcroc[blake3]"
# or: pip install blake3
```

*(If `blake3` is not installed, `wormcroc` transparently falls back to stdlib `blake2b` + `sha256` and reports the exact algorithm used.)*

### How the installer works

1. Detects your OS and CPU architecture (`amd64` / `arm64`).
2. Downloads `SHA256SUMS` and verifies every file's SHA-256 checksum before installing (never installs incomplete or corrupted downloads).
3. Falls back automatically from **GitHub** to the **GitLab mirror** if GitHub is unreachable.
4. Installs a standalone release binary when available for your platform, or sets up an isolated Python virtual environment (`~/.local/share/wormcroc/venv` on Unix, `%LOCALAPPDATA%\wormcroc\venv` on Windows) with `segno` for QR code generation.
5. Checks for `croc` and `magic-wormhole` and offers to install an engine if none is present.
6. Registers the `wormcroc://` URL handler (unless `WORMCROC_NO_HANDLER=1`; Termux requires explicit consent via `--termux-consent` or `WORMCROC_TERMUX_EXTERNAL_APPS=1`).

### Installer environment variables

| Variable | Effect |
|---|---|
| `WORMCROC_MIRROR_URL` | Override the primary download base URL (checked before GitHub and GitLab). |
| `WORMCROC_BIN` | Override the install directory (default: `~/.local/bin`, `$PREFIX/bin` on Termux, `%LOCALAPPDATA%\wormcroc` on Windows). |
| `WORMCROC_NO_PATH` | Set to `1` to skip modifying shell profile / `PATH` files. |
| `WORMCROC_INSTALL_ENGINES` | Non-interactive engine install choice: `croc`, `wormhole`, `both`, or `none`. |
| `WORMCROC_NO_HANDLER` | Set to `1` to skip `wormcroc://` URL handler registration. |
| `WORMCROC_TERMUX_EXTERNAL_APPS` | Set to `1` on Termux to consent to `allow-external-apps = true` in `~/.termux/termux.properties`. |
| `WORMCROC_NO_AUTO_INSTALL` | Set to `1` on Termux to disable auto-provisioning of Python/venv/segno by the npm `postinstall` and the `wormcroc` shim (you then manage Python yourself, e.g. `pkg install python`). |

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

## 3.0 Adapter & Capability Matrix

WORMCROC 3.0 separates **one-shot transfer engines** (`kind="transfer"`), **persistent sync services** (`kind="sync"`), and **browser gateways** (`kind="gateway"`). Run `wormcroc engines` (or `wormcroc engines --json`) to inspect live availability on your machine.

| Integration | Kind | License | Transport / Binary | Key Capabilities |
|---|---|---|---|---|
| **LocalSend v2** (`localsend`) | `transfer` | MIT | Native Python HTTP + UDP `224.0.0.167:53317` (zero external binaries) | `direct_p2p`, `lan`, `offline`, `multi_recipient`, `integrity` (SHA-256) |
| **Lightning P2P** (`lightning`) | `transfer` | Apache-2.0 | `lightning-p2p` (Rust / `iroh` QUIC) | `direct_p2p`, `relay_fallback`, `lan`, `quic`, `chunking`, `parallelism`, `integrity` (BLAKE3) |
| **fsend** (`fsend`) | `transfer` | MIT | `fsend` (QUIC direct P2P; replaces archived `quic-send`) | `direct_p2p`, `lan`, `offline`, `quic`, `parallelism`, `integrity` |
| **croc** (`croc`) | `transfer` | MIT | `croc` (`CROC_SECRET` env on >= 11.7.0) | `direct_p2p`, `relay_fallback`, `lan`, `offline`, `chunking`, `parallelism`, `resume`, `qr_handoff`, `integrity` |
| **Magic Wormhole** (`wormhole`) | `transfer` | MIT | `wormhole` (auto-zips multi-file sends) | `direct_p2p`, `relay_fallback`, `lan`, `qr_handoff`, `integrity` |
| **Syncthing** (`syncthing`) | `sync` | MPL-2.0 | `syncthing` CLI + `127.0.0.1:8384` REST API | Continuous folder sync (`status`, `folders`, `pause`, `resume`); never used for one-shot `send`/`get` |
| **FilePizza v2** (`filepizza`) | `gateway` | BSD-3-Clause | WebRTC browser gateway (`deploy/filepizza/docker-compose.yml`) | `browser_receive`, `direct_p2p`, `chunking`, `multi_recipient`, `qr_handoff` |

---

## Intelligent Auto-Routing

When you pass `--engine auto` or `--to <host-or-device>`, `wormcroc` runs `evaluate_routes(...)` across all five transfer engines and explains why it chose the winner:

```sh
wormcroc send archive.tar.gz --engine auto
wormcroc send archive.tar.gz --to 192.168.1.42
wormcroc send archive.tar.gz --offline
wormcroc send archive.tar.gz --engine auto --priority high --json
```

Routing factors:
- **Availability:** Checks live `AdapterRegistry` availability (`localsend` is always available natively; external binaries are checked on `PATH`).
- **LAN vs. WAN:** Private, loopback, link-local, `.local` mDNS hosts, and hosts reachable on LocalSend port `53317` favor `localsend` and QUIC engines (`lightning`, `fsend`). Non-LAN / code-only rendezvous favors relay-capable engines (`croc`, `lightning`, `wormhole`).
- **Constraints:** `--offline` boosts `localsend`/`fsend`/`lightning`/`croc` and penalizes internet-dependent `wormhole`; `require_resume` boosts `croc`; large files (`>= 50 MiB`) favor resume-capable and QUIC engines.
- **Measured benchmarks:** Stored results from `wormcroc benchmark` boost faster engines.

---

## LocalSend LAN Transfers & Device Discovery

WORMCROC 3.0 includes a native Python implementation of **LocalSend Protocol v2** (HTTP REST `/api/localsend/v2/*` + UDP multicast `224.0.0.167:53317`), requiring no external binaries:

```sh
wormcroc discover --timeout 2.0         # scan LAN via LocalSend multicast & OS mDNS
wormcroc devices                         # list known & trusted devices
wormcroc device trust <device_id>        # explicitly trust a device fingerprint
wormcroc device revoke <device_id>       # revoke device trust
wormcroc send photo.jpg --engine localsend --to 192.168.1.42
```

Discovered devices are **never auto-trusted** (`trusted=False` by default). Incoming LocalSend uploads enforce path-traversal protection, SHA-256 digest verification, and atomic `*.part` -> `os.replace` writes.

---

## Companion Integrations: Syncthing & FilePizza

### Syncthing (Persistent Folder Sync)

```sh
wormcroc sync status
wormcroc sync folders
wormcroc sync pause <folder_id>
wormcroc sync resume <folder_id>
```

### FilePizza v2 (Browser WebRTC Gateway)

```sh
wormcroc gateway status
wormcroc gateway up                      # starts deploy/filepizza/docker-compose.yml
wormcroc gateway down
```

---

## Integrity Verification, Benchmarks, Queue & Daemon

### BLAKE3 / SHA-256 File Verification (`verify`)

```sh
wormcroc verify ~/Downloads/report.pdf
wormcroc verify ~/Downloads/report.pdf --json
```

Streams files in 1 MiB blocks (never loading entire files into RAM), computing BLAKE3 (when `blake3` is installed, else `blake2b` fallback) alongside SHA-256. Chunked transfers use `ChunkManifest` + `ChunkVerifier` (`4 MiB` chunks by default) with `*.part` -> `os.replace` atomic reconstruction and 7 conflict policies (`skip`, `rename`, `replace`, `keep_both`, `compare_hash`, `resume_partial`, `detect_identical`).

### Real Loopback & I/O Benchmarks (`benchmark`)

```sh
wormcroc benchmark --size 10MB
wormcroc benchmark --all --size 100MB --json
```

Measures deterministic local disk write+fsync/read throughput, BLAKE3/SHA-256 hashing speed, peak RSS RAM, CPU time, and real LocalSend v2 HTTP loopback transfer speed, persisting results to SQLite (`benchmark_results`).

### Persistent Transfer Queue & History

```sh
wormcroc queue                           # list queued/active transfers by priority
wormcroc pause <transfer_id>
wormcroc resume <transfer_id>
wormcroc cancel <transfer_id>
wormcroc history                         # view past transfers
wormcroc history search report.pdf       # search history
wormcroc history export --out hist.json  # export history (JSON or CSV)
```

### Background Daemon

```sh
wormcroc daemon start
wormcroc daemon status
wormcroc daemon stop
```

Runs a bounded worker pool (`ThreadPoolExecutor(max_workers=2)` by default) and an authenticated local-only API (Unix domain socket `~/.local/share/wormcroc/wormcroc.sock` with `0600` permissions, or `127.0.0.1` HTTP JSON API requiring a `0600` bearer token in `~/.local/share/wormcroc/daemon.token`). Never binds to `0.0.0.0` by default.

---

## Engine Selection & Persistent Configuration

When both `croc` and `magic-wormhole` are installed and `--engine` is not specified, `wormcroc` defaults to `preferred_engine = "ask"` in interactive terminals and prompts you to choose instead of silently forcing one engine.

Settings are stored in `~/.config/wormcroc/config.json` (or `%APPDATA%\wormcroc\config.json` on Windows, overrideable via `WORMCROC_CONFIG`):

```sh
wormcroc config list                                  # show all settings
wormcroc config get preferred_engine                  # read a single key
wormcroc config set preferred_engine croc             # ask | croc | wormhole | auto
wormcroc config set default_receive_dir ~/Transfers   # default destination for get
wormcroc config set overwrite_policy rename           # rename | ask | overwrite | skip
wormcroc config set qr_auto true                      # auto-print QR on send
wormcroc config set qr_format svg                     # svg | png | both
wormcroc config set qr_mode uri                       # uri | https | raw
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

## QR Code Sharing & One-Scan Deep Links

`wormcroc` generates scannable QR codes **100% locally** using [`segno`](https://pypi.org/project/segno/) — transfer codes are never sent to external QR-code websites.

```sh
wormcroc send report.pdf --qr           # print terminal QR + save SVG
wormcroc send report.pdf --qr-png       # print terminal QR + save PNG
wormcroc send report.pdf --no-qr        # suppress auto-QR for this transfer
wormcroc qr hence-antique-color         # generate QR for an existing code
wormcroc qr 4-purple-horse --png out.png --no-terminal
```

By default (`qr_mode = "uri"`), QR codes encode a strict `wormcroc://receive?engine=<engine>&code=<code>&v=1` deep link that opens your terminal and runs `wormcroc get` automatically when scanned. You can also configure an HTTPS fallback landing page (`web/index.html` + `web/server.py`) via `landing_url` or `WORMCROC_LANDING_URL`, or switch to `qr_mode = "raw"`.

See **[One-Scan QR Deep-Link Specification](docs/ONE_SCAN_QR.md)** for full URI grammar, security allowlists, OS handler registration (`register-handler`, `handler-status`, `handle-uri`, `launch-uri`), and iOS limitations.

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
wormcroc wormcroc://receive?...       Shorthand: handle deep-link URI
wormcroc https://getcroc.com/?code=…  Shorthand: receive via croc URL

wormcroc send <paths...>              Send files or a folder
  --engine auto|croc|wormhole|lightning|fsend|localsend
  --croc / --wormhole                 Force transfer engine
  --to DEVICE_OR_HOST                 Target host or discovered device
  --offline                           Prefer offline/LAN-capable engines
  --priority critical|high|normal|low Queue priority
  --text "message"                    Send a short text message
  --code, --custom-code <phrase>      Optional custom receiving code (croc / wormhole)
  --code-prefix <prefix>              Optional prefix for generated receiving code
  --qr / --no-qr                      Print terminal QR + save SVG
  --qr-png                            Also save QR as PNG
  --short-link                        Shorten croc browser URL (Shlink/YOURLS)
  --json                              Machine-readable JSON output

wormcroc get <code>                   Receive transfer (auto-detects engine)
  -o, --out DIR                       Receive into DIR
  --croc / --wormhole                 Force transfer engine
  --rename / --ask / --overwrite / --skip

wormcroc engines [--json]             Show 3.0 adapter capability matrix
wormcroc verify <file> [--json]       Stream-verify BLAKE3/BLAKE2b + SHA-256
wormcroc benchmark [--all] [--size 10MB|100MB|1GB] [--json]
wormcroc discover [--timeout 2.0] [--json]
wormcroc devices [--json]             List known & trusted devices
wormcroc device trust|revoke <id>     Manage device trust
wormcroc queue                        List queued transfers
wormcroc pause|resume|cancel <id>     Control queued transfers
wormcroc history [search QUERY | export [--out PATH]]
wormcroc sync status|folders|pause|resume <folder_id>
wormcroc gateway status|up|down       Manage optional FilePizza gateway
wormcroc daemon start|stop|status     Manage background transfer daemon
wormcroc relay status|check           Probe croc/wormhole/custom relays

wormcroc qr <code> [--engine ...] [--mode uri|https|raw] [--svg PATH] [--png PATH] [--no-terminal]
wormcroc code [PHRASE] [--croc|--wormhole|--both] [--prefix PREFIX] [--qr] [--json]
wormcroc handle-uri <uri>             Validate & execute a wormcroc:// receive URI
wormcroc launch-uri <uri>             Open a terminal & run handle-uri
wormcroc register-handler [--termux-consent]
wormcroc handler-status
wormcroc config list|get|set|reset
wormcroc doctor [--no-net] [--engines]
wormcroc update [--force]
wormcroc --version
```

---

## Security Model

- **End-to-end encrypted transports:** `croc`, `magic-wormhole`, `lightning-p2p`, `fsend`, and `Syncthing` use PAKE or TLS 1.3/QUIC encryption. LocalSend v2 supports HTTPS/TLS and uses plain HTTP only when configured for trusted LAN/loopback.
- **No command-line secret leaks:** On `croc` 11.7+, `wormcroc` passes codes via `CROC_SECRET` instead of command-line arguments. `redact_secrets()` scrubs tokens and codes from logs.
- **Persistent device identity & explicit trust:** Local identity is stored in `~/.config/wormcroc/identity.json` with `0600` permissions. Discovered LAN/mDNS devices are never auto-trusted; trust is recorded explicitly in SQLite `trusted_devices`.
- **Expiring single-use invitations:** `create_invitation` / `validate_invitation` / `consume_invitation` enforce TTL, recipient binding, and replay rejection.
- **Path-traversal & symlink defense:** `validate_destination_path()` and LocalSend's HTTP receiver reject `../`, absolute paths, null bytes, and symlink escapes outside the destination directory.
- **Authenticated local daemon:** `daemon.py` binds only to a `0600` Unix socket or `127.0.0.1` with a `0600` bearer token (rejecting `0.0.0.0`).
- **Strict deep-link allowlist:** `parse_receive_uri()` enforces allowlisted schemes, engines, keys, and code regexes with zero shell interpolation.
- **Verified updates & zero telemetry:** Both installers and `wormcroc update` verify `SHA256SUMS`; `wormcroc` never phones home.

---

## Documentation & Reports

- **[Architecture v3](docs/ARCHITECTURE_V3.md)** — Mermaid diagrams for intelligent routing, checkpointed chunk recovery, and the adapter/security architecture.
- **[One-Scan QR Deep-Link Spec](docs/ONE_SCAN_QR.md)** — `wormcroc://` URI specification, OS URL handlers, and HTTPS fallback.
- **[Troubleshooting Guide](docs/TROUBLESHOOTING.md)** — fixes for missing engines, Python/venv issues, Termux storage, Windows execution policy, firewalls, clipboard tools, QR scanning, short links, and mirror fallback.
- **[GitLab Mirror Setup](docs/GITLAB_MIRROR.md)** — maintainer guide for GitHub → GitLab mirroring.
- **[Self-Hosted Relays](deploy/relay/docker-compose.yml)** & **[FilePizza Gateway](deploy/filepizza/docker-compose.yml)** — resource-limited Docker Compose stacks.
- **[Implementation Report](reports/IMPLEMENTATION_REPORT.md)** — 28-phase status, external evaluations, and known limitations.

## License

MIT — see [LICENSE](LICENSE). Integrated engines (`croc`, `magic-wormhole`, `LocalSend`, `lightning-p2p`, `fsend`, `Syncthing`, `FilePizza`) are separate projects under their respective licenses.
