# One-Scan QR-to-Terminal Auto-Receive

`wormcroc` 2.0 supports **one-scan QR-to-terminal auto-receive**: scanning a sender's QR code with a phone or desktop camera (or clicking a smart link) opens `wormcroc` in a terminal on the receiving device and starts the transfer automatically — with no manual code typing or engine selection.

---

## 1. `wormcroc://` URI Specification

### Canonical URI

```text
wormcroc://receive?engine=<engine>&code=<code>&v=1[&type=<type>]
```

| Parameter | Required | Allowed Values / Format | Description |
|---|---|---|---|
| `engine` | Yes | `croc` \| `wormhole` | Transfer engine to invoke on the receiver. |
| `code` | Yes | `^[A-Za-z0-9]+(?:-[A-Za-z0-9]+){1,12}$` | Transfer code (2–13 alphanumeric segments separated by `-`). |
| `v` | Yes (default `1`) | `1` | Protocol schema version. |
| `type` | No | `file` \| `text` \| `folder` | Hint describing what is being sent. |

### HTTPS Fragment Smart-Link (`landing_base`)

When `qr_mode` is set to `https` and `landing_url` (or `WORMCROC_LANDING_URL`) is configured (e.g. `https://bvesroy.github.io/wormcroc/r`), `build_receive_uri(..., landing_base=...)` generates:

```text
https://bvesroy.github.io/wormcroc/r/#engine=<engine>&code=<code>&v=1[&type=<type>]
```

Parameters are placed in the **URL fragment (`#...`)** rather than the query string (`?...`) so transfer codes are never transmitted to the web server or recorded in HTTP access logs.

### QR Payload Modes (`qr_mode`)

Configure via `wormcroc config set qr_mode <mode>` or `wormcroc qr <code> --mode <mode>`:

- **`uri`** *(default)*: Encodes `wormcroc://receive?engine=...&code=...&v=1[&type=...]`.
- **`https`**: Encodes `<landing_url>/#engine=...&code=...&v=1[&type=...]` when `landing_url` is set (falls back to `uri` if `landing_url` is empty).
- **`raw`**: Legacy behavior — `https://getcroc.com/?code=<code>` for `croc`, or the raw `<code>` string for `wormhole`.

---

## 2. Security Model

Because QR codes are untrusted external input, `wormcroc/deeplink.py` enforces strict validation before any process is launched:

1. **Strict Allowlist Parsing (`parse_receive_uri`)**:
   - Scheme must be `wormcroc` and action (`netloc` or path) must be `receive`.
   - Rejects any whitespace, newlines, `@` / userinfo authority, or URL fragments on `wormcroc://` URIs.
   - Rejects unknown or duplicate query keys (only `engine`, `code`, `type`, `v` are permitted).
   - Validates `engine` against `{"croc", "wormhole"}`, `type` against `{"file", "text", "folder"}`, and `v == "1"`.
   - Validates `code` against `^[A-Za-z0-9]+(?:-[A-Za-z0-9]+){1,12}$`, rejecting shell metacharacters (`;`, `&`, `|`, `$()`, backticks, quotes), path traversal (`../`), spaces, and empty/single-word strings.
2. **No Shell Interpolation**:
   - `launch_in_terminal()` and `do_recv()` execute subprocesses via `argv` lists (`shell=False`).
   - On macOS, `osascript` receives the command via `on run argv` and the generated AppleScript handler uses `quoted form of this_URL`.
3. **Zero-Log HTTPS Fallback**:
   - `web/index.html` validates `engine`, `code`, `v`, and `type` in client-side JavaScript using the same allowlists and regex before constructing `wormcroc://receive?...`.
   - `web/server.py` sends `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff`, `Cache-Control: no-store`, and a strict `Content-Security-Policy`, and redacts `/r/<token>` and strips query strings from request logs.

---

## 3. Platform URL Handler Behavior

Register or inspect the handler at any time:

```sh
wormcroc register-handler          # Register for the current OS
wormcroc handler-status            # Check registration and detected terminal
wormcroc handle-uri "<uri>"        # Validate and execute a wormcroc:// URI directly
wormcroc launch-uri "<uri>"        # Validate and open handle-uri in a new terminal
wormcroc "<uri>"                   # Bare shorthand for handle-uri
```

Both `install.sh` and `install.ps1` automatically run `register-handler` after installation unless `WORMCROC_NO_HANDLER=1` is set.

