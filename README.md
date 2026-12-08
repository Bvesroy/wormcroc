# wormcroc

**One command for [croc](https://github.com/schollz/croc) and [magic-wormhole](https://github.com/magic-wormhole/magic-wormhole) — with drag & drop, on macOS, Linux, Windows, WSL and Termux.**

```
wormcroc send ~/Downloads/report.pdf

  wormcroc · croc  →  report.pdf (30.5 MB)

  ┌─────────────────────┐
  │   hence-antique-color   │
  └─────────────────────┘
  code copied to your clipboard (pbcopy)
  On the other machine, run:
    wormcroc get hence-antique-color
```

On the other side:

```
wormcroc get hence-antique-color
```

That is the whole idea. `wormcroc` is a thin, dependency-free layer that gives both
transfer engines the same verbs, fixes the file paths your terminal mangles when you
drop a file onto it, and figures out which engine a code belongs to so you never type
`croc` or `wormhole` again.

---

## Install

Pick the line for your machine. Every one of them needs **Python 3.8+** and **at least
one engine** (`croc` or `magic-wormhole`) — `wormcroc doctor` tells you what is missing.

### macOS / Linux

```sh
curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh
```

Then install an engine if you have none:

```sh
brew install croc magic-wormhole          # macOS
curl https://getcroc.schollz.com | bash   # Linux: croc
pipx install magic-wormhole               # Linux: magic-wormhole
```

### Termux (Android)

```sh
pkg install python croc
curl -fsSL https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.sh | sh

# optional second engine (needs a compiler, takes a few minutes)
pkg install rust binutils libffi openssl && pip install magic-wormhole
```

Files from `/sdcard` are reachable through the storage symlink:

```sh
termux-setup-storage
wormcroc send ~/storage/shared/Download/photo.jpg
```

### Windows (PowerShell)

```powershell
irm https://raw.githubusercontent.com/Bvesroy/wormcroc/main/install.ps1 | iex
```

Then install an engine:

```powershell
winget install schollz.croc      # croc
pip install magic-wormhole       # magic-wormhole (needs Python from python.org)
```

Open a **new** terminal afterwards so the PATH change takes effect.

### Manual install (any system, no script)

```sh
# download one file, put it on your PATH, done
curl -fsSLO https://raw.githubusercontent.com/Bvesroy/wormcroc/main/wormcroc.py
chmod +x wormcroc.py && mv wormcroc.py ~/.local/bin/wormcroc
```

### Update / uninstall

```sh
wormcroc update                                  # self-update in place
rm ~/.local/bin/wormcroc                         # uninstall (macOS/Linux)
```

---

## Drag & drop

Run `wormcroc` with no arguments and drag files straight into the terminal window:

```
  wormcroc › /Users/me/Invoices/Q3 report.pdf

  wormcroc · croc  →  Q3 report.pdf (1.2 MB)
```

Every terminal escapes dropped paths differently, and `wormcroc` accepts all of them:

| You drop / paste | What lands on the command line | Understood |
|---|---|---|
| Finder → Terminal.app | `/Users/me/My\ File.pdf` | yes |
| Finder → iTerm2 / most GUIs | `/Users/me/My File.pdf` | yes |
| Windows Explorer → cmd | `"C:\Users\me\My File.pdf"` | yes |
| Windows Explorer → PowerShell | `C:\Users\me\My File.pdf` | yes |
| Browser / web UI | `file:///Users/me/My%20File.pdf` | yes |
| Terminal with quoting | `'/Users/me/My File.pdf'` | yes |
| Several at once | `a.pdf b.pdf c.txt` | yes (packed for wormhole) |

If a path still does not resolve, you get a did-you-mean instead of a stack trace:

```
error: no such file or directory: /Users/me/My File.tx
  did you mean: /Users/me/My File.txt
```

---

## Commands

```
wormcroc                     interactive menu (drag & drop lives here)
wormcroc send <paths...>     send files or a folder  (croc by default)
wormcroc send --wormhole ... send with magic-wormhole
wormcroc send <folder>/      folders work as they are
wormcroc send --text "hi"    send a short text message
wormcroc get <code>          receive (engine auto-detected from the code)
wormcroc get <code> -o DIR   receive into a directory
wormcroc doctor              engines, clipboard, relay reachability
wormcroc update              update from GitHub
```

Shorthands, because you type these a lot:

```sh
wormcroc ~/Pictures/cat.jpg     # bare path  → send
wormcroc 4-purple-horse         # bare code  → receive
wormcroc https://getcroc.com/?code=hence-antique-color
```

Useful flags:

| Flag | Effect |
|---|---|
| `--croc` / `--wormhole` | force an engine (otherwise croc wins when both exist) |
| `--code my-secret-words` | use your own code phrase instead of a random one |
| `--qr` | print a scannable QR code for the receiver |
| `-o DIR` | receive into `DIR` (`get` only) |
| `--ask` | ask before accepting an incoming file (`get` only) |

Codes are always copied to your clipboard (`pbcopy` / `clip` / `wl-copy` / `xclip` /
`xsel` / `termux-clipboard-set`), so the receiver usually just pastes.

---

## Why two engines

| | croc | magic-wormhole |
|---|---|---|
| speed | very fast (parallel channels, native speed) | good |
| folders & many files | native | one item per code — `wormcroc` zips multiple files for you |
| browser receiver | yes, `getcroc.com/?code=...` | no |
| text messages | yes | yes |
| works when one relay is blocked | its own relay | its own relay |
| code shape | `word-word-word` | `123-word-word` |

`wormcroc` picks the engine from the code you paste, so the receiver never has to know
which one the sender used:

```
4-purple-horse        → magic-wormhole
hence-antique-color   → croc
```

Multi-file magic-wormhole transfers are packed into a single zip with the code as its
name, and the temp archive is deleted when the transfer ends.

---

## Security

Neither tool is a cloud upload: the file goes from your machine to the other machine,
encrypted end-to-end with a key derived from the code phrase. The relays only
introduce the two peers and fall back to forwarding ciphertext if the direct connection
cannot be punched through.

What that means in practice:

- **The code is the password.** Anyone with the code can receive the transfer. Share it
  over a different channel than the one carrying the file when it matters.
- **One code, one transfer.** Codes are single-use; re-sending needs a new one.
- **croc 11.7+ does not accept codes on the command line** (they leak into shell
  history). `wormcroc` passes them through the `CROC_SECRET` environment variable and
  falls back to the old positional form on older croc builds.
- `wormcroc` itself never phones home: no telemetry, no config file, no network calls
  except the engines it launches and `wormcroc update`.

---

## Troubleshooting

| Symptom | Fix |
|---|---|
| `neither croc nor magic-wormhole is installed` | `brew install croc` / `pipx install magic-wormhole` / `pkg install croc` |
| relay unreachable | corporate firewall — try the other engine: `wormcroc send --wormhole file` |
| `croc: command not found` right after install | open a new terminal, or `export PATH="$HOME/.local/bin:$PATH"` |
| Termux cannot read `/sdcard` | run `termux-setup-storage` once and grant the permission |
| Windows `.cmd` blocked by policy | use `python %LOCALAPPDATA%\wormcroc\wormcroc.py` or the generated `.ps1` |
| transfer stalls at 0% | both peers are behind symmetric NAT — the relay fallback is already automatic, just wait |

`wormcroc doctor` prints the version of each engine, the clipboard tool it found, and
whether both relays are reachable — attach that output to any bug report.

---

## Layout

```
wormcroc.py     the whole tool (single file, stdlib only)
install.sh      installer for macOS / Linux / Termux / WSL
install.ps1     installer for Windows PowerShell
```

## License

MIT — see [LICENSE](LICENSE). `croc` and `magic-wormhole` are separate projects under
their own licenses; this tool only drives them.
