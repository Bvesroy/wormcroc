#!/usr/bin/env node
"use strict";

// npm postinstall: on Termux only, make `npm install -g wormcroc` work
// standalone. A fresh Termux has Node (after `pkg install nodejs`) but no
// Python, which wormcroc.py needs. This script best-effort provisions
// Python via pkg and an isolated venv (with segno for QR codes) at
// $PREFIX/share/wormcroc/venv -- the same location install.sh and
// bin/wormcroc.js already probe. It also provisions the transfer engines
// (croc via pkg, magic-wormhole via pip) at parity with install.sh's
// WORMCROC_INSTALL_ENGINES handling, so `npm install -g wormcroc` on a
// fresh Termux yields a working wormcroc, not just a launcher. It never
// fails the npm install: every step warns and exits 0 so desktop installs
// are completely unaffected. Opt out with WORMCROC_NO_AUTO_INSTALL=1, or
// limit engines with WORMCROC_INSTALL_ENGINES=croc|wormhole|both|none.

const { spawnSync } = require("child_process");
const fs = require("fs");
const path = require("path");

const DEFAULT_TERMUX_PREFIX = "/data/data/com.termux/files/usr";

function isTermux(env) {
  const e = env || process.env;
  return (
    (e.PREFIX || "").includes("com.termux") ||
    Boolean(e.TERMUX_VERSION) ||
    fs.existsSync("/data/data/com.termux/files/usr")
  );
}

function probePython(bin, env) {
  const res = spawnSync(
    bin,
    ["-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)"],
    { stdio: "ignore", env: env || process.env }
  );
  return !res.error && res.status === 0;
}

function findPython(env) {
  const e = env || process.env;
  const candidates = [];
  if (e.PREFIX) {
    candidates.push(
      path.join(e.PREFIX, "bin", "python3"),
      path.join(e.PREFIX, "bin", "python")
    );
  }
  candidates.push("python3", "python");
  for (const bin of candidates) {
    if (probePython(bin, e)) return bin;
  }
  return null;
}

function main() {
  if (!isTermux()) return 0;
  if (process.env.WORMCROC_NO_AUTO_INSTALL === "1") {
    console.log("wormcroc: Termux auto-provisioning skipped (WORMCROC_NO_AUTO_INSTALL=1).");
    console.log("wormcroc: ensure Python 3.8+ is available: pkg install python");
    console.log("wormcroc: engines: pkg install croc  (and for wormhole: pip install magic-wormhole)");
    return 0;
  }

  let py = findPython();
  if (!py) {
    console.log("wormcroc: Python 3 not found on Termux - installing it via pkg (one-time setup)...");
    const res = spawnSync("pkg", ["install", "-y", "python"], { stdio: "inherit" });
    if (res.error || res.status !== 0) {
      console.warn("wormcroc: could not auto-install Python. Run manually: pkg install python");
      return 0;
    }
    py = findPython();
  }
  if (!py) {
    console.warn("wormcroc: Python 3.8+ still not found. Run manually: pkg install python");
    return 0;
  }

  const prefix = process.env.PREFIX || DEFAULT_TERMUX_PREFIX;
  const venvDir = path.join(prefix, "share", "wormcroc", "venv");
  const venvPy = path.join(venvDir, "bin", "python");

  if (!fs.existsSync(venvPy)) {
    fs.mkdirSync(path.dirname(venvDir), { recursive: true });
    const res = spawnSync(py, ["-m", "venv", venvDir], { stdio: "inherit" });
    if (res.error || res.status !== 0) {
      console.warn("wormcroc: venv creation failed; wormcroc will use system Python.");
      return 0;
    }
    console.log(`wormcroc: created isolated venv at ${venvDir}`);
  }

  if (fs.existsSync(venvPy)) {
    const pip = spawnSync(venvPy, ["-m", "pip", "install", "--quiet", "segno"], {
      stdio: "inherit",
      timeout: 180000,
    });
    if (!pip.error && pip.status === 0) {
      console.log("wormcroc: segno installed in venv (QR support enabled)");
    } else {
      console.warn("wormcroc: could not install segno (offline?); QR features may be limited, wormcroc still works.");
    }
  }

  // Engines at parity with install.sh (WORMCROC_INSTALL_ENGINES, default both):
  // a fresh Termux has neither binary, and wormcroc needs at least one to
  // transfer anything. Each probe checks PATH then $PREFIX/bin explicitly
  // (the postinstall PATH may legitimately lack $PREFIX/bin).
  const engPref = (process.env.WORMCROC_INSTALL_ENGINES || "both").toLowerCase();
  const wantCroc = engPref === "both" || engPref === "croc";
  const wantWormhole = engPref === "both" || engPref === "wormhole";
  const probeBinary = (name) => {
    if (fs.existsSync(path.join(prefix, "bin", name))) return true;
    const res = spawnSync(name, ["--version"], { stdio: "ignore", timeout: 10000 });
    return !res.error && res.status === 0;
  };

  if (wantCroc && !probeBinary("croc")) {
    console.log("wormcroc: croc engine not found - installing it via pkg (one-time setup)...");
    const res = spawnSync("pkg", ["install", "-y", "croc"], { stdio: "inherit", timeout: 600000 });
    if (!res.error && res.status === 0 && probeBinary("croc")) {
      console.log("wormcroc: croc engine installed");
    } else {
      console.warn("wormcroc: could not auto-install croc. Run manually: pkg install croc");
    }
  }

  if (wantWormhole && !probeBinary("wormhole")) {
    console.log("wormcroc: magic-wormhole engine not found - installing it via pip (one-time setup)...");
    const res = spawnSync(py, ["-m", "pip", "install", "magic-wormhole"], {
      stdio: "inherit",
      timeout: 600000,
    });
    if (!res.error && res.status === 0 && probeBinary("wormhole")) {
      console.log("wormcroc: magic-wormhole engine installed");
    } else {
      console.warn("wormcroc: could not auto-install magic-wormhole. Run manually: pip install magic-wormhole");
    }
  }
  return 0;
}

if (require.main === module) {
  process.exit(main());
}

module.exports = { isTermux, findPython, probePython };