| Platform | Registration Target | Terminal / Launcher | Notes |
|---|---|---|---|
| **macOS** | `~/Applications/Wormcroc Handler.app` | `Terminal.app` or `iTerm.app` (`osascript`) | Compiled with `osacompile`, `Info.plist` updated with `CFBundleIdentifier = com.wormcroc.handler` and `CFBundleURLTypes` (`wormcroc`), registered via `lsregister -f`. |
| **Linux** | `~/.local/share/applications/wormcroc-handler.desktop` | First of `x-terminal-emulator`, `gnome-terminal`, `konsole`, `xfce4-terminal`, `alacritty`, `kitty`, `mate-terminal`, `xterm` | Sets `MimeType=x-scheme-handler/wormcroc;` and runs `xdg-mime default` + `update-desktop-database`. |
| **Windows** | `HKCU\Software\Classes\wormcroc` | `wt.exe` (Windows Terminal) or `powershell.exe` | User-level registry (`HKEY_CURRENT_USER`), no Administrator privileges required. |
| **Android (Termux)** | `~/.termux/termux.properties` | `am startservice` (`com.termux.RUN_COMMAND`) | Requires explicit consent (`--termux-consent` or `WORMCROC_TERMUX_EXTERNAL_APPS=1`) to write `allow-external-apps = true`. Without consent, `register-handler` makes no changes and reports `needs_consent`. |
| **iOS / iPadOS** | *Not supported* | *N/A* | **Explicit limitation:** iOS does not provide a compatible local terminal environment for automatic `wormcroc` execution. See fallback options below. |

---

## 4. Universal HTTPS Landing Page (`web/index.html` & `web/server.py`)

Mobile cameras and browsers often handle `https://` links more reliably than custom `wormcroc://` schemes, and provide a graceful fallback if `wormcroc` is not installed yet.

### Static Hosting (`web/index.html`)

`web/index.html` is self-contained with zero external dependencies and can be deployed to GitHub Pages, GitLab Pages, or Cloudflare Pages:

1. Parses `#engine=...&code=...&v=1` (preferred) or `?engine=...&code=...`.
2. Strictly validates `engine`, `code`, `v`, and optional `type` in JavaScript.
3. Detects the visitor's OS (`macOS`, `Windows`, `Linux`, `Android`, `iOS`).
4. On desktop and Android:
   - Attempts to open `wormcroc://receive?...` and displays a prominent **Open in wormcroc** button.
   - Notes explicitly that browsers may prompt for confirmation before opening an external application.
   - Displays platform-specific one-line install commands (`install.sh`, `install.ps1`, or Termux) plus the manual command `wormcroc get <code>` (and `https://getcroc.com/?code=<code>` for `croc`).
5. On **iOS**:
   - Explains that iOS cannot run `wormcroc` locally in a terminal.
   - Provides manual alternatives: `https://getcroc.com/?code=<code>` in Safari (for `croc` transfers), or receiving on macOS, Linux, Windows, or Android.

### Local / Self-Hosted Server (`web/server.py`)

```sh
python3 web/server.py --host 127.0.0.1 --port 8765
```

- Uses Python 3 stdlib `ThreadingHTTPServer` (zero external dependencies).
- Serves `web/index.html` at `/`, `/index.html`, `/r`, `/r/`, and `/r/<token>`.
- Supports `--host`, `--port`, and `--quiet`.
- Redacts `/r/<token>` to `/r/[redacted]` and strips query strings in stderr logs.

---

## 5. Cross-Device Compatibility Matrix

| Receiver Device / Scanner | `qr_mode = uri` (`wormcroc://...`) | `qr_mode = https` (`https://.../#...`) | `qr_mode = raw` |
|---|---|---|---|
| **macOS** (browser / QR reader) | Opens `Wormcroc Handler.app` → Terminal (`handle-uri`) | Opens landing page → prompts to open `wormcroc://` + install/manual fallback | `getcroc.com` (`croc`) or raw code |
| **Linux** (desktop / browser) | Opens `.desktop` handler → terminal (`launch-uri`) | Opens landing page → prompts to open `wormcroc://` + install/manual fallback | `getcroc.com` (`croc`) or raw code |
| **Windows** (browser / QR reader) | Opens `HKCU` protocol → `wt.exe`/`powershell.exe` (`handle-uri`) | Opens landing page → prompts to open `wormcroc://` + install/manual fallback | `getcroc.com` (`croc`) or raw code |
| **Android (Termux)** | Termux `RUN_COMMAND` intent (when `allow-external-apps = true`) | Opens landing page → **Open in wormcroc** + Termux install/manual fallback | `getcroc.com` (`croc`) or raw code |
| **iOS / iPadOS** | No local handler | Opens landing page → explains iOS limitation + `getcroc.com` (`croc`) / desktop instructions | `getcroc.com` (`croc`) or raw code |
