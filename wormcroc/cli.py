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
from .adapters import FilePizzaAdapter, SyncthingAdapter, get_default_registry
from .benchmark import run_benchmark
from .chunking import verify_file
from .connectivity import check_relays, discover_devices
from .daemon import daemon_status, start_daemon, stop_daemon
from .dashboard import render_dashboard, render_devices, render_history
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
    build_custom_code,
    clean_code,
    croc_uses_env_secret,
    detect_engine,
    engine_binary,
    engine_version,
    ensure_engine,
    gen_code,
    install_hint,
    make_zip,
    require_engine,
    select_engine,
    validate_custom_code,
)
from .qr import cmd_qr, generate_qr
from .queue_mgr import TransferQueue
from .receive import do_recv
from .routing import evaluate_routes
from .security import list_trusted_devices, load_or_create_identity, revoke_device, trust_device
from .shortlink import canonical_url, create_short_link
from .store import export_history, get_store, record_history, search_history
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
    "code", "create-code",
    "qr", "config",
    "handle-uri", "launch-uri", "register-handler", "handler-status",
    "doctor", "update", "menu", "help",
    "engines", "devices", "discover", "device",
    "queue", "pause", "resume", "cancel",
    "verify", "benchmark", "sync", "gateway",
    "history", "daemon", "relay",
}

