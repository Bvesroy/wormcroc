# WORMCROC 3.0 Implementation Report

**Version:** `3.0.0`  
**Repository:** `/Users/bves/wormcroc`  
**Status Summary (28 Phases):** 20 `DONE`, 7 `PARTIAL`, 1 `DEFERRED`

---

## 1. Executive Summary

WORMCROC 3.0 expands `wormcroc` from a two-engine CLI wrapper (`croc` + `magic-wormhole`) into a modular, checkpointed, multi-engine transfer orchestrator. It introduces a unified adapter registry (`LocalSend v2`, `Lightning P2P`, `fsend`, `croc`, `magic-wormhole`, `Syncthing`, `FilePizza v2`), intelligent route evaluation (`evaluate_routes`), SQLite WAL checkpointing (`Store`), streaming 4 MiB chunk verification with BLAKE3/BLAKE2b + SHA-256 (`ChunkVerifier`), deterministic loopback benchmarking, persistent device identity and single-use invitations, a priority queue and schedule manager, and an authenticated local-only background daemon.

---

## 2. 28-Phase Implementation Matrix

| Phase | Title | Status | Primary Artifacts | Notes |
|---|---|---|---|---|
| 01 | Core Utilities & Drag-and-Drop Path Repair | `DONE` | `wormcroc/utils.py` | Preserves 2.0 path normalization, clipboard helpers, `human_bytes`. |
| 02 | Persistent JSON Config & Engine Selection UX | `DONE` | `wormcroc/config.py`, `wormcroc/engines.py` | Dotted config keys, `preferred_engine="ask"` interactive prompt. |
| 03 | Local Offline QR Generation & Short Links | `DONE` | `wormcroc/qr.py`, `wormcroc/shortlink.py` | Local `segno` SVG/PNG/terminal QR; Shlink/YOURLS with clean fallback. |
| 04 | Safe Receiving Staging & Collision Policies | `DONE` | `wormcroc/receive.py` | Staging directory + `rename`/`ask`/`overwrite`/`skip` policies. |
| 05 | Multi-Mirror Self-Update & OS Installers | `DONE` | `wormcroc/updater.py`, `install.sh`, `install.ps1` | GitHub -> GitLab mirror fallback, `SHA256SUMS` verification, `.bak` rollback. |
| 06 | One-Scan `wormcroc://receive` Deep-Link URI | `DONE` | `wormcroc/deeplink.py`, `tests/test_deeplink.py` | Strict allowlist parser (`engine`, `code`, `v`, `type`); zero shell interpolation. |
| 07 | OS URL Handlers & HTTPS Landing Fallback | `PARTIAL` | `wormcroc/deeplink.py`, `web/index.html`, `web/server.py`, `docs/ONE_SCAN_QR.md` | macOS/Linux/Windows/Termux handlers implemented; iOS cannot launch terminal apps; `osacompile` requires unsandboxed host. |
| 08 | SQLite WAL Checkpoint Store & Migrations | `DONE` | `wormcroc/store.py` | WAL mode, `PRAGMA foreign_keys=ON`, `integrity_check`, `schema_version`, 12 tables. |
| 09 | Streaming 4 MiB Chunker & BLAKE3/SHA-256 | `DONE` | `wormcroc/chunking.py` | Bounded 1 MiB read buffer; `blake3` when installed, transparent `blake2b` + `sha256` fallback. |
| 10 | Adaptive Parallelism & 7 Conflict Policies | `DONE` | `wormcroc/chunking.py` | `AdaptiveParallelismController` + `skip`, `rename`, `replace`, `keep_both`, `compare_hash`, `resume_partial`, `detect_identical`. |
| 11 | Engine Adapter ABC & Capability Registry | `DONE` | `wormcroc/adapters/base.py`, `wormcroc/adapters/__init__.py` | `Capability` (12 values), `SecurityContract`, `TransferResult`, `AdapterRegistry`. |
| 12 | `croc` & `magic-wormhole` Adapters | `DONE` | `wormcroc/adapters/croc.py`, `wormcroc/adapters/wormhole.py` | Verified `croc 11.7.2` (`CROC_SECRET` env) and `magic-wormhole 0.24.0` (auto-zip). |
| 13 | `fsend` QUIC Adapter & `quic-send` Deprecation | `PARTIAL` | `wormcroc/adapters/fsend.py` | Adapter and `has_archived_quic_send()` warning implemented; `fsend` binary not present in local test env. |
| 14 | `lightning-p2p` (`iroh` QUIC + BLAKE3) Adapter | `PARTIAL` | `wormcroc/adapters/lightning.py` | Adapter implemented; `lightning-p2p` binary not present in local test env. |
| 15 | Native Python LocalSend Protocol v2 Adapter | `DONE` | `wormcroc/adapters/localsend.py` | Zero-dependency REST client, `ThreadingHTTPServer` receiver, path-traversal guard, SHA-256, UDP `53317` multicast. |
| 16 | Syncthing Persistent Sync Service Adapter | `PARTIAL` | `wormcroc/adapters/syncthing.py` | `kind="sync"` REST API adapter; refuses one-shot `send`/`receive`; `syncthing` binary not present in local env. |
| 17 | Optional FilePizza v2 WebRTC Gateway Adapter | `DONE` | `wormcroc/adapters/filepizza.py` | `kind="gateway"` URL probe and Docker Compose lifecycle helpers. |
| 18 | Intelligent Route Selection (`evaluate_routes`) | `DONE` | `wormcroc/routing.py` | Evaluates 5 transfer engines across availability, LAN/WAN, offline, resume, file size, and benchmarks. |
| 19 | Network Monitor & Checkpointed Failover | `DONE` | `wormcroc/routing.py` | Background `NetworkMonitor` thread probing interfaces, gateway, and relays with failover callbacks. |
| 20 | OS Interface Inspection (`MultipathManager`) | `DONE` | `wormcroc/routing.py` | Inspects `ifconfig` / `ip -j addr` / `netsh` and selects healthiest interface (`ethernet > wifi > vpn > loopback`). |
| 21 | Native Multi-NIC Packet-Striping Multipath | `DEFERRED` | `wormcroc/routing.py` | Explicitly deferred; `MultipathManager.multipath_supported()` honestly returns `False` without kernel/QUIC multipath support. |
| 22 | Deterministic Real Benchmark Harness | `DONE` | `wormcroc/benchmark.py` | Measures real disk I/O, BLAKE3/SHA-256 hashing, peak RSS, CPU time, and LocalSend loopback; persists to SQLite. |
| 23 | Persistent Device Identity & Explicit Trust | `DONE` | `wormcroc/security.py` | `identity.json` (`0600`), HMAC-SHA256 signing, SQLite `trusted_devices` (`trust_device`/`revoke_device`). |
| 24 | Single-Use Invitations, Path Guard & Redaction | `DONE` | `wormcroc/security.py` | Expiring single-use `invitations` (replay-proof), `validate_destination_path`, `redact_secrets`. |
| 25 | LAN/mDNS Discovery, Authorized ADB & Relays | `DONE` | `wormcroc/connectivity.py` | LocalSend multicast + `dns-sd`/`avahi-browse` (never auto-trusts), authorized `adb` push/pull, relay probes. |
| 26 | Priority Queue, Multi-Recipient Fan-Out & Schedules | `DONE` | `wormcroc/queue_mgr.py` | `Priority` (`CRITICAL`..`LOW`), `TransferQueue`, per-recipient retry tracking, `ScheduleManager`. |
| 27 | Background Daemon, Local IPC/HTTP & Dashboard | `DONE` | `wormcroc/daemon.py`, `wormcroc/dashboard.py` | `ThreadPoolExecutor(max_workers=2)`, `0600` Unix socket + `127.0.0.1` HTTP with `0600` bearer token, native `notify`. |
| 28 | CLI 3.0, Amalgamation, Tests, Docker & Docs | `PARTIAL` | `pyproject.toml`, `scripts/build_single.py`, `deploy/`, `docs/ARCHITECTURE_V3.md`, `README.md`, `tests/test_v3_*.py` | `README.md`, `docs/ARCHITECTURE_V3.md`, `deploy/`, `pyproject.toml`, `scripts/build_single.py` complete; full `cli.py` wiring and unsandboxed E2E test pass pending final integration. |

