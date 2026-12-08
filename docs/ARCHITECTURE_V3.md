# WORMCROC 3.0 Architecture

WORMCROC 3.0 evolves `wormcroc` from a two-engine wrapper into a modular, checkpointed, multi-engine transfer orchestrator while preserving 100% of the 2.0 CLI, drag-and-drop, QR deep-link, and single-file distribution ergonomics.

---

## 1. Intelligent Route Selection (`evaluate_routes`)

`wormcroc/routing.py` evaluates five one-shot transfer engines (`localsend`, `lightning`, `fsend`, `croc`, `wormhole`) using live `AdapterRegistry` availability, target host classification, transfer constraints, and measured `benchmark_results` profiles.

```mermaid
flowchart TD
    Start["Input: target_host, file_size, require_resume, offline_only, mode, preferred, cfg"] --> ModeCheck{"RouteMode?"}
    ModeCheck -->|invalid| Err["Raise ValueError"]
    ModeCheck -->|auto / manual / advanced| LanProbe["Classify target_host via _is_lan_or_loopback_host + TCP 53317 probe"]

    LanProbe --> Loop["Score each engine in localsend, lightning, fsend, croc, wormhole"]
    Loop --> Avail{"Adapter available?"}
    Avail -->|no| Penalty["Score -= 100.0"]
    Avail -->|yes| Constraints["Apply constraint & heuristic weights"]

    Constraints --> Offline["offline_only: +22 localsend, +8 fsend/lightning/croc, -45 wormhole"]
    Offline --> Resume["require_resume: +25 if resume, -30 if no resume"]
    Resume --> Reach{"target_host provided?"}
    Reach -->|LAN / loopback| LanBoost["+24 localsend, +12 lightning/fsend, +4 croc"]
    Reach -->|WAN / non-LAN| WanBoost["-35 localsend, +10 relay_fallback engines"]
    Reach -->|None / code-only| CodeBoost["-18 localsend, +8 relay_fallback engines"]

    CodeBoost --> Size["file_size >= 50 MiB: +10 resume, +8 quic, -10 wormhole"]
    Size --> Bench["Measured benchmark_profiles: +min(15.0, mbps / 25.0)"]
    Bench --> Sort["Sort candidates descending by score"]

    Sort --> ManualBranch{"mode == manual and preferred set?"}
    ManualBranch -->|yes and available| ManualDecision["Return RouteDecision for preferred with conflict warnings"]
    ManualBranch -->|no or unavailable| AutoSelect["Pick highest-scoring available engine"]

    AutoSelect --> AdvBranch{"mode == advanced?"}
    AdvBranch -->|yes| Multipath["MultipathManager.select_interface -> bind healthiest interface (multipath_supported=False)"]
    AdvBranch -->|no| Decision["Return RouteDecision(engine, reason, score, alternatives, warnings)"]
    Multipath --> Decision
```

### Runtime Connectivity & Failover (`NetworkMonitor`)

- `NetworkMonitor.check_once()` inspects active OS interfaces via `MultipathManager`, probes gateway reachability (`1.1.1.1:53` by default), and probes configured relays (`croc.schollz.com:9009`, `relay.magic-wormhole.io:4000`).
- If an active path drops (`internet_reachable`, `any_relay_reachable`, or interface count drops to zero), `NetworkMonitor` invokes `checkpoint_cb` and `on_failover` so active transfers can checkpoint state in `Store` and re-evaluate routes.
- `MultipathManager` inspects OS interfaces (`ifconfig` on macOS, `ip -j addr` on Linux, `netsh` on Windows, socket fallback) and selects the healthiest interface (`ethernet > wifi > other > vpn > loopback`), honestly reporting `multipath_supported=False` where native OS/protocol multipath is unavailable.

---

## 2. Transfer Session & Checkpoint Recovery (`Store` + `ChunkVerifier`)

`wormcroc/store.py` maintains a thread-safe SQLite database (`~/.local/share/wormcroc/wormcroc.db` or `WORMCROC_DB`) in WAL mode with `PRAGMA foreign_keys=ON`, `PRAGMA integrity_check`, and `schema_version` migrations across 12 tables (`transfers`, `transfer_files`, `transfer_chunks`, `devices`, `trusted_devices`, `engine_profiles`, `network_routes`, `benchmark_results`, `transfer_history`, `schedules`, `events`, `invitations`).

`wormcroc/chunking.py` streams files in 1 MiB read blocks (`DEFAULT_CHUNK_SIZE = 4 MiB`), hashing with `blake3` when installed (transparently falling back to `blake2b`) alongside `sha256`.

