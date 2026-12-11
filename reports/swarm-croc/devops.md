# Termux (Android aarch64) — correct install of schollz/croc for wormcroc

**Verdict: use the Termux package — `pkg install croc` (package name `croc`, repo `termux-main`, aarch64).**
Binary lands at `$PREFIX/bin/croc` = `/data/data/com.termux/files/usr/bin/croc`, which is already
the first (only) entry of `PATH` in every normal Termux shell mode measured on the F23 phone below,
so wormcroc's bare `shutil.which("croc")` finds it with no PATH edits. Do **not** use upstream's
`curl https://getcroc.schollz.com | bash` installer or a GitHub release tarball on Termux (see §4).

Read-only verification only — nothing was installed on any device for this check.

## 1. Evidence from the phone (`ssh -o BatchMode=yes phone`, read-only)

```
PREFIX=/data/data/com.termux/files/usr
PATH=/data/data/com.termux/files/usr/bin
aarch64
croc:
  Installed: 1:11.7.2
  Candidate: 1:11.7.2
  Version table:
 *** 1:11.7.2 500
        500 https://mirrors.nguyenhoang.cloud/termux/termux-main stable/main aarch64 Packages
        100 /data/data/com.termux/files/usr/var/lib/dpkg/status
---
/data/data/com.termux/files/usr/bin/croc
ii  croc  1:11.7.2  aarch64  Easily and securely send things from one computer to another
```

`apt-cache show croc` (phone): `Package: croc`, `Version: 1:11.7.2`, `Architecture: aarch64`,
`Installed-Size: 23176`, `Filename: pool/main/c/croc/croc_1:11.7.2_aarch64.deb`.

Binary on disk: `-rwx------ u0_a310 … /data/data/com.termux/files/usr/bin/croc` (23,686,128 bytes,
ELF `002 001 001` = 64-bit LSB), and `croc --version` → `croc version 11.7.2`.

Note the Debian **epoch** `1:` in `1:11.7.2` — it is packaging metadata, not upstream versioning.
`croc --version` prints plain `11.7.2`, which is what wormcroc parses
(`wormcroc/engines.py:337-347`: regex `(\d+)\.(\d+)\.(\d+)`, `>= (11,7,0)` ⇒ `uses_env_secret=True`
⇒ wormcroc passes `CROC_SECRET`). Mirror host (`mirrors.nguyenhoang.cloud`) will vary by device/region;
the repo name `termux-main` and arch `aarch64` are the invariant parts. The phone already has croc
installed, so on that device no install is needed — the commands in §5 are for a fresh Termux.

## 2. Evidence from wormcroc source

- `wormcroc/engines.py:155-161` — `INSTALL_HINTS["croc"]["termux"] = "pkg install croc"` (correct; this
  hint is only shown when `os_label()` returns `"termux"`). The Linux hint on line 158 is the
  `curl https://getcroc.schollz.com | bash` one — not for Termux.
- `wormcroc/utils.py:16` — `IS_TERMUX = os.environ.get("PREFIX", "").startswith("/data/data/com.termux")`;
  `utils.py:99-102` `os_label()` returns `"termux"` iff `IS_TERMUX`.
- `wormcroc/utils.py:94-96` — `have(binary)` is plain `shutil.which(binary) is not None`. There is no
  hardcoded `$PREFIX/bin/croc` fallback anywhere in `engines.py` (`engine_version()` lines 320-334 also
  invokes bare `croc`). **Consequence: croc must be reachable via `PATH`; no PATH entry ⇒ wormcroc
  reports croc missing even if the binary exists on disk.**
- `wormcroc/engines.py:350-362` — `install_hint()`/`require_engine()` print the Termux hint only under
  the `PREFIX` condition above; with `PREFIX` unset they fall back to the Linux hint.

End-to-end on the phone (wormcroc 3.0.0 there): `wormcroc doctor --no-net --engines` →
`platform Android aarch64 [termux]`, `OK croc croc version 11.7.2`, adapter health `ok=True … uses_env_secret: True`.

## 3. PATH in Termux: interactive vs non-login (measured on phone)

All three normal entry points gave identical results — `PATH=/data/data/com.termux/files/usr/bin`,
`PREFIX=/data/data/com.termux/files/usr`, `command -v croc` → `/data/data/com.termux/files/usr/bin/croc`:

| Invocation | PATH | croc found? |
|---|---|---|
| SSH non-login non-interactive (`ssh phone '…'`) | `$PREFIX/bin` | yes |
| `bash -lc` (login shell) | `$PREFIX/bin` | yes |
| `bash -ic` (interactive shell) | `$PREFIX/bin` | yes |

So wormcroc launched from a Termux shell (normal case) inherits a correct PATH — no Termux PATH
gotcha in the normal path. Two edge cases worth knowing:

1. **Stripped environment (`env -i`)**: `env -i bash -c 'command -v croc'` still resolved croc because
   Termux's bash falls back to a built-in default `PATH=/data/data/com.termux/files/usr/bin:.` — but
   `PREFIX` was **empty**, so wormcroc would mis-detect the platform as `linux` (per `utils.py:16`)
   and show the wrong (getcroc curl) install hint, even though detection of croc itself would pass.
   If you ever launch wormcroc with a stripped env (cron, `RUN_COMMAND` intent, `env -i` wrappers),
   set both explicitly:
   `PREFIX=/data/data/com.termux/files/usr PATH=/data/data/com.termux/files/usr/bin:$PATH wormcroc …`
   (use `"$PREFIX/bin"` in place of the literal once `PREFIX` is set).
2. **User PATH edits**: if `~/.bashrc`/`~/.profile` replaces (rather than appends to) `PATH` and drops
   `$PREFIX/bin`, `shutil.which("croc")` fails. Keep `$PREFIX/bin` in `PATH`; `$PREFIX` itself is set
   by the Termux environment (confirmed in `env` on phone: `PREFIX`, `TERMUX__PREFIX`, `PATH` all present
   in sshd sessions too), so no export is needed in shell rc files.

## 4. What not to do on Termux

- `curl https://getcroc.schollz.com | bash` (wormcroc's *Linux* hint, `engines.py:158`): installs an
  upstream Linux binary (glibc/dynamic-loader assumptions) instead of the Termux/Bionic build, bypasses
  Termux packaging/signing, and would not land at `$PREFIX/bin/croc`. Not verified to run on Android —
  don't use it here.
- Manually downloading schollz/croc GitHub release tarballs: same mismatch risk; the Termux-main `.deb`
  (`pool/main/c/croc/croc_1:11.7.2_aarch64.deb`) is the maintained, signed-repo build for this platform.

## 5. Exact install + verify commands (fresh Termux, aarch64)

```sh
# Install (idempotent; safe to re-run on a device that already has it)
pkg update
pkg install -y croc
# equivalent without the pkg wrapper:
#   apt update && apt install -y croc

# Verify package state
apt-cache policy croc
#   croc:
#     Installed: 1:11.7.2
#     Candidate: 1:11.7.2
#        500 https://<mirror>/termux/termux-main stable/main aarch64 Packages

# Verify binary path + version + PATH
command -v croc                      # expect: /data/data/com.termux/files/usr/bin/croc
ls -l "$PREFIX/bin/croc"             # expect: -rwx------ … $PREFIX/bin/croc
"$PREFIX/bin/croc" --version         # expect: croc version 11.7.2
croc --version                       # expect: croc version 11.7.2
echo "$PREFIX"                       # expect: /data/data/com.termux/files/usr
echo "$PATH"                         # expect: /data/data/com.termux/files/usr/bin (…, $PREFIX/bin first)
dpkg -l croc                         # expect: ii croc 1:11.7.2 aarch64 …

# Verify wormcroc sees it
wormcroc doctor --no-net --engines   # expect: OK croc  croc version 11.7.2
```

If `wormcroc doctor` says `MISS croc … not on PATH` while the binary exists, the cause is a stripped
or user-edited environment (§3): relaunch from a normal Termux shell, or prefix the launch with
`PREFIX=/data/data/com.termux/files/usr PATH=$PREFIX/bin:$PATH`.

## 6. Summary

| Item | Value |
|---|---|
| Package name | `croc` (Termux `termux-main`, aarch64) |
| Version on phone | `1:11.7.2` (Debian epoch 1; upstream `11.7.2`) |
| Binary path | `$PREFIX/bin/croc` = `/data/data/com.termux/files/usr/bin/croc` |
| PATH requirement | `$PREFIX/bin` present — default in interactive, login, and sshd non-login shells on the phone |
| Install command | `pkg install -y croc` (matches `engines.py:159` hint) |
| wormcroc detection | `shutil.which("croc")` (`utils.py:94-96`); needs `PREFIX` set for correct Termux hint/label (`utils.py:16`) |
