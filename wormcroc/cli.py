"""Command-line interface and interactive menu for wormcroc."""

from __future__ import annotations

import argparse
import json
import os
import platform
import socket
import subprocess
import sys
import urllib.request
from typing import Any

from . import __version__
from .deeplink import (
    handle_receive_uri,
    handler_status,
    launch_in_terminal,
    register_url_handler,
)
from .config import (
    config_path,
    default_downloads_dir,
    get_config_value,
    load_config,
    reset_config,
    set_config_value,
)
from .engines import (
    clean_code,
    croc_uses_env_secret,
    detect_engine,
    engine_binary,
    engine_version,
    gen_code,
    install_hint,
    make_zip,
    require_engine,
    select_engine,
)
from .qr import cmd_qr, generate_qr
from .receive import do_recv
from .shortlink import canonical_url, create_short_link
from .updater import cmd_update
from .utils import (
    REPO,
    WINDOWS,
    Style,
    big_code,
    copy_to_clipboard,
    describe_missing,
    die,
    have,
    human_bytes,
    os_label,
    parse_file_args,
    path_size,
    prompt,
    resolve_paths,
    rule,
    say,
)

COMMANDS = {
    "send", "upload", "put",
    "get", "recv", "receive", "download", "fetch",
    "qr", "config",
    "handle-uri", "launch-uri", "register-handler", "handler-status",
    "doctor", "update", "menu", "help",
}

EPILOG = """examples:
  wormcroc                                  open the interactive menu
  wormcroc send report.pdf                   send a file
  wormcroc send --wormhole report.pdf        send with magic-wormhole
  wormcroc send --qr --qr-png report.pdf     show terminal QR + save SVG & PNG
  wormcroc send --short-link report.pdf      create a short link (if configured)
  wormcroc send ~/Downloads/photos/          send a whole folder
  wormcroc send --text "hello there"         send a short text message
  wormcroc get hence-antique-color           receive (engine auto-detected)
  wormcroc get 4-purple-horse -o ~/Downloads receive into a folder
  wormcroc qr hence-antique-color            generate a QR code for a transfer code
  wormcroc config set preferred_engine croc  save default transfer engine
  wormcroc ~/Pictures/cat.jpg                bare path works too
  wormcroc 4-purple-horse                    bare code works too
  wormcroc doctor                            check engines, segno, clipboard, relays

drag & drop:
  Run `wormcroc`, then drag files into the terminal window and press enter.
  macOS Terminal escapes spaces (My\\ File.pdf), iTerm2/PowerShell quote them
  ("My File.pdf"), browsers paste file:// URIs - all of it is understood.
"""