```mermaid
sequenceDiagram
    autonumber
    participant Caller as CLI / Daemon / Queue
    participant Store as Store (SQLite WAL)
    participant Manifest as ChunkManifest
    participant Verifier as ChunkVerifier
    participant FS as Filesystem (*.part -> dest)

    Caller->>Store: create_transfer(direction, engine, source_path, dest_path, total_bytes)
    Store-->>Caller: transfer_id (state="pending")

    Caller->>Manifest: ChunkManifest.from_file(path, chunk_size=4MiB)
    Manifest-->>Caller: ChunkEntry list + file_digest (BLAKE3/BLAKE2b) + file_sha256

    loop For each chunk
        Caller->>Store: upsert_chunk(transfer_id, chunk_index, state="pending")
    end

    Note over Caller,FS: Resume or recovery after interruption
    Caller->>Store: get_pending_chunks(transfer_id)
    Caller->>Verifier: verify_part_file(part_path, manifest)
    Verifier-->>Caller: VerificationReport(valid_chunks, missing_chunks, corrupted_chunks)

    loop For each chunk in missing_chunks | corrupted_chunks
        Caller->>Verifier: write_chunk(part_path, entry, data)
        Verifier->>Verifier: verify_chunk(data, entry) [BLAKE3/BLAKE2b + SHA-256]
        Verifier->>FS: Write at entry.offset & flush to *.part
        Caller->>Store: upsert_chunk(transfer_id, entry.index, state="verified")
    end

    Caller->>Verifier: reconstruct_file(manifest, dest_path, part_path)
    Verifier->>Verifier: verify_file(part_path, expected_hash, expected_sha256)
    Verifier->>FS: os.replace(part_path, dest_path) [atomic commit]
    Caller->>Store: update_transfer_state(transfer_id, state="completed")
    Caller->>Store: record_history(transfer_id, status="completed", hash_alg, file_hash, sha256)
```

### Adaptive Parallelism & Conflict Resolution

- `AdaptiveParallelismController` bounds `ThreadPoolExecutor(max_workers=...)` across `conservative`, `balanced`, and `high` profiles using `os.cpu_count()` and `available_ram_bytes()`.
- `resolve_file_conflict()` implements 7 deterministic policies (`skip`, `rename`, `replace`, `keep_both`, `compare_hash`, `resume_partial`, `detect_identical`) with case-aware filesystem handling.

---

## 3. Engine Adapter Registry & Security Contracts

`wormcroc/adapters/` decouples transport mechanics from routing, queuing, and CLI presentation. Only `kind="transfer"` adapters are eligible for one-shot `send`/`get` routing; `kind="sync"` (`SyncthingAdapter`) and `kind="gateway"` (`FilePizzaAdapter`) expose dedicated control commands (`wormcroc sync`, `wormcroc gateway`).

```mermaid
classDiagram
    class EngineAdapter {
        <<abstract>>
        +str name
        +str display_name
        +AdapterKind kind
        +str license_name
        +capabilities() set~Capability~
        +security_contract() SecurityContract
        +is_available() bool
        +version() str | None
        +probe_health() dict
        +send(paths, code, text, timeout) TransferResult
        +receive(code, out_dir, timeout) TransferResult
    }

    class AdapterRegistry {
        +register(adapter)
        +get(name) EngineAdapter
        +by_kind(kind) list
        +available(kind) list
        +transfer_engines() list
        +capability_matrix() list
        +format_capability_matrix() str
    }

    class SecurityContract {
        +str encryption
        +str peer_auth
        +str integrity
        +str relay_visibility
        +str credential_model
        +list~str~ limitations
    }

    EngineAdapter --> SecurityContract : declares
    AdapterRegistry o-- EngineAdapter : manages

    EngineAdapter <|-- LocalSendAdapter : "kind=transfer (MIT, native HTTP+UDP)"
    EngineAdapter <|-- LightningAdapter : "kind=transfer (Apache-2.0, iroh QUIC)"
    EngineAdapter <|-- FsendAdapter : "kind=transfer (MIT, QUIC)"
    EngineAdapter <|-- CrocAdapter : "kind=transfer (MIT, PAKE+relay)"
    EngineAdapter <|-- WormholeAdapter : "kind=transfer (MIT, SPAKE2)"
    EngineAdapter <|-- SyncthingAdapter : "kind=sync (MPL-2.0, REST API)"
    EngineAdapter <|-- FilePizzaAdapter : "kind=gateway (BSD-3-Clause, WebRTC)"
```

### Security Boundaries (`wormcroc/security.py` & `wormcroc/daemon.py`)

```mermaid
flowchart LR
    Identity["identity.json (0600 perms, HMAC-SHA256)"] --> Trust["trusted_devices (explicit trust/revoke only)"]
    Discover["connectivity.discover_devices (UDP 53317 + mDNS)"] -->|Never auto-trusted| Trust
    Invite["invitations (SQLite: token_hash, TTL, single-use consumed_at)"] --> ReplayCheck["Reject expired, revoked, or replayed tokens"]
    PathGuard["validate_destination_path(base_dir, rel_path)"] --> FS["Block ../, absolute paths, null bytes, symlink escapes"]
    Daemon["DaemonService (wormcroc.sock 0600 / 127.0.0.1 HTTP)"] --> Auth["Bearer token (daemon.token 0600); rejects 0.0.0.0"]
    Logs["redact_secrets(text)"] --> Output["Scrub codes & bearer tokens from logs"]
```

---

## 4. Background Queue, Daemon & Local IPC

- `wormcroc/queue_mgr.py`: `TransferQueue` orders pending transfers by `Priority` (`CRITICAL=0`, `HIGH=1`, `NORMAL=2`, `LOW=3`) and `created_at`, supports `pause`/`resume`/`cancel`/`retry`/`reprioritize`, and fans out multi-recipient transfers with independent per-recipient status. `ScheduleManager` evaluates `--at`, `--every`, `--when-device`, and `--when-network` schedules.
- `wormcroc/daemon.py`: `DaemonService` executes queued transfers via a bounded `ThreadPoolExecutor(max_workers=2)` and serves authenticated `/v1/health`, `/v1/queue`, `/v1/transfers`, `/v1/devices`, and `/v1/history` endpoints over Unix domain socket (`0600`) or `127.0.0.1` HTTP.
- `wormcroc/dashboard.py`: Renders stdlib terminal tables for live queue progress, history, and discovered/trusted devices.
