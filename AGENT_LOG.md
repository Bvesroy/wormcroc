# Wormcroc Agent Change Log & Version History

Shared, concise engineering log for all AI agents and CLIs working on **wormcroc**.
Read the latest entries before editing, and prepend a new entry after every change before pushing.

## Canonical Sources
- **Local repo:** `/Users/bves/wormcroc`
- **GitHub (`origin`):** `https://github.com/Bvesroy/wormcroc`
- **GitLab (`gitlab`):** `https://gitlab.com/Bvesroy/wormcroc`
- **npm:** `https://www.npmjs.com/package/wormcroc` (`npm install -g wormcroc`)

---

## Change Log

### 2026-12-09 23:18 IST — v3.1.0 — Optional Custom Receiving Codes for Croc & Wormhole (Antigravity)
- **Changes:**
  - Added `validate_custom_code()`, `build_custom_code()`, and 2-part wormhole `detect_engine()` support in `wormcroc/engines.py` (enforces 6+ chars for `croc`, preserves `N-phrase` or auto-prefixes `1..999` nameplate for `wormhole`, rejects unsafe chars).
  - Fixed `CrocAdapter.send()` in `wormcroc/adapters/croc.py` to pass `CROC_SECRET` on `croc >= 11.7.0`, and wired `validate_custom_code()` into `CrocAdapter` and `WormholeAdapter`.
  - Added `wormcroc code` (`create-code`) subcommand, `--custom-code` / `--code-prefix` flags on `send`, optional interactive prompt (`custom_code_prompt` in `wormcroc/config.py`) + `c` menu option in `wormcroc/cli.py`, QR `raw` fallback for single-word `croc` codes, `tests/test_custom_code.py`, and E2E test in `tests/test_e2e.py`; bumped version to `3.1.0`.
- **Verified:** `python3 scripts/build_single.py --check`, `node bin/wormcroc.js --version` (`wormcroc 3.1.0`), local `pytest -q` (**134 passed, 3 skipped**), Instabox Debian `pytest -q` (**136 passed, 1 skipped**), and live Mac ↔ Instabox `croc` & `wormhole` custom-code transfers (**ok**).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`wormcroc@3.1.0`).

### 2026-12-09 07:15 IST — v3.0.1 — Add `/wc` skill and `AGENT_LOG.md` (Antigravity)
- **Changes:** Created `/wc` skill (`~/.agents/skills/wc/SKILL.md`, `.agents/skills/wc/SKILL.md`, `skills/wc/SKILL.md`) and `AGENT_LOG.md`; bumped version to `3.0.1` and bundled `skills/wc/SKILL.md` + `AGENT_LOG.md` in `package.json`.
- **Verified:** `python3 scripts/build_single.py --check`, `node bin/wormcroc.js --version` (`wormcroc 3.0.1`).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`wormcroc@3.0.1`).

### 2026-12-09 06:35 IST — v3.0.0 — Publish `wormcroc@3.0.0` to npm (Antigravity)
- **Commit:** `3586a5f` (`main`)
- **Changes:** Added `package.json` (`wormcroc@3.0.0`) and `bin/wormcroc.js` Node.js launcher; updated `README.md` with `npm install -g wormcroc` and `npx wormcroc`.
- **Verified:** `node bin/wormcroc.js --version`, `node bin/wormcroc.js engines`, `npm view wormcroc version` (`3.0.0`).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`ok` — `wormcroc@3.0.0`).

### 2026-12-09 05:55 IST — v3.0.0 — Recovery, 13-Option Control Center & 6/6 CI Fix (Antigravity)
- **Commit:** `0aa8a3e` (`main`, merged PR #1 `fix/v3-recovery-and-ci`)
- **Changes:**
  - Redesigned `show_menu()` & `interactive()` in `wormcroc/cli.py` into the 13-option 3.0 control center; drag-and-drop / `send` now uses `evaluate_routes()` auto-routing by default.
  - Fixed Python 3.10 f-string backslash in `cli.py`, Windows `resource` import in `benchmark.py`, Windows `UnixStreamServer` in `daemon.py`, Windows UTF-8 stdout & `file://` drive paths in `utils.py`, `doctor` exit code for built-in `localsend`, and `receive.py` `subprocess.run` + history recording.
  - Updated `reports/TEST_REPORT.md` & `reports/test-report.json`.
- **Verified:** `pytest -q` (**126 passed, 0 failed, 0 skipped**); GitHub Actions CI **6/6 passed** (`ubuntu-latest`, `macos-latest`, `windows-latest` × Python `3.10` & `3.12`); local `/Users/bves/.local/bin/wormcroc` verified at `3.0.0`.
- **Published:** GitHub (`ok`), GitLab (`ok`).

### 2026-12-09 05:30 IST — v3.0.0 — Modular Adapters, Routing, SQLite WAL & Benchmarks (Antigravity)
- **Commit:** `4fd8202` (`main`)
- **Changes:** Added `wormcroc/adapters/` (`croc`, `wormhole`, `fsend` replacing archived `quic-send`, `lightning`, native Python `LocalSend v2` LAN client/server, `syncthing` sync, `filepizza` gateway), `store.py` (SQLite WAL), `chunking.py` (streaming + BLAKE3/BLAKE2b + 7 conflict policies), `routing.py`, `benchmark.py`, `security.py`, `connectivity.py`, `queue_mgr.py`, `daemon.py`, `dashboard.py`, `deploy/` Docker Compose files, `docs/ARCHITECTURE_V3.md`, `reports/`.
- **Verified:** `pytest -v` (**126 passed** locally), `wormcroc.py benchmark --all --size 10MB --json` (LocalSend loopback `2142.4 MiB/s`, peak RSS `69.83 MiB`).
- **Published:** GitHub (`ok`), GitLab (`ok`).

### 2026-12-09 04:58 IST — v2.1.0 — One-Scan QR-to-Terminal Auto-Receive (Antigravity)
- **Commit:** `ee0beb1` (`main`)
- **Changes:** Added `wormcroc/deeplink.py` (`wormcroc://receive?engine=...&code=...&v=1` strict URI validator + macOS `osacompile`/Linux `.desktop`/Windows `winreg`/Termux `RUN_COMMAND` handlers), `web/index.html` & `web/server.py` HTTPS fallback, `tests/test_deeplink.py`, `docs/ONE_SCAN_QR.md`.
- **Verified:** `pytest -v` (**91 passed, 0 failed**), macOS `Wormcroc Handler.app` registered.
- **Published:** GitHub (`ok`), GitLab (`ok`).

### 2026-12-09 04:31 IST — v2.0.0 — Engine Selection, Segno QR, Short Links & Mirror Installers (Antigravity)
- **Commit:** `516ca98` (`main`)
- **Changes:** Modularized `wormcroc/` (`utils`, `config`, `engines`, `qr`, `shortlink`, `receive`, `updater`, `cli`), added Shlink/YOURLS short links, safe staged receive, `install.sh` / `install.ps1` with GitHub → GitLab fallback + `SHA256SUMS`, `.github/workflows/{ci,release,mirror-gitlab}.yml`, `scripts/build_single.py`.
- **Verified:** `pytest -v` (**44 passed**).
- **Published:** GitHub (`ok`), GitLab (`ok`).

### 2026-12-09 03:51 IST — v1.0.0 — Initial Release (Antigravity)
- **Commit:** `374ee7f` (`main`)
- **Changes:** Initial single-file `wormcroc.py` wrapping `croc` (`CROC_SECRET` for `>=11.7`) and `magic-wormhole` with drag-and-drop path repair, `doctor`, `update`, `install.sh`, `install.ps1`.
