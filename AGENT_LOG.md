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

### 2026-12-12 02:20 IST — v3.1.3 — npm postinstall provisions croc + magic-wormhole on Termux (OpenCode / Muse Ember)
- **Commit:** `731e6fb` (`main`)
- **Changes:** `scripts/postinstall.js` Termux provisioning now also installs both transfer engines at `npm install -g wormcroc` time — croc via `pkg install -y croc`, magic-wormhole via `<python> -m pip install magic-wormhole` — at parity with `install.sh`'s `WORMCROC_INSTALL_ENGINES` handling (default both; `none|croc|wormhole` respected; probes check `$PREFIX/bin` explicitly; every step best-effort/warn-only, opt out `WORMCROC_NO_AUTO_INSTALL=1`). User-reported: fresh-Termux npm install worked (3.1.1 Python) but first receive died 'croc is not installed' because engines were only ever provisioned by install.sh / runtime ensure (3.1.2). Supersedes 3.1.2 for npm (3.1.2 never published to npm; runtime auto-install retained).
- **Verified:** `node --check scripts/postinstall.js`, `build_single.py --check` ok (3.1.3), `pytest tests/test_termux_npm.py tests/test_termux_croc.py tests/test_installers.py` (**14 passed**, incl. new `test_postinstall_provisions_engines_on_termux` asserting `pkg install -y croc` in fake-Termux harness), full `pytest -q` (**145 passed, 3 skipped**).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`pending browser auth — run \`npm publish --access public\`, complete the npmjs.com auth URL`)

### 2026-12-12 02:05 IST — v3.1.2 — Termux missing-croc auto-install on receive/send (OpenCode / Muse Ember, swarm)
- **Commit:** `abfdb52` (`main`)
- **Changes:** `engines.ensure_engine()` — on Termux, best-effort `pkg install -y croc` (wormhole via pip) when the engine binary is missing, opt-out `WORMCROC_NO_AUTO_INSTALL=1`; wired into `receive.do_recv` (croc/wormhole branches) and `cli.py` send path (replaces bare `require_engine`); receive `FileNotFoundError` die now includes the platform install hint. Root cause: fresh Termux only got Python provisioned (3.1.1), croc is a separate Termux-main package (`1:11.7.2`, verified on F23) so first receive died 'croc is not installed or not on PATH'.
- **Verified:** `pytest tests/test_termux_croc.py tests/test_termux_npm.py tests/test_installers.py` (**13 passed**), full `pytest -q` (**144 passed, 3 skipped**), `build_single.py --check` ok, `wormcroc.py --version` = 3.1.2, stripped-PATH receive repro dies with install hint. Device-side: F23 already has croc 11.7.2; fresh device needs `pkg install -y croc` once (or this update auto-installs on first receive).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`pending browser auth — run \`npm publish --access public\` and complete the npmjs.com auth URL it prints`)

### 2026-12-12 01:26 IST — v3.1.1 — Fix `npm install -g wormcroc` on Termux (OpenCode / Muse Ember)
- **Changes:**
  - Added npm `postinstall` (`scripts/postinstall.js`, shipped in package `files`): on Termux only, best-effort provisions Python via `pkg install -y python` and creates `$PREFIX/share/wormcroc/venv` with `segno` (the layout `install.sh`/`bin/wormcroc.js` already probe); never fails the npm install, no-op off Termux, opt out with `WORMCROC_NO_AUTO_INSTALL=1`.
  - Hardened `bin/wormcroc.js`: explicit `$PREFIX/bin/python3|python` probes, Termux runtime fallback (`pkg install -y python` then re-probe, covers `--ignore-scripts` installs), and Termux-specific missing-Python instructions; README npm-on-Termux notes + `WORMCROC_NO_AUTO_INSTALL` doc row; bumped version to `3.1.1`. Root cause: fresh Termux has Node but no Python, so the npm package installed yet `wormcroc` could not run.
- **Verified:** `node --check` on both JS files, `python3 scripts/build_single.py --check` (ok, 3.1.1), `python3 wormcroc.py doctor --no-net --engines` (ok), `pytest tests/test_termux_npm.py tests/test_installers.py` (**8 passed**), full `pytest -q` (**136 passed, 3 skipped, 3 failed** — all 3 are live wormhole-loopback E2E failing on external `relay.magic-wormhole.io` 502 Bad Gateway, unrelated to this change), and a simulated-Termux (fake `pkg`, no `python3` on PATH) `npm install -g` from the packed 3.1.1 tarball → `wormcroc --version` prints `wormcroc 3.1.1` with venv provisioned (**ok**).
- **Published:** GitHub (`ok`), GitLab (`ok`), npm (`ok` — `wormcroc@3.1.1` published by maintainer via web-auth/2FA after `npm login`; registry metadata propagation lagged a few minutes)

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