---

## 3. Five External Project Evaluations

| Project | License | Role in WORMCROC 3.0 | Evaluation Verdict | Integration Approach |
|---|---|---|---|---|
| **LocalSend (Protocol v2)** | MIT | LAN P2P transfer | **Adopted (Native Python)** | Implemented Protocol v2 REST client, `ThreadingHTTPServer` receiver, and UDP `224.0.0.167:53317` multicast natively in `wormcroc/adapters/localsend.py` with zero external binaries. |
| **Lightning P2P (`Kerim-Sabic/lightning-p2p` / `iroh`)** | Apache-2.0 | QUIC + BLAKE3 P2P | **Adopted (Subprocess Adapter)** | Wrapped in `wormcroc/adapters/lightning.py` for QUIC hole-punching, DERP relay fallback, and BLAKE3 streaming when binary is installed. |
| **fsend (`polius/fsend`)** | MIT | Direct QUIC P2P | **Adopted (Subprocess Adapter)** | Selected over archived `maxomatic458/quic-send`; `FsendAdapter` detects `quic-send` on `PATH` and emits a deprecation warning. |
| **Syncthing** | MPL-2.0 | Persistent folder sync | **Adopted (Sync Service Only)** | Integrated as `kind="sync"` via `127.0.0.1:8384` REST API; explicitly excluded from one-shot `send`/`get` routing. |
| **FilePizza v2** | BSD-3-Clause | Browser WebRTC gateway | **Adopted (Optional Gateway)** | Integrated as `kind="gateway"` with `deploy/filepizza/docker-compose.yml` (including optional `coturn` `--profile turn`) for browser-only recipients. |

