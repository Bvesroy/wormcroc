"""Streaming disk I/O chunking, BLAKE3/fallback integrity, adaptive parallelism, and conflict handling."""

from __future__ import annotations

import ctypes
import hashlib
import json
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterator

try:
    import blake3 as _blake3  # type: ignore[import-not-found]

    HAS_BLAKE3 = True
except ImportError:
    _blake3 = None
    HAS_BLAKE3 = False

DEFAULT_CHUNK_SIZE = 4 * 1024 * 1024  # 4 MiB
READ_BLOCK_SIZE = 1024 * 1024  # 1 MiB streaming buffer
PARALLEL_PROFILES = ("conservative", "balanced", "high")
CONFLICT_POLICIES = (
    "skip",
    "rename",
    "replace",
    "keep_both",
    "compare_hash",
    "resume_partial",
    "detect_identical",
)


def preferred_hash_algorithm() -> str:
    """Return ``'blake3'`` when ``blake3`` is installed, else ``'blake2b'``."""
    return "blake3" if HAS_BLAKE3 else "blake2b"


def create_hasher(algorithm: str | None = None) -> tuple[str, Any]:
    """Return ``(actual_algorithm, hasher_object)`` with transparent fallback."""
    req = (algorithm or "auto").strip().lower()
    if req in ("", "auto", "blake3"):
        if HAS_BLAKE3 and _blake3 is not None:
            return "blake3", _blake3.blake3()
        if req == "blake3":
            # Explicit blake3 requested without package installed -> fall back to blake2b
            return "blake2b", hashlib.blake2b()
        return "blake2b", hashlib.blake2b()
    if req == "blake2b":
        return "blake2b", hashlib.blake2b()
    if req == "sha256":
        return "sha256", hashlib.sha256()
    raise ValueError(f"unsupported hash algorithm: {algorithm!r}")


def hash_bytes(data: bytes, algorithm: str | None = None) -> tuple[str, str]:
    """Hash *data* and return ``(algorithm_used, hex_digest)``."""
    alg, hasher = create_hasher(algorithm)
    hasher.update(data)
    return alg, hasher.hexdigest()


def verify_file(
    path: str | Path,
    *,
    expected_hash: str | None = None,
    expected_alg: str | None = None,
    expected_sha256: str | None = None,
    read_size: int = READ_BLOCK_SIZE,
) -> dict[str, Any]:
    """Stream *path* to compute primary hash (BLAKE3 if available, else BLAKE2b) + SHA-256."""
    target = Path(path)
    if not target.is_file():
        raise FileNotFoundError(f"file not found: {target}")
    if read_size <= 0:
        raise ValueError("read_size must be positive")

    alg, primary = create_hasher(expected_alg)
    sha = hashlib.sha256()
    total = 0

    with target.open("rb") as fh:
        while True:
            block = fh.read(read_size)
            if not block:
                break
            total += len(block)
            primary.update(block)
            sha.update(block)

    primary_hex = primary.hexdigest()
    sha256_hex = sha.hexdigest()

    verified: bool | None = None
    if expected_hash is not None or expected_sha256 is not None:
        ok = True
        if expected_hash is not None:
            ok = ok and (primary_hex.lower() == expected_hash.strip().lower())
        if expected_sha256 is not None:
            ok = ok and (sha256_hex.lower() == expected_sha256.strip().lower())
        verified = ok

    return {
        "path": str(target),
        "size_bytes": total,
        "algorithm": alg,
        "blake3_available": HAS_BLAKE3,
        "digest": primary_hex,
        "blake3": primary_hex if alg == "blake3" else None,
        "blake2b": primary_hex if alg == "blake2b" else None,
        "sha256": sha256_hex,
        "verified": verified,
    }


@dataclass(frozen=True)
class ChunkEntry:
    """Metadata and cryptographic digest for a single file chunk."""

    index: int
    offset: int
    size: int
    algorithm: str
    digest: str
    sha256: str = ""


