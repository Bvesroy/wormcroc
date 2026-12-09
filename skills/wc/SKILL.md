---
name: wc
description: "Load the wormcroc project context, change log (AGENT_LOG.md), and mandatory build/test/publish workflow (GitHub, GitLab, and npm). Use whenever the user invokes /wc or asks to work on wormcroc."
whenToUse: "The user types /wc or asks to edit, update, debug, or release wormcroc."
argument-hint: "[task or update request]"
metadata:
  author: bves
  version: "1.0.0"
---

# /wc — Wormcroc Project Context, Agent Log & Multi-Source Publish Skill

Request: the text after `/wc` (if empty, summarize the current state from `AGENT_LOG.md` and ask what change is wanted).

## 1. Project & Distribution Sources (Always Load First)

- **Local Workspace:** `/Users/bves/wormcroc` (if absent on a new machine, clone from GitHub or GitLab below)
- **GitHub (Primary):** `https://github.com/Bvesroy/wormcroc` (`origin` remote, branch `main`)
- **GitLab (Mirror):** `https://gitlab.com/Bvesroy/wormcroc` (`gitlab` remote, branch `main`)
- **npm Package:** `wormcroc` (`https://www.npmjs.com/package/wormcroc`, install: `npm install -g wormcroc`)
- **Unix Installer:** `curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh`
- **Windows Installer:** `irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex`

## 2. Mandatory Start Sequence (Every Agent / Every CLI)

Before making any edit:
1. `cd /Users/bves/wormcroc` and check `git status -s` and `git pull --ff-only origin main` (if clean).
2. Read `AGENT_LOG.md` (especially the latest 5 entries) to see recent changes, current version, and known caveats.
3. Check current version consistency across:
   - `wormcroc/__init__.py` (`__version__`)
   - `pyproject.toml` (`version`)
   - `package.json` (`version`)

## 3. Architecture & Key Files

- `wormcroc/` — Modular Python 3.10+ package (`cli.py`, `config.py`, `engines.py`, `qr.py`, `shortlink.py`, `receive.py`, `deeplink.py`, `updater.py`, `store.py`, `chunking.py`, `routing.py`, `benchmark.py`, `security.py`, `connectivity.py`, `queue_mgr.py`, `daemon.py`, `dashboard.py`, `utils.py`, `adapters/*`).
- `scripts/build_single.py` — Amalgamates `wormcroc/` into self-contained `wormcroc.py` and regenerates `SHA256SUMS`.
- `bin/wormcroc.js` — npm CLI shim launching `wormcroc.py` via isolated venv Python (if present) or system Python 3.8+.
- `install.sh` / `install.ps1` — Universal installers with GitHub → GitLab fallback, SHA-256 verification, venv + `segno`, and OS `wormcroc://` URL handler registration.
- `tests/` — Pytest suite (unit, mocked HTTP/mirror, security/injection, and live E2E loopback tests).
- `AGENT_LOG.md` — Concise, chronological cross-agent change log.

## 4. Mandatory Post-Edit Ritual (Non-Negotiable)

After making any code, packaging, or doc changes:
1. **Rebuild single-file executable & checksums:**
   ```sh
   python3 scripts/build_single.py && python3 scripts/build_single.py --check
   ```
   Verify `wormcroc.py` runs identically (`python3 wormcroc.py --version` and `python3 wormcroc.py doctor --no-net --engines`).
2. **Run tests:**
   - Run `pytest` on affected tests and regression tests (`sh -n install.sh` if `install.sh` changed).
   - Never claim a test passed unless executed after the final edit.
3. **Update `AGENT_LOG.md`:**
   - Prepend a concise, accurate entry under `## Change Log` using this exact format:
     ```markdown
     ### YYYY-MM-DD HH:MM TZ — vX.Y.Z — <short title> (<agent/CLI name>)
     - **Commit:** `<hash>` (`main`)
     - **Changes:** <1-3 concise bullets of exact behavior/files changed>
     - **Verified:** <exact commands & pass/fail counts>
     - **Published:** GitHub (`ok`/`skipped`), GitLab (`ok`/`skipped`), npm (`ok`/`skipped`)
     ```
4. **Publish to ALL 3 Sources** (unless the user explicitly opts out):
   - **Version bump** (if releasing code/CLI changes for npm): bump `wormcroc/__init__.py`, `pyproject.toml`, and `package.json` to the same version, then re-run `python3 scripts/build_single.py`.
   - **GitHub:** `git add -A && git commit -m "..." && git push origin main`
   - **GitLab:** `git push gitlab main`
   - **npm:** `npm publish --access public` (if npm prompts for browser/2FA auth, surface the exact auth URL to the user and wait).
   - Never force-push `main` or commit secrets/tokens.