def _probe(host: str, port: int, timeout: float = 3.0) -> bool:
    """Return True if a TCP connection to *host*:*port* succeeds."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def _probe_http(url: str, timeout: float = 4.0) -> bool:
    """Return True if *url* responds with HTTP 2xx/3xx."""
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return 200 <= resp.status < 400
        except Exception:
            return False


def cmd_doctor(args: argparse.Namespace, cfg: dict[str, Any] | None = None) -> int:
    """Inspect platform, engines, segno, clipboard, config, relays, and mirrors."""
    cfg = cfg if cfg is not None else load_config()
    say("")
    say("  " + Style.bold("wormcroc") + f" {__version__}  " + Style.dim(f"({REPO})"))
    say(rule())
    say(f"  platform        {platform.system()} {platform.machine()}  [{os_label()}]")
    say(f"  python          {platform.python_version()}  ({sys.executable})")
    cpath = config_path()
    cstate = "exists" if cpath.is_file() else "default (not saved yet)"
    say(f"  config          {cpath}  " + Style.dim(f"[{cstate}]"))
    say("")

    ok = True
    for engine, binary in (("croc", "croc"), ("wormhole", "wormhole")):
        ver = engine_version(engine)
        if ver:
            say(f"  {Style.green('OK')}   {binary:<10} {Style.dim(ver)}")
        else:
            ok = False
            say(f"  {Style.yellow('MISS')} {binary:<10} not on PATH")
            say(f"         {install_hint(engine)}")

    try:
        import segno  # type: ignore

        say(f"  {Style.green('OK')}   {'segno':<10} {Style.dim(getattr(segno, '__version__', 'installed'))}")
    except ImportError:
        say(f"  {Style.yellow('MISS')} {'segno':<10} not installed (pip install segno)")

    clip = None
    clip_bins = ["clip"] if WINDOWS else (["pbcopy"] if sys.platform == "darwin" else ["wl-copy", "xclip", "xsel", "termux-clipboard-set", "clip.exe"])
    for c in clip_bins:
        if have(c):
            clip = c
            break
    say(f"  {Style.green('OK') if clip else Style.dim('--')}   clipboard  {clip or 'no clipboard tool found (codes will just be printed)'}")

    sl = cfg.get("shortlink", {})
    sl_prov = sl.get("provider", "none")
    sl_ep = sl.get("endpoint", "")
    sl_info = sl_prov if sl_prov == "none" else f"{sl_prov} ({sl_ep or 'no endpoint'})"
    say(f"  {Style.dim('--') if sl_prov == 'none' else Style.green('OK')}   shortlink  {sl_info}")

    try:
        h_status = handler_status()
        h_reg = bool(h_status.get("registered"))
        h_plat = h_status.get("platform", os_label())
        h_term = h_status.get("terminal") or "no terminal detected"
        if isinstance(h_term, list):
            h_term = " ".join(h_term)
        h_target = h_status.get("target") or "not registered"
        if h_reg:
            say(f"  {Style.green('OK')}   {'url-handler':<10} registered ({h_plat}: {h_target}; terminal: {h_term})")
        else:
            say(f"  {Style.yellow('MISS')} {'url-handler':<10} not registered (run: wormcroc register-handler)")
    except Exception as exc:
        say(f"  {Style.dim('--')}   {'url-handler':<10} unavailable ({exc})")

    if not getattr(args, "no_net", False):
        say("")
        if have("croc"):
            reachable = _probe("croc.schollz.com", 9009)
            say(f"  {'OK  ' if reachable else 'WARN'} relay      croc.schollz.com:9009 {'reachable' if reachable else 'unreachable (firewall? try: croc --relay \"\" ...)'}")
        if have("wormhole"):
            reachable = _probe("relay.magic-wormhole.io", 4000)
            say(f"  {'OK  ' if reachable else 'WARN'} relay      relay.magic-wormhole.io:4000 {'reachable' if reachable else 'unreachable (proxy/firewall?)'}")
        for mirror in cfg.get("mirrors", []):
            m_url = mirror.rstrip("/") + "/wormcroc.py"
            reachable = _probe_http(m_url)
            say(f"  {'OK  ' if reachable else 'WARN'} mirror     {mirror} {'reachable' if reachable else 'unreachable'}")

    say(rule())
    say("  " + (Style.green("ready") if ok else Style.yellow("install the missing engine above to send files")))
    say("")
    return 0 if ok else 1


def _announce_send(
    code: str,
    engine: str,
    qr_res: Any = None,
    sl_res: Any = None,
    payload: str | None = None,
) -> None:
    """Display transfer code, short link, receiving instructions, and QR code."""
    say(big_code(code))

    clip_target = sl_res.url if (sl_res and sl_res.shortened) else code
    copied = copy_to_clipboard(clip_target)
    if copied:
        what = "short link" if (sl_res and sl_res.shortened) else "code"
        say(Style.dim(f"  {what} copied to your clipboard ({copied})"))

    if qr_res:
        say("")
        say(qr_res.terminal)
        say("")
        say("  " + Style.bold("Scan with the receiving device's camera."))
        say(f"  QR URI  : {Style.dim(qr_res.payload)}")
        if qr_res.svg_path:
            say("  " + Style.dim(f"QR SVG saved: {qr_res.svg_path}"))
        if qr_res.png_path:
            say("  " + Style.dim(f"QR PNG saved: {qr_res.png_path}"))
        say("")

    say(f"  Engine  : {Style.cyan(engine)}")
    if payload:
        say(f"  Item    : {payload}")
    say(f"  Status  : {Style.yellow('Waiting for receiver...')}")
    say("")

    say("  " + Style.bold("Fallback command:"))
    say("    " + Style.cyan(f"wormcroc get {code}"))
    if engine == "croc":
        say("    " + Style.dim(f"croc {code}"))
        c_url = canonical_url(code, engine)
        if sl_res and sl_res.shortened:
            say("  " + Style.bold("Short link:"))
            say("    " + Style.cyan(sl_res.url))
        if c_url:
            say("  " + Style.bold("or open in a browser:"))
            say("    " + Style.cyan(c_url))
    else:
        say("    " + Style.dim(f"wormhole receive {code}"))

    if not have("wormhole") or not have("croc"):
        say("  " + Style.dim("(the receiver only needs one of the two engines)"))

    say("")
    say(rule())
    say("")


def do_send(
    paths: list[str],
    engine: str | None = None,
    text: str | None = None,
    qr: bool | None = None,
    qr_png: bool = False,
    short_link: bool = False,
    custom_code: str | None = None,
    cfg: dict[str, Any] | None = None,
    interactive: bool = False,
) -> int:
    """Prepare payload, optional QR & short link, and invoke the transfer engine."""
    cfg = cfg if cfg is not None else load_config()
    engine = select_engine(engine, cfg=cfg, interactive=interactive)
    require_engine(engine)

    tmp_zip = None
    code = custom_code or gen_code(engine)
    if text is not None:
        payload = f"text ({len(text)} chars)"
    else:
        if not paths:
            die("nothing to send")
        if engine == "wormhole" and len(paths) > 1:
            try:
                tmp_zip = make_zip(paths, code)
            except Exception as exc:
                die(f"could not pack {len(paths)} items into one archive: {exc}")
            payload = f"{len(paths)} items packed into {os.path.basename(tmp_zip)}"
        elif len(paths) == 1:
            p = paths[0]
            size = human_bytes(path_size(p))
            payload = f"{os.path.basename(p.rstrip(os.sep))} ({size})" + ("  [folder]" if os.path.isdir(p) else "")
        else:
            payload = f"{len(paths)} items"

    want_short = short_link or bool(cfg.get("shortlink", {}).get("auto", False))
    sl_res = None
    if want_short:
        sl_res = create_short_link(code, engine, cfg=cfg)
        if sl_res.error and short_link:
            say("  " + Style.yellow(f"short-link skipped: {sl_res.error}"))

    show_qr = cfg.get("qr_auto", True) if qr is None else qr
    if qr_png:
        show_qr = True

    qr_res = None
    if show_qr:
        qr_fmt = cfg.get("qr_format", "svg")
        save_svg = qr_fmt in ("svg", "both")
        save_png = qr_fmt in ("png", "both") or qr_png
        qr_url = sl_res.url if (sl_res and sl_res.shortened) else None
        qr_mode = cfg.get("qr_mode", "uri")
        landing_url = (
            cfg.get("landing_url")
            or os.environ.get("WORMCROC_LANDING_URL")
            or None
        )
        transfer_type = (
            "text"
            if text is not None
            else ("folder" if len(paths) == 1 and os.path.isdir(paths[0]) else "file")
        )
        try:
            qr_res = generate_qr(
                code,
                engine,
                export_dir=cfg.get("qr_export_dir") or None,
                save_svg=save_svg,
                save_png=save_png,
                url=qr_url,
                mode=qr_mode,
                landing_url=landing_url,
                transfer_type=transfer_type,
            )
        except Exception as exc:
            say("  " + Style.yellow(f"QR generation skipped: {exc}"))

    say("")
    say(f"  {Style.bold('wormcroc')} " + Style.dim(f"· {engine}") + "  →  " + payload)
    _announce_send(code, engine, qr_res=qr_res, sl_res=sl_res, payload=payload)

    env = dict(os.environ)
    if engine == "croc":
        cmd = ["croc", "send"]
        if croc_uses_env_secret():
            env["CROC_SECRET"] = code
        else:
            cmd += ["--code", code]
        cmd += (["--text", text] if text is not None else paths)
    else:
        cmd = ["wormhole", "send", "--code", code]
        cmd += (["--text", text] if text is not None else [tmp_zip or paths[0]])

    try:
        rc = subprocess.call(cmd, env=env)
    except KeyboardInterrupt:
        say("\n  cancelled")
        rc = 130
    finally:
        if tmp_zip and os.path.exists(tmp_zip):
            try:
                os.remove(tmp_zip)
            except OSError:
                pass
    return rc


def cmd_config(args: argparse.Namespace) -> int:
    """Handle ``wormcroc config`` subcommands."""
    action = getattr(args, "config_action", None) or "show"
    if action == "path":
        say(str(config_path()))
        return 0
    if action == "reset":
        cfg = reset_config()
        say(Style.green(f"  config reset to defaults ({config_path()})"))
        say(json.dumps(cfg, indent=2))
        return 0
    if action == "get":
        try:
            val = get_config_value(args.key)
        except KeyError as exc:
            die(str(exc))
        say(json.dumps(val) if isinstance(val, (dict, list, bool)) else str(val))
        return 0
    if action == "set":
        try:
            cfg = set_config_value(args.key, args.value)
            val = get_config_value(args.key, cfg=cfg)
        except (KeyError, ValueError, json.JSONDecodeError) as exc:
            die(str(exc))
        say(Style.green(f"  {args.key} = {json.dumps(val)}"))
        return 0

    cfg = load_config()
    say(f"# {config_path()}")
    say(json.dumps(cfg, indent=2))
    return 0


def show_menu(cfg: dict[str, Any] | None = None) -> None:
    """Print the interactive wormcroc menu."""
    cfg = cfg if cfg is not None else load_config()
    pref = cfg.get("preferred_engine", "ask")
    recv_dir = cfg.get("default_receive_dir") or default_downloads_dir()

    say("")
    say("  " + Style.bold("wormcroc") + f" {__version__}  " + Style.dim(REPO))
    say(rule())
    engines = []
    for e in ("croc", "wormhole"):
        v = engine_version(e)
        engines.append(
            (Style.green("● ") if v else Style.yellow("○ "))
            + e
            + (Style.dim(" " + v) if v else Style.dim(" (not installed)"))
        )
    say("  " + "   ".join(engines))
    say("  " + Style.dim(f"preferred: {pref}   receive dir: {recv_dir}"))
    say(rule())
    say("   " + Style.bold("1") + "  send files or a folder      " + Style.dim("croc - fastest"))
    say("   " + Style.bold("2") + "  send files or a folder      " + Style.dim("magic-wormhole"))
    say("   " + Style.bold("3") + "  send text")
    say("   " + Style.bold("4") + "  receive  " + Style.dim("(paste a code)"))
    say("   " + Style.bold("5") + "  doctor   " + Style.dim("(check install & relays)"))
    say("   " + Style.bold("6") + "  qr       " + Style.dim("(generate QR for a code)"))
    say("   " + Style.bold("7") + "  config   " + Style.dim("(view or change settings)"))
    say("   " + Style.bold("q") + "  quit")
    say(rule())
    say("  " + Style.dim("Drag a file into this window (or type a path) to send it right away."))
    say("  " + Style.dim("Type a code (for example 4-purple-horse) to receive."))
    say("")


def send_flow(
    raw_args: list[str],
    engine: str | None,
    cfg: dict[str, Any] | None = None,
    interactive: bool = False,
) -> int:
    """Resolve paths and start a send transfer."""
    paths, bad = resolve_paths(raw_args)
    if bad:
        die(describe_missing(bad[0]))
    if not paths:
        say("  " + Style.dim("no files given"))
        return 1
    total = sum(path_size(p) for p in paths)
    say("  " + Style.dim(f"{len(paths)} item(s), {human_bytes(total)}"))
    return do_send(paths, engine, cfg=cfg, interactive=interactive)


def recv_flow(
    code: str,
    engine: str | None = None,
    dest: str | None = None,
    cfg: dict[str, Any] | None = None,
    interactive: bool = False,
) -> int:
    """Start a receive transfer."""
    return do_recv(code, engine=engine, dest=dest, yes=True, cfg=cfg, interactive=interactive)


def interactive() -> int:
    """Run the interactive drag-and-drop menu loop."""
    cfg = load_config()
    show_menu(cfg)
    while True:
        line = prompt()
        if line is None:
            return 0
        line = line.strip()
        if not line:
            continue
        low = line.lower()
        if low in ("q", "quit", "exit"):
            return 0
        if low in ("h", "help", "?"):
            cfg = load_config()
            show_menu(cfg)
            continue
        if low in ("1", "2"):
            engine = "croc" if low == "1" else "wormhole"
            if not have(engine_binary(engine)):
                say("  " + Style.yellow(f"{engine} is not installed."))
                say("  " + install_hint(engine))
                continue
            typed = prompt("  drag files here or type a path › ")
            if typed is None or not typed.strip():
                continue
            try:
                send_flow(parse_file_args(typed), engine, cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue
        if low == "3":
            try:
                eng = select_engine(None, cfg=cfg, interactive=True)
            except SystemExit:
                continue
            msg = prompt("  text to send › ")
            if msg is None or not msg.strip():
                continue
            try:
                do_send([], eng, text=msg, cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue
        if low in ("4", "get", "recv", "receive"):
            code = prompt("  paste the code › ")
            if code is None or not code.strip():
                continue
            parts = parse_file_args(code)
            try:
                recv_flow(parts[0] if parts else code, cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue
        if low in ("5", "doctor"):
            cmd_doctor(argparse.Namespace(no_net=False), cfg=cfg)
            continue
        if low in ("6", "qr"):
            code = prompt("  enter code for QR › ")
            if code is None or not code.strip():
                continue
            try:
                cmd_qr(
                    argparse.Namespace(
                        code=code.strip(),
                        engine=None,
                        svg=None,
                        png=None,
                        no_terminal=False,
                    ),
                    cfg=cfg,
                )
            except SystemExit:
                pass
            say("")
            continue
        if low in ("7", "config"):
            cmd_config(argparse.Namespace(config_action="show"))
            say("  " + Style.dim("Use `wormcroc config set <key> <value>` to change settings."))
            continue

        if low.startswith(("get ", "recv ", "receive ", "download ")):
            rest = line.split(" ", 1)[1].strip()
            parts = parse_file_args(rest)
            if parts:
                try:
                    recv_flow(
                        parts[0],
                        dest=parts[1] if len(parts) > 1 else None,
                        cfg=cfg,
                        interactive=True,
                    )
                except SystemExit:
                    pass
                say("")
            continue

        guessed = detect_engine(clean_code(line))
        if guessed and " " not in line:
            try:
                recv_flow(clean_code(line), cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue

        # Anything else is treated as one or more paths (drag & drop).
        try:
            send_flow(parse_file_args(line), None, cfg=cfg, interactive=True)
        except SystemExit:
            pass
        say("")


def build_parser() -> argparse.ArgumentParser:
    """Construct the CLI argument parser."""
    p = argparse.ArgumentParser(
        prog="wormcroc",
        description="Send files between any two machines with croc or magic-wormhole.",
        epilog=EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"wormcroc {__version__}")
    sub = p.add_subparsers(dest="cmd")

    sp = sub.add_parser("send", aliases=["upload", "put"], help="send files, a folder or text")
    sp.add_argument("paths", nargs="*", help="files or folders (drag & drop works)")
    sp.add_argument("--croc", dest="engine", action="store_const", const="croc", help="use croc")
    sp.add_argument("--wormhole", dest="engine", action="store_const", const="wormhole", help="use magic-wormhole")
    sp.add_argument("--text", metavar="MESSAGE", help="send a short text message instead of files")
    sp.add_argument("--code", metavar="CODE", help="use your own code phrase")
    sp.add_argument("--qr", dest="qr", action="store_true", default=None, help="show a QR code and save SVG")
    sp.add_argument("--no-qr", dest="qr", action="store_false", help="disable QR code display/export")
    sp.add_argument("--qr-png", action="store_true", help="also export QR code as PNG")
    sp.add_argument("--short-link", action="store_true", help="create a short link via configured provider")

    gp = sub.add_parser("get", aliases=["recv", "receive", "download", "fetch"], help="receive a transfer")
    gp.add_argument("code", help="the code phrase (or the getcroc.com link)")
    gp.add_argument("-o", "--out", metavar="DIR", help="save into this directory")
    gp.add_argument("--croc", dest="engine", action="store_const", const="croc", help="force croc")
    gp.add_argument("--wormhole", dest="engine", action="store_const", const="wormhole", help="force magic-wormhole")
    gp.add_argument("--ask", action="store_true", help="ask before accepting (default: accept automatically)")
    gp.add_argument("--overwrite", dest="overwrite_policy", action="store_const", const="overwrite", help="overwrite existing files")
    gp.add_argument("--rename", dest="overwrite_policy", action="store_const", const="rename", help="rename incoming files on collision")
    gp.add_argument("--skip", dest="overwrite_policy", action="store_const", const="skip", help="skip files that already exist")

    qp = sub.add_parser("qr", help="generate a QR code for an existing transfer code")
    qp.add_argument("code", help="transfer code or getcroc.com link")
    qp.add_argument("--engine", choices=("croc", "wormhole"), help="override engine detection")
    qp.add_argument("--mode", choices=("uri", "https", "raw"), default=None, help="QR payload mode (default: uri)")
    qp.add_argument("--svg", metavar="PATH", help="save SVG QR code to this path")
    qp.add_argument("--png", metavar="PATH", help="save PNG QR code to this path")
    qp.add_argument("--no-terminal", action="store_true", help="do not print QR code in terminal")

    hp = sub.add_parser("handle-uri", help="validate and receive from a wormcroc:// URI")
    hp.add_argument("uri", help="wormcroc://receive?engine=...&code=... URI")
    hp.add_argument("--hold", action="store_true", help="wait for Enter before exiting")

    lp = sub.add_parser("launch-uri", help="open a wormcroc:// URI in a terminal window")
    lp.add_argument("uri", help="wormcroc://receive?engine=...&code=... URI")
    lp.add_argument("--no-hold", action="store_true", help="do not hold the terminal open after transfer")

    rp = sub.add_parser("register-handler", help="register the OS wormcroc:// URL handler")
    rp.add_argument(
        "--termux-consent",
        action="store_true",
        help="allow Termux external apps in ~/.termux/termux.properties",
    )

    sub.add_parser("handler-status", help="show OS wormcroc:// URL handler registration status")

    cp = sub.add_parser("config", help="view or update persistent wormcroc settings")
    csub = cp.add_subparsers(dest="config_action")
    csub.add_parser("show", help="show current configuration")
    csub.add_parser("path", help="print config file path")
    csub.add_parser("reset", help="reset configuration to defaults")
    cg = csub.add_parser("get", help="read a configuration value")
    cg.add_argument("key", help="dotted config key (e.g. preferred_engine, shortlink.provider)")
    cs = csub.add_parser("set", help="set a configuration value")
    cs.add_argument("key", help="dotted config key (e.g. preferred_engine, shortlink.provider)")
    cs.add_argument("value", help="new value")

    dp = sub.add_parser("doctor", help="check the install, segno, clipboard, config and relays")
    dp.add_argument("--no-net", action="store_true", help="skip relay and mirror reachability probes")

    up = sub.add_parser("update", help="update wormcroc in place with mirror fallback & SHA-256")
    up.add_argument("--force", action="store_true", help="reinstall even if version matches")

    sub.add_parser("menu", help="interactive menu (default when run with no arguments)")
    return p


def main(argv: list[str] | None = None) -> int:
    """Entry point for the wormcroc CLI."""
    argv = list(sys.argv[1:] if argv is None else argv)

    # `wormcroc wormcroc://...` / `wormcroc <path>` / `wormcroc <code>` shorthand
    if argv and argv[0].startswith("wormcroc://"):
        argv = ["handle-uri", argv[0]]
    elif argv and not argv[0].startswith("-") and argv[0].lower() not in COMMANDS:
        head = argv[0]
        if os.path.exists(os.path.expanduser(head)):
            argv = ["send"] + argv
        elif detect_engine(clean_code(head)):
            argv = ["get"] + argv

    parser = build_parser()
    args = parser.parse_args(argv)
    cfg = load_config()

    cmd = (args.cmd or "").lower()
    if cmd in ("send", "upload", "put"):
        if args.text is None and not args.paths:
            die("nothing to send. drag a file in, or use --text 'message'\n  see: wormcroc send --help")
        paths, bad = resolve_paths(args.paths)
        if bad:
            die(describe_missing(bad[0]))
        return do_send(
            paths,
            args.engine,
            text=args.text,
            qr=args.qr,
            qr_png=args.qr_png,
            short_link=args.short_link,
            custom_code=args.code,
            cfg=cfg,
            interactive=False,
        )
    if cmd in ("get", "recv", "receive", "download", "fetch"):
        return do_recv(
            args.code,
            engine=args.engine,
            dest=args.out,
            yes=not args.ask,
            cfg=cfg,
            interactive=False,
            overwrite_policy=args.overwrite_policy,
        )
    if cmd == "qr":
        return cmd_qr(args, cfg=cfg)
    if cmd == "handle-uri":
        try:
            return handle_receive_uri(args.uri, cfg=cfg, hold=args.hold)
        except ValueError as exc:
            die(str(exc))
    if cmd == "launch-uri":
        try:
            return launch_in_terminal(args.uri, hold=not args.no_hold)
        except (ValueError, RuntimeError) as exc:
            die(str(exc))
    if cmd == "register-handler":
        res = register_url_handler(consent_termux=args.termux_consent)
        if res.get("registered"):
            target = res.get("target") or res.get("platform", "")
            say(f"  {Style.green('OK')}  URL handler registered ({target})")
            if res.get("terminal"):
                say(f"      terminal: {res['terminal']}")
            return 0
        if res.get("needs_consent"):
            say(f"  {Style.yellow('!!')}  Termux external app consent required.")
            if res.get("message"):
                say(f"      {res['message']}")
            say("      Re-run with: wormcroc register-handler --termux-consent")
            return 1
        say(f"  {Style.yellow('!!')}  URL handler not registered: {res.get('error') or res.get('message') or res}")
        return 1
    if cmd == "handler-status":
        st = handler_status()
        reg = bool(st.get("registered"))
        say(f"  platform : {st.get('platform', os_label())}")
        say(f"  status   : {Style.green('registered') if reg else Style.yellow('not registered')}")
        if st.get("target"):
            say(f"  target   : {st['target']}")
        if st.get("terminal"):
            say(f"  terminal : {st['terminal']}")
        return 0 if reg else 1
    if cmd == "config":
        return cmd_config(args)
    if cmd == "doctor":
        return cmd_doctor(args, cfg=cfg)
    if cmd == "update":
        return cmd_update(args, cfg=cfg)

    if not sys.stdin.isatty():
        parser.print_help()
        return 0
    return interactive()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\n  interrupted", file=sys.stderr)
        sys.exit(130)