@dataclass
class ChunkManifest:
    """Manifest describing a chunked file for independent verification & reconstruction."""

    file_name: str
    file_size: int
    chunk_size: int
    algorithm: str
    file_digest: str
    file_sha256: str
    chunks: list[ChunkEntry] = field(default_factory=list)

    @classmethod
    def from_file(
        cls,
        path: str | Path,
        *,
        chunk_size: int = DEFAULT_CHUNK_SIZE,
        algorithm: str | None = None,
    ) -> ChunkManifest:
        """Build a ``ChunkManifest`` by streaming *path* without loading it into RAM."""
        if chunk_size <= 0:
            raise ValueError("chunk_size must be positive")
        target = Path(path)
        if not target.is_file():
            raise FileNotFoundError(f"file not found: {target}")

        file_size = target.stat().st_size
        alg, file_primary = create_hasher(algorithm)
        file_sha = hashlib.sha256()
        entries: list[ChunkEntry] = []

        block_cap = min(chunk_size, READ_BLOCK_SIZE)
        offset = 0
        index = 0

        with target.open("rb") as fh:
            while offset < file_size or (file_size == 0 and index == 0):
                _, chunk_primary = create_hasher(alg)
                chunk_sha = hashlib.sha256()
                chunk_read = 0
                remaining = chunk_size

                while remaining > 0:
                    to_read = min(block_cap, remaining)
                    block = fh.read(to_read)
                    if not block:
                        break
                    chunk_primary.update(block)
                    chunk_sha.update(block)
                    file_primary.update(block)
                    file_sha.update(block)
                    chunk_read += len(block)
                    remaining -= len(block)

                if chunk_read == 0 and file_size > 0:
                    break

                entries.append(
                    ChunkEntry(
                        index=index,
                        offset=offset,
                        size=chunk_read,
                        algorithm=alg,
                        digest=chunk_primary.hexdigest(),
                        sha256=chunk_sha.hexdigest(),
                    )
                )
                offset += chunk_read
                index += 1
                if file_size == 0:
                    break

        return cls(
            file_name=target.name,
            file_size=file_size,
            chunk_size=chunk_size,
            algorithm=alg,
            file_digest=file_primary.hexdigest(),
            file_sha256=file_sha.hexdigest(),
            chunks=entries,
        )

    def to_dict(self) -> dict[str, Any]:
        """Serialize the manifest to a JSON-compatible dictionary."""
        return {
            "file_name": self.file_name,
            "file_size": self.file_size,
            "chunk_size": self.chunk_size,
            "algorithm": self.algorithm,
            "file_digest": self.file_digest,
            "file_sha256": self.file_sha256,
            "chunks": [asdict(c) for c in self.chunks],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChunkManifest:
        """Deserialize a ``ChunkManifest`` from a dictionary."""
        chunks = [ChunkEntry(**c) for c in data.get("chunks", [])]
        return cls(
            file_name=str(data["file_name"]),
            file_size=int(data["file_size"]),
            chunk_size=int(data["chunk_size"]),
            algorithm=str(data["algorithm"]),
            file_digest=str(data["file_digest"]),
            file_sha256=str(data.get("file_sha256", "")),
            chunks=chunks,
        )

    def to_json(self) -> str:
        """Serialize the manifest as formatted JSON."""
        return json.dumps(self.to_dict(), indent=2)

    @classmethod
    def from_json(cls, raw: str) -> ChunkManifest:
        """Deserialize a ``ChunkManifest`` from JSON text."""
        return cls.from_dict(json.loads(raw))


def iter_file_chunks(
    path: str | Path,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    algorithm: str | None = None,
) -> Iterator[tuple[ChunkEntry, bytes]]:
    """Yield ``(ChunkEntry, chunk_bytes)`` one chunk at a time from *path*."""
    if chunk_size <= 0:
        raise ValueError("chunk_size must be positive")
    target = Path(path)
    file_size = target.stat().st_size
    alg, _ = create_hasher(algorithm)

    with target.open("rb") as fh:
        if file_size == 0:
            _, digest = hash_bytes(b"", alg)
            _, sha_hex = hash_bytes(b"", "sha256")
            yield ChunkEntry(0, 0, 0, alg, digest, sha_hex), b""
            return

        offset = 0
        index = 0
        while offset < file_size:
            data = fh.read(chunk_size)
            if not data:
                break
            _, digest = hash_bytes(data, alg)
            _, sha_hex = hash_bytes(data, "sha256")
            entry = ChunkEntry(
                index=index,
                offset=offset,
                size=len(data),
                algorithm=alg,
                digest=digest,
                sha256=sha_hex,
            )
            yield entry, data
            offset += len(data)
            index += 1


def read_chunk_from_file(path: str | Path, offset: int, size: int) -> bytes:
    """Read a single chunk slice from *path* at *offset*."""
    with Path(path).open("rb") as fh:
        fh.seek(offset)
        return fh.read(size)


@dataclass(frozen=True)
class VerificationReport:
    """Result of verifying a partial or complete file against a ``ChunkManifest``."""

    valid_chunks: list[int]
    missing_chunks: list[int]
    corrupted_chunks: list[int]
    is_complete: bool


class ChunkVerifier:
    """Independent chunk verification and atomic ``*.part -> os.replace`` reconstruction."""

    @staticmethod
    def verify_chunk(data: bytes, entry: ChunkEntry) -> bool:
        """Verify *data* length and cryptographic digest against *entry*."""
        if len(data) != entry.size:
            return False
        _, digest = hash_bytes(data, entry.algorithm)
        if digest.lower() != entry.digest.lower():
            return False
        if entry.sha256:
            _, sha_hex = hash_bytes(data, "sha256")
            if sha_hex.lower() != entry.sha256.lower():
                return False
        return True

    @staticmethod
    def verify_part_file(part_path: str | Path, manifest: ChunkManifest) -> VerificationReport:
        """Inspect *part_path* and classify each chunk as valid, missing, or corrupted."""
        target = Path(part_path)
        valid: list[int] = []
        missing: list[int] = []
        corrupted: list[int] = []

        if not target.is_file():
            missing = [c.index for c in manifest.chunks]
            return VerificationReport(valid, missing, corrupted, False)

        actual_size = target.stat().st_size
        with target.open("rb") as fh:
            for entry in manifest.chunks:
                if actual_size < entry.offset + entry.size:
                    missing.append(entry.index)
                    continue
                fh.seek(entry.offset)
                # Stream-verify chunk in READ_BLOCK_SIZE pieces to keep RAM bounded
                _, primary = create_hasher(entry.algorithm)
                sha = hashlib.sha256()
                rem = entry.size
                read_total = 0
                while rem > 0:
                    blk = fh.read(min(READ_BLOCK_SIZE, rem))
                    if not blk:
                        break
                    primary.update(blk)
                    sha.update(blk)
                    read_total += len(blk)
                    rem -= len(blk)

                if read_total != entry.size:
                    missing.append(entry.index)
                elif primary.hexdigest().lower() != entry.digest.lower():
                    corrupted.append(entry.index)
                elif entry.sha256 and sha.hexdigest().lower() != entry.sha256.lower():
                    corrupted.append(entry.index)
                else:
                    valid.append(entry.index)

        is_complete = not missing and not corrupted and actual_size == manifest.file_size
        return VerificationReport(valid, missing, corrupted, is_complete)

    @staticmethod
    def write_chunk(part_path: str | Path, entry: ChunkEntry, data: bytes) -> None:
        """Verify *data* against *entry* and write it at ``entry.offset`` in *part_path*."""
        if not ChunkVerifier.verify_chunk(data, entry):
            raise ValueError(f"chunk {entry.index} failed integrity verification")
        target = Path(part_path)
        target.parent.mkdir(parents=True, exist_ok=True)
        mode = "r+b" if target.exists() else "w+b"
        with target.open(mode) as fh:
            fh.seek(entry.offset)
            fh.write(data)
            fh.flush()

    @staticmethod
    def reconstruct_file(
        manifest: ChunkManifest,
        dest_path: str | Path,
        *,
        chunk_provider: Callable[[ChunkEntry], bytes] | None = None,
        part_path: str | Path | None = None,
    ) -> Path:
        """Reconstruct *dest_path* via *part_path*, verify all chunks + full file, then ``os.replace``."""
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        staging = Path(part_path) if part_path is not None else Path(f"{dest}.part")

        if chunk_provider is not None:
            if not staging.exists():
                staging.write_bytes(b"")
            report = ChunkVerifier.verify_part_file(staging, manifest)
            needed = set(report.missing_chunks) | set(report.corrupted_chunks)
            for entry in manifest.chunks:
                if entry.index in needed:
                    data = chunk_provider(entry)
                    ChunkVerifier.write_chunk(staging, entry, data)

        final_report = ChunkVerifier.verify_part_file(staging, manifest)
        if not final_report.is_complete:
            raise ValueError(
                f"cannot commit {dest}: missing={final_report.missing_chunks}, "
                f"corrupted={final_report.corrupted_chunks}"
            )

        file_check = verify_file(
            staging,
            expected_hash=manifest.file_digest,
            expected_alg=manifest.algorithm,
            expected_sha256=manifest.file_sha256 or None,
        )
        if not file_check["verified"]:
            raise ValueError(f"whole-file hash mismatch for {staging}")

        os.replace(staging, dest)
        return dest


def available_ram_bytes() -> int:
    """Estimate available system RAM in bytes using stdlib/OS primitives."""
    try:
        meminfo = Path("/proc/meminfo")
        if meminfo.is_file():
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemAvailable:"):
                    kb = int(line.split()[1])
                    return kb * 1024
            for line in meminfo.read_text(encoding="utf-8", errors="ignore").splitlines():
                if line.startswith("MemTotal:"):
                    kb = int(line.split()[1])
                    return kb * 1024
    except Exception:
        pass

    if os.name == "nt":
        try:
            class _MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            stat = _MEMORYSTATUSEX()
            stat.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
                return int(stat.ullAvailPhys)
        except Exception:
            pass

    if hasattr(os, "sysconf"):
        try:
            page_size = os.sysconf("SC_PAGE_SIZE")
            phys_pages = os.sysconf("SC_PHYS_PAGES")
            if page_size > 0 and phys_pages > 0:
                return int(page_size * phys_pages)
        except Exception:
            pass

    return 512 * 1024 * 1024


class AdaptiveParallelismController:
    """Bounded ``ThreadPoolExecutor`` controller capped by CPU count and available RAM."""

    def __init__(self, profile: str = "balanced", chunk_size: int = DEFAULT_CHUNK_SIZE) -> None:
        norm = profile.strip().lower()
        if norm not in PARALLEL_PROFILES:
            raise ValueError(f"unknown parallelism profile: {profile!r}")
        self.profile = norm
        self.chunk_size = max(1, int(chunk_size))

    def recommended_workers(self, requested: int | None = None) -> int:
        """Compute bounded worker count from CPU cores, RAM budget, and profile."""
        cpu = max(1, os.cpu_count() or 1)
        ram = max(1, available_ram_bytes())
        # Keep in-flight chunk buffers within 25% of available RAM
        ram_cap = max(1, int((ram * 0.25) // self.chunk_size))

        if self.profile == "conservative":
            cap = min(2, cpu, ram_cap)
        elif self.profile == "balanced":
            cap = min(max(2, cpu // 2), 8, cpu, ram_cap)
        else:  # high
            cap = min(cpu, 16, ram_cap)

        if requested is not None:
            cap = min(max(1, int(requested)), cpu, ram_cap)
        return max(1, cap)

    def executor(self, requested: int | None = None) -> ThreadPoolExecutor:
        """Create a bounded ``ThreadPoolExecutor`` for parallel chunk work."""
        return ThreadPoolExecutor(max_workers=self.recommended_workers(requested))


@dataclass(frozen=True)
class ConflictResolution:
    """Outcome of resolving a destination file conflict."""

    action: str  # write | skip | rename | replace | resume | identical
    target_path: Path
    part_path: Path | None = None
    reason: str = ""
    identical: bool = False


def _find_existing_case_aware(directory: Path, filename: str) -> Path | None:
    """Return an existing path in *directory* matching *filename* (case-aware on case-insensitive FS)."""
    exact = directory / filename
    if exact.exists():
        return exact
    if not directory.is_dir():
        return None
    low = filename.lower()
    try:
        for entry in os.scandir(directory):
            if entry.name.lower() == low:
                # On a case-insensitive FS, `exact.exists()` would already be True for
                # the same underlying inode, unless a non-existent/dangling state occurred;
                # check `os.path.samefile` or `os.path.exists(exact)` to confirm collision.
                candidate = Path(entry.path)
                try:
                    if exact.exists() and os.path.samefile(exact, candidate):
                        return candidate
                except OSError:
                    pass
    except OSError:
        pass
    return None


def _next_unique_path(directory: Path, filename: str) -> Path:
    """Return a non-colliding ``stem (n).ext`` path in *directory*."""
    stem, ext = os.path.splitext(filename)
    n = 1
    while True:
        candidate_name = f"{stem} ({n}){ext}"
        if _find_existing_case_aware(directory, candidate_name) is None:
            return directory / candidate_name
        n += 1


def resolve_file_conflict(
    dest_dir: str | Path,
    filename: str,
    policy: str = "rename",
    *,
    source_hash: str | None = None,
    source_alg: str | None = None,
    source_size: int | None = None,
) -> ConflictResolution:
    """Resolve destination collisions safely across case-sensitive and case-insensitive FS."""
    pol = (policy or "rename").strip().lower()
    if pol not in CONFLICT_POLICIES:
        raise ValueError(f"unsupported conflict policy: {policy!r}")

    directory = Path(dest_dir)
    directory.mkdir(parents=True, exist_ok=True)
    target = directory / filename
    part = Path(f"{target}.part")
    existing = _find_existing_case_aware(directory, filename)

    if pol == "resume_partial":
        if existing is not None and source_hash is not None:
            if source_size is None or existing.stat().st_size == source_size:
                info = verify_file(existing, expected_hash=source_hash, expected_alg=source_alg)
                if info["verified"]:
                    return ConflictResolution("identical", existing, reason="destination matches source hash", identical=True)
        if part.is_file():
            return ConflictResolution("resume", target, part_path=part, reason="resuming from existing .part file")
        if existing is None:
            return ConflictResolution("write", target, part_path=part, reason="no existing destination")
        renamed = _next_unique_path(directory, filename)
        return ConflictResolution("rename", renamed, part_path=Path(f"{renamed}.part"), reason="destination exists; renamed")

    if existing is None:
        return ConflictResolution("write", target, part_path=part, reason="no conflict")

    if pol == "skip":
        return ConflictResolution("skip", existing, reason="destination exists; skipped")

    if pol == "replace":
        return ConflictResolution("replace", existing, part_path=part, reason="destination exists; replacing")

    if pol in ("rename", "keep_both"):
        renamed = _next_unique_path(directory, filename)
        return ConflictResolution("rename", renamed, part_path=Path(f"{renamed}.part"), reason=f"policy={pol}; renamed")

    # compare_hash / detect_identical
    if source_hash is not None:
        size_matches = source_size is None or existing.stat().st_size == source_size
        if size_matches:
            info = verify_file(existing, expected_hash=source_hash, expected_alg=source_alg)
            if info["verified"]:
                return ConflictResolution("identical", existing, reason="identical hash; skipping transfer", identical=True)

    renamed = _next_unique_path(directory, filename)
    return ConflictResolution("rename", renamed, part_path=Path(f"{renamed}.part"), reason="content differs; renamed")