EPILOG = """examples:
  wormcroc                                  open the interactive menu
  wormcroc send report.pdf                   send a file
  wormcroc send --wormhole report.pdf        send with magic-wormhole
  wormcroc send --code my-secret report.pdf  send with a custom receiving code
  wormcroc code my-secret                    create custom croc & wormhole codes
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


def _cli_probe_http(url: str, timeout: float = 4.0) -> bool:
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

    registry = get_default_registry()
    for engine, binary in (("croc", "croc"), ("wormhole", "wormhole")):
        ver = engine_version(engine)
        if ver:
            say(f"  {Style.green('OK')}   {binary:<10} {Style.dim(ver)}")
        else:
            say(f"  {Style.yellow('MISS')} {binary:<10} not on PATH")
            say(f"         {install_hint(engine)}")
    for adapter in registry.transfer_engines():
        if adapter.name in ("croc", "wormhole"):
            continue
        if adapter.is_available():
            say(f"  {Style.green('OK')}   {adapter.name:<10} {Style.dim(adapter.version() or 'available')}")
        else:
            say(f"  {Style.dim('--')}   {adapter.name:<10} optional (not installed)")
    ok = any(a.is_available() for a in registry.transfer_engines())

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
            croc_msg = "reachable" if reachable else "unreachable (firewall? try: croc --relay '' ...)"
            say(f"  {'OK  ' if reachable else 'WARN'} relay      croc.schollz.com:9009 {croc_msg}")
        if have("wormhole"):
            reachable = _probe("relay.magic-wormhole.io", 4000)
            say(f"  {'OK  ' if reachable else 'WARN'} relay      relay.magic-wormhole.io:4000 {'reachable' if reachable else 'unreachable (proxy/firewall?)'}")
        for mirror in cfg.get("mirrors", []):
            m_url = mirror.rstrip("/") + "/wormcroc.py"
            reachable = _cli_probe_http(m_url)
            say(f"  {'OK  ' if reachable else 'WARN'} mirror     {mirror} {'reachable' if reachable else 'unreachable'}")

    if getattr(args, "engines", False):
        say("")
        say("  " + Style.bold("Adapters, Health & Security Contracts"))
        say(rule())
        registry = get_default_registry()
        for adapter in registry.all():
            avail = adapter.is_available()
            ver = adapter.version() if avail else None
            health = adapter.probe_health()
            contract = adapter.security_contract()
            badge = Style.green("OK  ") if avail else Style.dim("--  ")
            say(f"  {badge} {adapter.name:<11} [{adapter.kind:<8}] ver={ver or 'n/a'}  license={adapter.license_name}")
            say(f"       health:    ok={health.get('ok', avail)}  { {k: v for k, v in health.items() if k not in ('ok', 'engine')} }")
            say(f"       security:  enc={contract.encryption} | auth={contract.peer_auth}")
            say(f"       integrity: {contract.integrity} | relay={contract.relay_visibility}")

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


def _record_send_history(
    engine: str,
    paths: list[str],
    text: str | None,
    peer: str | None,
    size_bytes: int,
    rc: int,
    extra: dict[str, Any] | None = None,
) -> None:
    """Best-effort recording of send transfer in SQLite transfer_history."""
    try:
        filename = (
            "<text>"
            if text is not None
            else (", ".join(os.path.basename(p.rstrip(os.sep)) or p for p in paths) if paths else "")
        )
        record_history(
            direction="send",
            engine=engine,
            peer=peer or "",
            filename=filename,
            size_bytes=size_bytes,
            status="completed" if rc == 0 else "failed",
            metadata=extra or {},
        )
    except Exception:
        pass


def _prompt_optional_custom_code(engine: str, cfg: dict[str, Any]) -> str | None:
    """Optionally prompt the user to create a custom receiving code for croc or wormhole."""
    if engine not in ("croc", "wormhole"):
        return None
    if not cfg.get("custom_code_prompt", True):
        return None
    hint = (
        "6+ chars, e.g. my-secret"
        if engine == "croc"
        else "e.g. 42-my-secret or my-secret"
    )
    while True:
        raw = prompt(f"  custom receiving code ({hint}; Enter for auto) › ")
        if raw is None or not raw.strip():
            return None
        try:
            normalized = validate_custom_code(engine, raw)
        except ValueError as exc:
            say("  " + Style.yellow(str(exc)))
            continue
        if normalized != raw.strip():
            say("  " + Style.dim(f"using custom {engine} code: {normalized}"))
        return normalized


def do_send(
    paths: list[str],
    engine: str | None = None,
    text: str | None = None,
    qr: bool | None = None,
    qr_png: bool = False,
    short_link: bool = False,
    custom_code: str | None = None,
    code_prefix: str | None = None,
    cfg: dict[str, Any] | None = None,
    interactive: bool = False,
    to_target: str | None = None,
    offline: bool = False,
    priority: str = "normal",
    json_output: bool = False,
) -> int:
    """Prepare payload, optional QR & short link, and invoke the transfer engine."""
    cfg = cfg if cfg is not None else load_config()
    total_size = len(text.encode("utf-8")) if text is not None else sum(path_size(p) for p in paths)
    route_decision = None

    pref_cfg = str(cfg.get("preferred_engine", "ask")).lower()
    if engine == "auto" or (engine is None and pref_cfg in ("ask", "auto", "")):
        registry = get_default_registry()
        route_decision = evaluate_routes(
            registry=registry,
            target_host=to_target,
            file_size=total_size,
            offline_only=offline,
            mode="auto",
            cfg=cfg,
        )
        engine = route_decision.engine
        if not json_output:
            say(f"  Selected: {Style.cyan(engine)}")
            say(f"  Reason:   {Style.dim(route_decision.reason)}")
    else:
        if engine is None and pref_cfg in ("localsend", "lightning", "fsend"):
            engine = pref_cfg
        else:
            engine = select_engine(engine, cfg=cfg, interactive=interactive)
        if to_target and engine in ("croc", "wormhole", "lightning", "fsend", "localsend"):
            registry = get_default_registry()
            route_decision = evaluate_routes(
                registry=registry,
                target_host=to_target,
                file_size=total_size,
                offline_only=offline,
                mode="manual",
                preferred=engine,
                cfg=cfg,
            )

    if engine in ("croc", "wormhole"):
        ensure_engine(engine)
    else:
        registry = get_default_registry()
        adapter = registry.get(engine)
        if adapter is None or not adapter.is_available():
            die(f"engine '{engine}' is not available")

    if engine not in ("croc", "wormhole"):
        adapter = get_default_registry().get(engine)
        assert adapter is not None
        send_kwargs: dict[str, Any] = {}
        if to_target:
            if ":" in to_target and not to_target.startswith("["):
                h, _, p_str = to_target.rpartition(":")
                if h and p_str.isdigit():
                    send_kwargs["target_host"] = h
                    send_kwargs["target_port"] = int(p_str)
                else:
                    send_kwargs["target_host"] = to_target
            else:
                send_kwargs["target_host"] = to_target
        res = adapter.send(paths, code=custom_code, text=text, **send_kwargs)
        rc = 0 if res.ok else 1
        _record_send_history(
            engine,
            paths,
            text,
            to_target,
            total_size,
            rc,
            extra={"priority": priority, "offline": offline, "code": res.code},
        )
        if json_output:
            out: dict[str, Any] = {
                "ok": res.ok,
                "engine": engine,
                "code": res.code,
                "bytes_transferred": res.bytes_transferred,
                "error": res.error,
                "priority": priority,
            }
            if route_decision is not None:
                out["selected"] = route_decision.engine
                out["reason"] = route_decision.reason
            print(json.dumps(out, indent=2))
        else:
            if res.ok:
                say(f"  {Style.green('OK')}  sent via {engine}" + (f" (code: {res.code})" if res.code else ""))
            else:
                say(f"  {Style.red('ERR')} {res.error or 'transfer failed'}")
        return rc

    tmp_zip = None
    if custom_code or code_prefix:
        try:
            code = build_custom_code(engine, custom_code, prefix=code_prefix)
        except ValueError as exc:
            if json_output:
                print(json.dumps({"ok": False, "engine": engine, "error": str(exc)}, indent=2))
                return 1
            die(str(exc))
    elif interactive:
        code = _prompt_optional_custom_code(engine, cfg) or gen_code(engine)
    else:
        code = gen_code(engine)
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
    if show_qr and not json_output:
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
        except ValueError:
            if engine == "croc" and qr_mode != "raw" and qr_url is None and landing_url is None:
                try:
                    qr_res = generate_qr(
                        code,
                        engine,
                        export_dir=cfg.get("qr_export_dir") or None,
                        save_svg=save_svg,
                        save_png=save_png,
                        mode="raw",
                        transfer_type=transfer_type,
                    )
                except Exception as exc:
                    say("  " + Style.yellow(f"QR generation skipped: {exc}"))
            else:
                say("  " + Style.yellow("QR generation skipped: invalid transfer code for QR URI"))
        except Exception as exc:
            say("  " + Style.yellow(f"QR generation skipped: {exc}"))

    if not json_output:
        say("")
        say(f"  {Style.bold('wormcroc')} " + Style.dim(f"· {engine}") + "  →  " + payload)
        _announce_send(code, engine, qr_res=qr_res, sl_res=sl_res, payload=payload)

    env = dict(os.environ)
    if engine == "croc":
        cmd = ["croc", "send"]
        if offline:
            cmd.append("--local")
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

    _record_send_history(
        engine,
        paths,
        text,
        to_target,
        total_size,
        rc,
        extra={"priority": priority, "offline": offline, "code": code},
    )
    if json_output:
        out = {
            "ok": rc == 0,
            "engine": engine,
            "code": code,
            "returncode": rc,
            "priority": priority,
        }
        if route_decision is not None:
            out["selected"] = route_decision.engine
            out["reason"] = route_decision.reason
        print(json.dumps(out, indent=2))
    return rc


def cmd_code(args: argparse.Namespace, cfg: dict[str, Any] | None = None) -> int:
    """Create and validate custom receiving codes for croc and/or magic-wormhole."""
    cfg = cfg if cfg is not None else load_config()
    json_out = bool(getattr(args, "json_output", False))
    engine_opt = getattr(args, "engine", None)
    phrase = getattr(args, "phrase", None)
    prefix = getattr(args, "prefix", None)
    want_qr = bool(getattr(args, "qr", False))

    if engine_opt in ("croc", "wormhole"):
        targets = [engine_opt]
    else:
        targets = ["croc", "wormhole"]

    codes: dict[str, str] = {}
    errors: dict[str, str] = {}
    for eng in targets:
        try:
            codes[eng] = build_custom_code(eng, phrase, prefix=prefix)
        except ValueError as exc:
            errors[eng] = str(exc)

    if not codes:
        msg = "; ".join(f"{eng}: {err}" for eng, err in errors.items())
        if json_out:
            print(json.dumps({"ok": False, "error": msg, "errors": errors}, indent=2))
            return 1
        die(msg)

    if json_out:
        out: dict[str, Any] = {"ok": True, "codes": codes}
        if len(codes) == 1:
            only_eng, only_code = next(iter(codes.items()))
            out["engine"] = only_eng
            out["code"] = only_code
        if errors:
            out["errors"] = errors
        print(json.dumps(out, indent=2))
        return 0

    say("")
    for eng, code in codes.items():
        say(f"  {Style.bold(eng):<18} {Style.cyan(code)}")
        say("    " + Style.dim(f"send   : wormcroc send --{eng} --code {code} <file>"))
        say("    " + Style.dim(f"receive: wormcroc get --{eng} {code}"))
        if want_qr:
            try:
                qmode = cfg.get("qr_mode", "uri")
                try:
                    qres = generate_qr(code, eng, save_svg=False, save_png=False, mode=qmode)
                except ValueError:
                    qres = generate_qr(code, eng, save_svg=False, save_png=False, mode="raw")
                say("")
                say(qres.terminal)
            except Exception as exc:
                say("    " + Style.yellow(f"QR skipped: {exc}"))
        say("")

    for eng, err in errors.items():
        say("  " + Style.yellow(f"{eng} skipped: {err}"))

    if len(codes) == 1:
        only_code = next(iter(codes.values()))
        copied = copy_to_clipboard(only_code)
        if copied:
            say(Style.dim(f"  code copied to your clipboard ({copied})"))
    return 0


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
    """Print the interactive WORMCROC 3.0 control-center menu."""
    cfg = cfg if cfg is not None else load_config()
    pref = cfg.get("preferred_engine", "ask")
    recv_dir = cfg.get("default_receive_dir") or default_downloads_dir()
    registry = get_default_registry()

    say("")
    say("  " + Style.bold(f"wormcroc {__version__}") + "  " + Style.dim(REPO))
    say(rule())
    engines = []
    for adapter in registry.transfer_engines():
        avail = adapter.is_available()
        engines.append(
            (Style.green("● ") if avail else Style.dim("○ ")) + adapter.name
        )
    say("  " + "   ".join(engines))
    say("  " + Style.dim(f"routing: {pref}   receive dir: {recv_dir}"))
    say(rule())
    say("   " + Style.bold(" 1") + "  Send files/folders         " + Style.dim("automatic fastest-route selection"))
    say("   " + Style.bold(" 2") + "  Receive                    " + Style.dim("QR, wormcroc:// link, or code"))
    say("   " + Style.bold(" 3") + "  Select transfer engine     " + Style.dim("croc, wormhole, lightning, fsend, localsend"))
    say("   " + Style.bold(" 4") + "  Nearby devices             " + Style.dim("discovery and pairing"))
    say("   " + Style.bold(" 5") + "  Active transfers           " + Style.dim("live dashboard and controls"))
    say("   " + Style.bold(" 6") + "  Transfer queue             " + Style.dim("priority and scheduling"))
    say("   " + Style.bold(" 7") + "  Transfer history           " + Style.dim("search & inspect past transfers"))
    say("   " + Style.bold(" 8") + "  Network & engine benchmark " + Style.dim("disk, hashing & loopback speed"))
    say("   " + Style.bold(" 9") + "  Synchronization            " + Style.dim("Syncthing service"))
    say("   " + Style.bold("10") + "  Browser gateway            " + Style.dim("FilePizza WebRTC gateway"))
    say("   " + Style.bold("11") + "  Device manager             " + Style.dim("identity, trust & revoke"))
    say("   " + Style.bold("12") + "  Configuration              " + Style.dim("preferences & short links"))
    say("   " + Style.bold("13") + "  Doctor & diagnostics       " + Style.dim("engines, relays, URL handler"))
    say("   " + Style.bold(" t") + "  Send text   " + Style.bold("c") + "  Custom code   " + Style.bold("v") + "  Verify file   " + Style.bold("q") + "  Quit")
    say(rule())
    say("  " + Style.dim("Drag a file here (or type a path) for automatic fastest-route send."))
    say("  " + Style.dim("Paste a wormcroc:// link or transfer code to receive immediately."))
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


def _interactive_select_engine(cfg: dict[str, Any]) -> str | None:
    """Prompt the user to pick any available transfer engine (1-5)."""
    registry = get_default_registry()
    adapters = registry.transfer_engines()
    say("")
    say("  " + Style.bold("Select Transfer Engine"))
    for idx, ad in enumerate(adapters, 1):
        avail = ad.is_available()
        status = Style.green("ready") if avail else Style.dim("not installed")
        ver = f" ({ad.version()})" if avail and ad.version() else ""
        say(f"   {Style.bold(str(idx))}  {ad.name:<11} {status}{Style.dim(ver)}")
    choice = prompt("  choose engine [1-5] › ")
    if not choice or not choice.strip().isdigit():
        return None
    pos = int(choice.strip()) - 1
    if pos < 0 or pos >= len(adapters):
        return None
    picked = adapters[pos]
    if not picked.is_available():
        say("  " + Style.yellow(f"{picked.name} is not installed/available."))
        if picked.name in ("croc", "wormhole"):
            say("  " + install_hint(picked.name))
        return None
    return picked.name


def interactive() -> int:
    """Run the WORMCROC 3.0 interactive control-center loop."""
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

        if low == "1":
            typed = prompt("  drag files here or type a path › ")
            if typed is None or not typed.strip():
                continue
            target_peer = prompt("  target host/IP (blank for auto/relay) › ")
            try:
                paths, bad = resolve_paths(parse_file_args(typed))
                if bad:
                    die(describe_missing(bad[0]))
                do_send(
                    paths,
                    "auto",
                    cfg=cfg,
                    interactive=True,
                    to_target=(target_peer.strip() if target_peer and target_peer.strip() else None),
                )
            except SystemExit:
                pass
            say("")
            continue

        if low in ("2", "get", "recv", "receive"):
            raw_in = prompt("  paste wormcroc:// link, code, or URL › ")
            if raw_in is None or not raw_in.strip():
                continue
            cleaned = raw_in.strip()
            try:
                if cleaned.startswith("wormcroc://"):
                    handle_receive_uri(cleaned, cfg=cfg, hold=False)
                else:
                    parts = parse_file_args(cleaned)
                    recv_flow(parts[0] if parts else cleaned, cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue

        if low == "3":
            eng = _interactive_select_engine(cfg)
            if not eng:
                continue
            typed = prompt(f"  [{eng}] drag files here or type a path › ")
            if typed is None or not typed.strip():
                continue
            target_peer = None
            if eng == "localsend":
                tp = prompt("  LocalSend receiver host[:port] (default 127.0.0.1:53317) › ")
                target_peer = tp.strip() if tp and tp.strip() else "127.0.0.1:53317"
            try:
                paths, bad = resolve_paths(parse_file_args(typed))
                if bad:
                    die(describe_missing(bad[0]))
                do_send(paths, eng, cfg=cfg, interactive=True, to_target=target_peer)
            except SystemExit:
                pass
            say("")
            continue

        if low in ("4", "devices", "discover"):
            say("  " + Style.dim("Scanning LAN / mDNS for nearby devices..."))
            found = discover_devices(timeout=2.0)
            trusted = {d["device_id"] for d in list_trusted_devices()}
            for d in found:
                d["trusted"] = d.get("device_id") in trusted
            say(render_devices(found))
            pair_id = prompt("  enter device_id to trust (or Enter to skip) › ")
            if pair_id and pair_id.strip():
                trust_device(pair_id.strip(), name=pair_id.strip())
                say(Style.green(f"  trusted: {pair_id.strip()}"))
            continue

        if low == "5":
            q = TransferQueue()
            rows = q.list_queue()
            say(render_dashboard(rows))
            act = prompt("  action: [p]ause <id> / [r]esume <id> / [c]ancel <id> / [x]retry <id> / Enter › ")
            if act and act.strip():
                parts = act.strip().split(None, 1)
                if len(parts) == 2:
                    op, tid = parts[0].lower(), parts[1].strip()
                    if op in ("p", "pause"):
                        say(f"  paused={q.pause(tid)}")
                    elif op in ("r", "resume"):
                        say(f"  resumed={q.resume(tid)}")
                    elif op in ("c", "cancel"):
                        say(f"  cancelled={q.cancel(tid)}")
                    elif op in ("x", "retry"):
                        say(f"  retried={q.retry(tid)}")
            continue

        if low == "6":
            cmd_queue(argparse.Namespace(state=None, json=False))
            continue

        if low == "7":
            qstr = prompt("  search query (Enter for recent) › ")
            rows = search_history(query=(qstr.strip() if qstr and qstr.strip() else ""), limit=25)
            say(render_history(rows))
            continue

        if low == "8":
            sz = prompt("  benchmark size (e.g. 1MB, 10MB; default 10MB) › ")
            size_spec = sz.strip() if sz and sz.strip() else "10MB"
            cmd_benchmark(argparse.Namespace(size=size_spec, all=True, json=False))
            continue

        if low == "9":
            ad = SyncthingAdapter()
            say(json.dumps(ad.status(), indent=2, default=str))
            continue

        if low == "10":
            ad = FilePizzaAdapter()
            say(json.dumps(ad.probe_health(), indent=2, default=str))
            continue

        if low == "11":
            ident = load_or_create_identity()
            say(f"  Local device : {ident.device_name} ({ident.device_id})")
            say(f"  Fingerprint  : {ident.public_fingerprint}")
            say(render_devices(list_trusted_devices()))
            act = prompt("  [t]rust <id> / [r]evoke <id> / Enter › ")
            if act and act.strip():
                parts = act.strip().split(None, 1)
                if len(parts) == 2:
                    if parts[0].lower() in ("t", "trust"):
                        trust_device(parts[1].strip(), name=parts[1].strip())
                        say(Style.green(f"  trusted: {parts[1].strip()}"))
                    elif parts[0].lower() in ("r", "revoke"):
                        say(f"  revoked={revoke_device(parts[1].strip())}")
            continue

        if low == "12":
            cmd_config(argparse.Namespace(config_action="show"))
            kv = prompt("  set <key> <value> (or Enter to skip) › ")
            if kv and kv.strip():
                parts = kv.strip().split(None, 1)
                if len(parts) == 2:
                    try:
                        set_config_value(parts[0], parts[1])
                        cfg = load_config()
                        say(Style.green(f"  updated {parts[0]}"))
                    except ValueError as exc:
                        say(Style.red(f"  {exc}"))
            continue

        if low == "13":
            cmd_doctor(argparse.Namespace(no_net=False, engines=True), cfg=cfg)
            continue

        if low == "t":
            msg = prompt("  text to send › ")
            if msg is None or not msg.strip():
                continue
            try:
                do_send([], None, text=msg, cfg=cfg, interactive=True)
            except SystemExit:
                pass
            say("")
            continue

        if low in ("c", "code", "custom-code"):
            eng_choice = prompt("  engine: [1] croc  [2] wormhole  [3] both [3] › ")
            ec = (eng_choice or "3").strip().lower()
            if ec in ("1", "croc"):
                selected_eng: str | None = "croc"
            elif ec in ("2", "wormhole", "magic-wormhole"):
                selected_eng = "wormhole"
            else:
                selected_eng = None
            phrase_in = prompt("  custom phrase (Enter for random) › ")
            prefix_in = prompt("  optional prefix (Enter to skip) › ")
            phrase_val = phrase_in.strip() if phrase_in and phrase_in.strip() else None
            prefix_val = prefix_in.strip() if prefix_in and prefix_in.strip() else None
            target_engines = [selected_eng] if selected_eng else ["croc", "wormhole"]
            created: dict[str, str] = {}
            for eng_name in target_engines:
                try:
                    created[eng_name] = build_custom_code(eng_name, phrase_val, prefix=prefix_val)
                except ValueError as exc:
                    say("  " + Style.yellow(f"{eng_name}: {exc}"))
            if created:
                say("")
                for eng_name, c_val in created.items():
                    say(f"  {Style.bold(eng_name):<18} {Style.cyan(c_val)}")
                    say("    " + Style.dim(f"send   : wormcroc send --{eng_name} --code {c_val} <file>"))
                    say("    " + Style.dim(f"receive: wormcroc get --{eng_name} {c_val}"))
                if len(created) == 1:
                    only_c = next(iter(created.values()))
                    copied = copy_to_clipboard(only_c)
                    if copied:
                        say(Style.dim(f"  code copied to your clipboard ({copied})"))
                say("")
                act = prompt("  use now? [s]end file / [r]eceive / Enter to finish › ")
                if act and act.strip().lower().startswith(("s", "r")):
                    use_eng = selected_eng
                    if use_eng is None:
                        if len(created) == 1:
                            use_eng = next(iter(created))
                        else:
                            pick = prompt("  which engine? [1] croc  [2] wormhole [1] › ")
                            use_eng = "wormhole" if (pick or "").strip().startswith(("2", "w")) else "croc"
                    use_code = created.get(use_eng)
                    if use_code:
                        if act.strip().lower().startswith("s"):
                            typed = prompt(f"  [{use_eng}] drag files here or type a path › ")
                            if typed and typed.strip():
                                try:
                                    paths, bad = resolve_paths(parse_file_args(typed))
                                    if bad:
                                        die(describe_missing(bad[0]))
                                    do_send(paths, use_eng, custom_code=use_code, cfg=cfg, interactive=False)
                                except SystemExit:
                                    pass
                        else:
                            try:
                                recv_flow(use_code, engine=use_eng, cfg=cfg, interactive=True)
                            except SystemExit:
                                pass
            say("")
            continue

        if low == "v":
            fpath = prompt("  file path to verify (BLAKE3/SHA-256) › ")
            if fpath and fpath.strip():
                paths, bad = resolve_paths(parse_file_args(fpath))
                if bad or not paths:
                    say(Style.red(f"  file not found: {fpath}"))
                else:
                    say(json.dumps(verify_file(paths[0]), indent=2))
            continue

        if line.startswith("wormcroc://"):
            try:
                handle_receive_uri(line, cfg=cfg, hold=False)
            except SystemExit:
                pass
            say("")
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

        # Drag & drop or bare path initiates automatic fastest-route selection.
        try:
            send_flow(parse_file_args(line), "auto", cfg=cfg, interactive=True)
        except SystemExit:
            pass
        say("")

def _parse_size_spec(spec: str) -> int:
    """Parse a size string like '10MB', '1GB', '1MB', or '1048576' into bytes."""
    s = spec.strip().upper()
    units = (("GB", 1024**3), ("MB", 1024**2), ("KB", 1024), ("B", 1))
    for suffix, mult in units:
        if s.endswith(suffix):
            num = s[: -len(suffix)].strip()
            return int(float(num) * mult)
    return int(s)


def cmd_engines(args: argparse.Namespace) -> int:
    """List available engines and capability matrix."""
    reg = get_default_registry()
    if getattr(args, "json_output", False):
        print(json.dumps(reg.capability_matrix(), indent=2))
    else:
        say("")
        say(reg.format_capability_matrix())
        say("")
    return 0


def cmd_devices(args: argparse.Namespace) -> int:
    """List trusted devices."""
    devices = list_trusted_devices()
    if getattr(args, "json_output", False):
        print(json.dumps(devices, indent=2))
    else:
        say("")
        say(render_devices(devices))
        say("")
    return 0


def cmd_discover(args: argparse.Namespace) -> int:
    """Discover peers on the local network."""
    timeout = float(getattr(args, "timeout", 2.0))
    peers = discover_devices(timeout=timeout)
    if getattr(args, "json_output", False):
        print(json.dumps(peers, indent=2))
    else:
        if not peers:
            say("  (no peers discovered)")
        else:
            for p in peers:
                say(f"  {p.get('alias') or p.get('name') or p.get('id') or 'peer'}  {p.get('host', '')}:{p.get('port', '')}  [{p.get('protocol', p.get('source', 'lan'))}]")
    return 0


def cmd_device(args: argparse.Namespace) -> int:
    """Trust or revoke a device."""
    action = getattr(args, "device_action", None)
    dev_id = args.device_id
    if action == "trust":
        fp = getattr(args, "fingerprint", None) or f"manual-{dev_id}"
        name = getattr(args, "name", "") or ""
        res = trust_device(dev_id, fp, device_name=name)
        say(f"  {Style.green('OK')}  trusted device {res.get('device_id', dev_id)}")
        return 0
    if action == "revoke":
        revoked = revoke_device(dev_id)
        if revoked:
            say(f"  {Style.green('OK')}  revoked device {dev_id}")
            return 0
        say(f"  {Style.yellow('--')}  device {dev_id} was not actively trusted")
        return 1
    die("specify 'trust' or 'revoke'")


def cmd_queue(args: argparse.Namespace) -> int:
    """List queued transfers."""
    tq = TransferQueue()
    rows = tq.list_queue()
    if getattr(args, "json_output", False):
        print(json.dumps(rows, indent=2))
    else:
        if not rows:
            say("  (transfer queue is empty)")
        else:
            say(f"  {'ID':<16} {'STATE':<10} {'PRIO':<6} {'ENGINE':<10} {'SOURCE'}")
            say("  " + "-" * 72)
            for r in rows:
                say(f"  {str(r.get('id', ''))[:15]:<16} {str(r.get('state', '')):<10} {str(r.get('priority', '')):<6} {str(r.get('engine', '')):<10} {r.get('source_path', '')}")
    return 0


def cmd_queue_action(action: str, transfer_id: str) -> int:
    """Pause, resume, or cancel a queued transfer."""
    tq = TransferQueue()
    fn = {"pause": tq.pause, "resume": tq.resume, "cancel": tq.cancel}[action]
    res = fn(transfer_id)
    if res is None:
        say(f"  {Style.yellow('MISS')} transfer {transfer_id} not found")
        return 1
    say(f"  {Style.green('OK')}   {transfer_id} -> {res.get('state', action)}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    """Verify file integrity with BLAKE3/BLAKE2b and SHA-256."""
    try:
        res = verify_file(args.file)
    except FileNotFoundError as exc:
        die(str(exc))
    if getattr(args, "json_output", False):
        print(json.dumps(res, indent=2))
    else:
        say("")
        say(f"  file      : {res['path']}")
        say(f"  size      : {human_bytes(res['size_bytes'])} ({res['size_bytes']} bytes)")
        say(f"  {res['algorithm']:<9} : {res['digest']}")
        say(f"  sha256    : {res['sha256']}")
        say("")
    return 0


def cmd_benchmark(args: argparse.Namespace) -> int:
    """Run local disk, hashing, and loopback benchmarks."""
    size_bytes = _parse_size_spec(getattr(args, "size", "10MB"))
    engines = None if getattr(args, "all", False) else ["localsend", "croc", "wormhole", "fsend", "lightning"]
    res = run_benchmark(engines=engines, size_bytes=size_bytes)
    if getattr(args, "json_output", False):
        print(json.dumps(res, indent=2))
    else:
        say("")
        say(res.get("summary", ""))
        say("")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    """Manage Syncthing persistent sync service."""
    adapter = SyncthingAdapter()
    action = getattr(args, "sync_action", "status") or "status"
    json_out = getattr(args, "json_output", False)
    try:
        if action == "status":
            health = adapter.probe_health()
            data = adapter.status() if health.get("daemon_running") else health
        elif action == "folders":
            data = adapter.folders()
        elif action == "pause":
            if not getattr(args, "folder_id", None):
                die("folder_id is required for 'sync pause'")
            data = adapter.pause_folder(args.folder_id)
        elif action == "resume":
            if not getattr(args, "folder_id", None):
                die("folder_id is required for 'sync resume'")
            data = adapter.resume_folder(args.folder_id)
        else:
            die(f"unknown sync action: {action}")
    except Exception as exc:
        if json_out:
            print(json.dumps({"ok": False, "error": str(exc)}, indent=2))
            return 1
        die(str(exc))

    if json_out:
        print(json.dumps(data, indent=2))
    else:
        say(json.dumps(data, indent=2))
    return 0


def cmd_gateway(args: argparse.Namespace) -> int:
    """Manage FilePizza WebRTC gateway."""
    adapter = FilePizzaAdapter()
    action = getattr(args, "gateway_action", "status") or "status"
    json_out = getattr(args, "json_output", False)
    if action == "status":
        data = {
            "health": adapter.probe_health(),
            "compose": adapter.compose_status(),
        }
    elif action == "up":
        data = adapter.compose_up()
    elif action == "down":
        data = adapter.compose_down()
    else:
        die(f"unknown gateway action: {action}")

    if json_out:
        print(json.dumps(data, indent=2))
    else:
        say(json.dumps(data, indent=2))
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    """Search or export transfer history."""
    action = getattr(args, "history_action", None)
    json_out = getattr(args, "json_output", False)
    if action == "export":
        fmt = getattr(args, "format", "json") or "json"
        payload = export_history(fmt=fmt)
        out_path = getattr(args, "out", None)
        if out_path:
            with open(out_path, "w", encoding="utf-8") as fh:
                fh.write(payload)
            say(f"  {Style.green('OK')}  exported history ({fmt}) to {out_path}")
        else:
            print(payload)
        return 0

    query = getattr(args, "query", "") or ""
    rows = search_history(query=query)
    if json_out:
        print(json.dumps(rows, indent=2))
    else:
        say("")
        say(render_history(rows))
        say("")
    return 0


def cmd_daemon(args: argparse.Namespace) -> int:
    """Start, stop, or inspect the background transfer daemon."""
    action = getattr(args, "daemon_action", "status") or "status"
    json_out = getattr(args, "json_output", False)
    if action == "start":
        data = start_daemon()
    elif action == "stop":
        data = stop_daemon()
    elif action == "status":
        data = daemon_status()
    else:
        die(f"unknown daemon action: {action}")

    if json_out:
        print(json.dumps(data, indent=2))
    else:
        say(json.dumps(data, indent=2))
    return 0


def cmd_relay(args: argparse.Namespace, cfg: dict[str, Any] | None = None) -> int:
    """Check relay server reachability and latency."""
    results = check_relays(cfg=cfg)
    if getattr(args, "json_output", False):
        print(json.dumps(results, indent=2))
    else:
        say("")
        for r in results:
            ok = bool(r.get("reachable"))
            badge = Style.green("OK  ") if ok else Style.yellow("WARN")
            lat = f"{r['latency_ms']:.1f}ms" if r.get("latency_ms") is not None else "n/a"
            say(f"  {badge} {r.get('kind', ''):<17} {r.get('target', ''):<34} latency={lat}")
        say("")
    return 0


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
    sp.add_argument(
        "--engine",
        dest="engine",
        choices=("auto", "croc", "wormhole", "lightning", "fsend", "localsend"),
        help="select transfer engine or 'auto' for intelligent routing",
    )
    sp.add_argument("--to", dest="to_target", metavar="DEVICE_OR_HOST", help="target device or host")
    sp.add_argument("--offline", action="store_true", help="prefer offline/LAN-only transfer routes")
    sp.add_argument(
        "--priority",
        choices=("critical", "high", "normal", "low"),
        default="normal",
        help="transfer queue priority",
    )
    sp.add_argument("--json", dest="json_output", action="store_true", help="output JSON result")
    sp.add_argument("--text", metavar="MESSAGE", help="send a short text message instead of files")
    sp.add_argument("--code", "--custom-code", dest="code", metavar="CODE", help="optional custom receiving code phrase")
    sp.add_argument("--code-prefix", metavar="PREFIX", help="optional prefix when generating a custom receiving code")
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

    cdp = sub.add_parser("code", aliases=["create-code"], help="create an optional custom receiving code for croc and/or wormhole")
    cdp.add_argument("phrase", nargs="?", default=None, help="optional custom phrase (omit for generated code)")
    cdp.add_argument("--croc", dest="engine", action="store_const", const="croc", help="create a custom croc code")
    cdp.add_argument("--wormhole", dest="engine", action="store_const", const="wormhole", help="create a custom magic-wormhole code")
    cdp.add_argument("--both", dest="engine", action="store_const", const="both", help="create custom codes for both croc and wormhole (default)")
    cdp.add_argument("--prefix", metavar="PREFIX", help="optional prefix for generated codes")
    cdp.add_argument("--qr", action="store_true", help="render terminal QR code")
    cdp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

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
    dp.add_argument("--engines", action="store_true", help="show adapter health, versions, and security contracts")

    ep = sub.add_parser("engines", help="show engine capability matrix")
    ep.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    dvp = sub.add_parser("devices", help="list trusted devices")
    dvp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    dsp = sub.add_parser("discover", help="discover peers on the local network")
    dsp.add_argument("--timeout", type=float, default=2.0, help="discovery timeout in seconds")
    dsp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    devp = sub.add_parser("device", help="trust or revoke a device")
    devsub = devp.add_subparsers(dest="device_action")
    dtr = devsub.add_parser("trust", help="trust a device")
    dtr.add_argument("device_id", help="device identifier")
    dtr.add_argument("--fingerprint", help="device public key fingerprint")
    dtr.add_argument("--name", default="", help="friendly device name")
    drv = devsub.add_parser("revoke", help="revoke a trusted device")
    drv.add_argument("device_id", help="device identifier")

    qup = sub.add_parser("queue", help="list queued transfers")
    qup.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    pp = sub.add_parser("pause", help="pause a queued transfer")
    pp.add_argument("transfer_id", help="transfer ID")
    rsm = sub.add_parser("resume", help="resume a paused transfer")
    rsm.add_argument("transfer_id", help="transfer ID")
    cnp = sub.add_parser("cancel", help="cancel a queued transfer")
    cnp.add_argument("transfer_id", help="transfer ID")

    vfp = sub.add_parser("verify", help="verify file integrity (BLAKE3/BLAKE2b + SHA-256)")
    vfp.add_argument("file", help="path to file")
    vfp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    bmp = sub.add_parser("benchmark", help="run local disk, hashing, and loopback benchmarks")
    bmp.add_argument("--all", action="store_true", help="benchmark all engines")
    bmp.add_argument("--size", default="10MB", help="payload size (e.g. 1MB, 10MB, 100MB, 1GB)")
    bmp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    syp = sub.add_parser("sync", help="manage Syncthing persistent sync service")
    syp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    sysub = syp.add_subparsers(dest="sync_action")
    syst = sysub.add_parser("status", help="show Syncthing status")
    syst.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    syfl = sysub.add_parser("folders", help="list Syncthing folders")
    syfl.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    sypause = sysub.add_parser("pause", help="pause a Syncthing folder")
    sypause.add_argument("folder_id", help="Syncthing folder ID")
    sypause.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    syres = sysub.add_parser("resume", help="resume a Syncthing folder")
    syres.add_argument("folder_id", help="Syncthing folder ID")
    syres.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    gwp = sub.add_parser("gateway", help="manage FilePizza WebRTC gateway")
    gwp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    gwsub = gwp.add_subparsers(dest="gateway_action")
    gwst = gwsub.add_parser("status", help="show gateway status")
    gwst.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    gwup = gwsub.add_parser("up", help="start FilePizza gateway")
    gwup.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    gwdn = gwsub.add_parser("down", help="stop FilePizza gateway")
    gwdn.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    hip = sub.add_parser("history", help="search or export transfer history")
    hip.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    hisub = hip.add_subparsers(dest="history_action")
    hisearch = hisub.add_parser("search", help="search transfer history")
    hisearch.add_argument("query", nargs="?", default="", help="search query")
    hisearch.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    hiexp = hisub.add_parser("export", help="export transfer history")
    hiexp.add_argument("--out", metavar="PATH", help="write export to file")
    hiexp.add_argument("--format", choices=("json", "csv"), default="json", help="export format")

    dmp = sub.add_parser("daemon", help="manage background transfer daemon")
    dmp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    dmsub = dmp.add_subparsers(dest="daemon_action")
    dmstart = dmsub.add_parser("start", help="start daemon")
    dmstart.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    dmstop = dmsub.add_parser("stop", help="stop daemon")
    dmstop.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    dmstat = dmsub.add_parser("status", help="show daemon status")
    dmstat.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

    rlp = sub.add_parser("relay", help="check relay reachability")
    rlp.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    rlsub = rlp.add_subparsers(dest="relay_action")
    rlst = rlsub.add_parser("status", help="show relay status")
    rlst.add_argument("--json", dest="json_output", action="store_true", help="output JSON")
    rlchk = rlsub.add_parser("check", help="probe relay servers")
    rlchk.add_argument("--json", dest="json_output", action="store_true", help="output JSON")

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
            code_prefix=getattr(args, "code_prefix", None),
            cfg=cfg,
            interactive=False,
            to_target=getattr(args, "to_target", None),
            offline=getattr(args, "offline", False),
            priority=getattr(args, "priority", "normal"),
            json_output=getattr(args, "json_output", False),
        )
    if cmd in ("code", "create-code"):
        return cmd_code(args, cfg=cfg)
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
    if cmd == "engines":
        return cmd_engines(args)
    if cmd == "devices":
        return cmd_devices(args)
    if cmd == "discover":
        return cmd_discover(args)
    if cmd == "device":
        return cmd_device(args)
    if cmd == "queue":
        return cmd_queue(args)
    if cmd in ("pause", "resume", "cancel"):
        return cmd_queue_action(cmd, args.transfer_id)
    if cmd == "verify":
        return cmd_verify(args)
    if cmd == "benchmark":
        return cmd_benchmark(args)
    if cmd == "sync":
        return cmd_sync(args)
    if cmd == "gateway":
        return cmd_gateway(args)
    if cmd == "history":
        return cmd_history(args)
    if cmd == "daemon":
        return cmd_daemon(args)
    if cmd == "relay":
        return cmd_relay(args, cfg=cfg)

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