---

## 4. Architectural Decisions

1. **Strict Separation of `transfer`, `sync`, and `gateway` Kinds:** `AdapterRegistry.transfer_engines()` excludes `syncthing` (`sync`) and `filepizza` (`gateway`) so `evaluate_routes()` never routes a one-shot `wormcroc send` into a continuous sync daemon or browser session.
2. **Stdlib-First Core with Optional `blake3` Extra:** All 3.0 modules (`store.py`, `chunking.py`, `routing.py`, `benchmark.py`, `security.py`, `connectivity.py`, `queue_mgr.py`, `daemon.py`, `dashboard.py`, `adapters/localsend.py`) run on Python 3.8+ stdlib + `segno`, keeping single-file `wormcroc.py` amalgamation viable while using `blake3` when installed.
3. **Explicit Security Contracts & Zero Auto-Trust:** Every adapter declares a machine-readable `SecurityContract` (encryption, peer auth, integrity, relay visibility, limitations). LAN/mDNS discovery never auto-trusts peers, and `daemon.py` refuses `0.0.0.0` binding.
4. **Honest Capability Reporting:** `MultipathManager` reports `multipath_supported=False` rather than simulating multipath, and `verify_file()` always reports `algorithm` and `blake3_available`.

---

## 5. Known Limitations

- **External Transfer Binaries:** `lightning-p2p`, `fsend`, and `syncthing` are not pre-installed in the development environment; their adapters are validated at the contract, availability, and command-construction level rather than live binary transfers.
- **No True Multi-NIC Multipath:** Underlying CLI engines and stdlib sockets use a single active OS route; `MultipathManager` provides interface health inspection and single-interface selection only.
- **Sandbox Loopback Restrictions:** Sandboxed test runs block local TCP `connect()` (`PermissionError: [Errno 1] Operation not permitted`) and macOS `osacompile` (`-2741`), requiring an unsandboxed host run for full LocalSend/daemon loopback E2E verification.
- **iOS Deep-Link Limitation:** iOS lacks a local terminal URL handler for `wormcroc://receive`; iOS users are directed to the HTTPS fallback (`web/index.html`) or `getcroc.com`.
- **Optional `blake3` Package:** Without `pip install "wormcroc[blake3]"`, integrity verification uses `blake2b` + `sha256`.
