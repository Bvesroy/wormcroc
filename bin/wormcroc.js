#!/usr/bin/env node
"use strict";

const { spawnSync } = require("child_process");
const fs = require("fs");
const os = require("os");
const path = require("path");

const pkgRoot = path.resolve(__dirname, "..");
const entryPy = path.join(pkgRoot, "wormcroc.py");

function pythonCandidates() {
  const candidates = [];
  if (process.platform === "win32") {
    const localApp = process.env.LOCALAPPDATA || path.join(os.homedir(), "AppData", "Local");
    const venvPy = path.join(localApp, "wormcroc", "venv", "Scripts", "python.exe");
    if (fs.existsSync(venvPy)) {
      candidates.push([venvPy, []]);
    }
    candidates.push(["python", []], ["python3", []], ["py", ["-3"]]);
  } else {
    const dataHome = process.env.XDG_DATA_HOME || path.join(os.homedir(), ".local", "share");
    const venvPy = path.join(dataHome, "wormcroc", "venv", "bin", "python");
    if (fs.existsSync(venvPy)) {
      candidates.push([venvPy, []]);
    }
    if (process.env.PREFIX) {
      const termuxVenv = path.join(process.env.PREFIX, "share", "wormcroc", "venv", "bin", "python");
      if (fs.existsSync(termuxVenv)) {
        candidates.push([termuxVenv, []]);
      }
    }
    candidates.push(["python3", []], ["python", []]);
  }
  return candidates;
}

function findPython() {
  for (const [bin, prefixArgs] of pythonCandidates()) {
    const probe = spawnSync(
      bin,
      [...prefixArgs, "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)"],
      { stdio: "ignore" }
    );
    if (probe.status === 0) {
      return { bin, prefixArgs };
    }
  }
  return null;
}

if (!fs.existsSync(entryPy)) {
  console.error("wormcroc error: wormcroc.py not found in package directory:", pkgRoot);
  process.exit(1);
}

const py = findPython();
if (!py) {
  console.error("wormcroc requires Python 3.8+ on PATH.");
  console.error("Install Python and re-run, or use the one-line installer:");
  console.error("  macOS/Linux: curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh");
  console.error("  Windows:     irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex");
  process.exit(1);
}

const res = spawnSync(py.bin, [...py.prefixArgs, entryPy, ...process.argv.slice(2)], {
  stdio: "inherit",
});

if (res.error) {
  console.error("wormcroc launch failed:", res.error.message);
  process.exit(1);
}
process.exit(res.status === null ? 1 : res.status);
