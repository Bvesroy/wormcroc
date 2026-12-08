"""One-scan QR-to-terminal deep-link URI validation, launch, and OS URL handler registration."""

from __future__ import annotations

import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
from dataclasses import dataclass

from .utils import Style, say

ALLOWED_ENGINES = {"croc", "wormhole"}
ALLOWED_TYPES = {"file", "text", "folder"}
CODE_RE = re.compile(r"^[A-Za-z0-9]+(?:-[A-Za-z0-9]+){1,12}$")
_ALLOWED_QUERY_KEYS = {"engine", "code", "type", "v"}

_MACOS_TERMINAL_PATHS = (
    "/System/Applications/Utilities/Terminal.app",
    "/Applications/Utilities/Terminal.app",
    "/Applications/iTerm.app",
)

_LINUX_TERMINALS = (
    ("x-terminal-emulator", "-e"),
    ("gnome-terminal", "--"),
    ("konsole", "-e"),
    ("xfce4-terminal", "-e"),
    ("alacritty", "-e"),
    ("kitty", "--"),
    ("mate-terminal", "-e"),
    ("xterm", "-e"),
)

_LSREGISTER_PATH = (
    "/System/Library/Frameworks/CoreServices.framework/"
    "Frameworks/LaunchServices.framework/Support/lsregister"
)


@dataclass
class ReceiveIntent:
    """Validated receive intent parsed from a ``wormcroc://receive`` URI."""

    engine: str
    code: str
    transfer_type: str | None = None
    version: str = "1"


def _platform_name() -> str:
    """Return the normalized platform name dynamically (test-friendly)."""
    if os.environ.get("PREFIX", "").startswith("/data/data/com.termux"):
        return "termux"
    if os.name == "nt" or sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def _validate_code(code: object) -> str:
    if not isinstance(code, str) or "\n" in code or "\r" in code or not CODE_RE.fullmatch(code):
        raise ValueError(f"invalid transfer code: {code!r}")
    return code


def _validate_engine(engine: object) -> str:
    if not isinstance(engine, str) or engine not in ALLOWED_ENGINES:
        raise ValueError(f"invalid engine: {engine!r}")
    return engine


def _validate_transfer_type(transfer_type: object) -> str | None:
    if transfer_type is None:
        return None
    if not isinstance(transfer_type, str) or transfer_type not in ALLOWED_TYPES:
        raise ValueError(f"invalid transfer type: {transfer_type!r}")
    return transfer_type


def build_receive_uri(
    code: str,
    engine: str,
    transfer_type: str | None = None,
    landing_base: str | None = None,
) -> str:
    """Build a canonical ``wormcroc://receive`` URI or HTTPS fragment landing URL."""
    engine = _validate_engine(engine)
    code = _validate_code(code)
    transfer_type = _validate_transfer_type(transfer_type)

    params = f"engine={engine}&code={code}&v=1"
    if transfer_type is not None:
        params += f"&type={transfer_type}"

    if landing_base:
        base = landing_base.rstrip("/")
        return f"{base}/#{params}"
    return f"wormcroc://receive?{params}"


def parse_receive_uri(uri: str) -> ReceiveIntent:
    """Strictly parse and validate a ``wormcroc://receive`` URI into a ReceiveIntent."""
    if not isinstance(uri, str) or not uri or any(ch.isspace() for ch in uri):
        raise ValueError("URI must be a non-empty string without whitespace")

    parsed = urllib.parse.urlsplit(uri)
    if parsed.scheme != "wormcroc":
        raise ValueError(f"unsupported URI scheme: {parsed.scheme!r}")

    if parsed.username or parsed.password or "@" in parsed.netloc or parsed.fragment:
        raise ValueError("unexpected authority or fragment in wormcroc URI")

    if parsed.netloc == "receive":
        if parsed.path not in ("", "/"):
            raise ValueError(f"unexpected path in wormcroc URI: {parsed.path!r}")
    elif parsed.netloc == "":
        if parsed.path.strip("/") != "receive":
            raise ValueError(f"unsupported wormcroc action: {parsed.path!r}")
    else:
        raise ValueError(f"unsupported wormcroc action: {parsed.netloc!r}")

    if not parsed.query:
        raise ValueError("missing query parameters in wormcroc URI")

    pairs = urllib.parse.parse_qsl(parsed.query, keep_blank_values=True, strict_parsing=True)
    params: dict[str, str] = {}
    for key, value in pairs:
        if key not in _ALLOWED_QUERY_KEYS:
            raise ValueError(f"unknown query parameter: {key!r}")
        if key in params:
            raise ValueError(f"duplicate query parameter: {key!r}")
        params[key] = value

    engine = _validate_engine(params.get("engine"))
    code = _validate_code(params.get("code"))
    transfer_type = _validate_transfer_type(params.get("type")) if "type" in params else None

    version = params.get("v", "1")
    if version != "1":
        raise ValueError(f"unsupported URI version: {version!r}")

    return ReceiveIntent(
        engine=engine,
        code=code,
        transfer_type=transfer_type,
        version=version,
    )


def detect_terminal() -> list[str] | None:
    """Detect an available terminal launcher command prefix for the current OS."""
    plat = _platform_name()
    if plat == "termux":
        return ["am"] if shutil.which("am") else None

    if plat == "windows":
        if shutil.which("wt.exe"):
            return ["wt.exe"]
        if shutil.which("powershell.exe"):
            return ["powershell.exe"]
        return None

    if plat == "macos":
        candidates = [
            *_MACOS_TERMINAL_PATHS,
            os.path.expanduser("~/Applications/iTerm.app"),
        ]
        for app_path in candidates:
            if os.path.isdir(app_path):
                return ["open", "-a", app_path]
        return None

    for binary, flag in _LINUX_TERMINALS:
        if shutil.which(binary):
            return [binary, flag]
    return None


def _resolve_wormcroc_cmd(wormcroc_bin: str | None = None) -> list[str]:
    """Resolve the argv prefix used to invoke wormcroc."""
    if wormcroc_bin:
        return [wormcroc_bin]
    which_bin = shutil.which("wormcroc")
    if which_bin:
        return [which_bin]
    return [sys.executable, "-m", "wormcroc"]


def launch_in_terminal(
    uri: str,
    wormcroc_bin: str | None = None,
    hold: bool = True,
) -> int:
    """Validate *uri* and launch ``wormcroc handle-uri`` in a new terminal window."""
    parse_receive_uri(uri)
    bin_cmd = _resolve_wormcroc_cmd(wormcroc_bin)
    target_cmd = [*bin_cmd, "handle-uri", uri]
    if hold:
        target_cmd.append("--hold")

    plat = _platform_name()
    term = detect_terminal()

    if plat == "macos":
        cmd_str = shlex.join(target_cmd)
        app_name = "iTerm" if term and "iTerm.app" in term[-1] else "Terminal"
        if app_name == "iTerm":
            script_lines = [
                "on run argv",
                'tell application "iTerm"',
                "activate",
                "create window with default profile command (item 1 of argv)",
                "end tell",
                "end run",
            ]
        else:
            script_lines = [
                "on run argv",
                'tell application "Terminal"',
                "activate",
                "do script (item 1 of argv)",
                "end tell",
                "end run",
            ]
        osa_cmd = ["osascript"]
        for line in script_lines:
            osa_cmd.extend(["-e", line])
        osa_cmd.append(cmd_str)
        try:
            res = subprocess.run(osa_cmd, check=False)
            return res.returncode
        except OSError as exc:
            print(Style.red("error: ") + f"failed to launch terminal: {exc}", file=sys.stderr)
            return 1

    if not term:
        print(Style.red("error: ") + "no supported terminal emulator found", file=sys.stderr)
        return 1

    if plat == "termux":
        bin_path = target_cmd[0]
        args_str = ",".join(target_cmd[1:])
        try:
            res = subprocess.run(
                [
                    term[0],
                    "startservice",
                    "--user",
                    "0",
                    "-n",
                    "com.termux/com.termux.app.RunCommandService",
                    "-a",
                    "com.termux.RUN_COMMAND",
                    "--es",
                    "com.termux.RUN_COMMAND_PATH",
                    bin_path,
                    "--esa",
                    "com.termux.RUN_COMMAND_ARGUMENTS",
                    args_str,
                    "--ez",
                    "com.termux.RUN_COMMAND_BACKGROUND",
                    "false",
                ],
                check=False,
            )
            return res.returncode
        except OSError as exc:
            print(Style.red("error: ") + f"failed to launch Termux command: {exc}", file=sys.stderr)
            return 1

    if plat == "windows":
        try:
            if term[0].lower().endswith("wt.exe"):
                subprocess.Popen([term[0], *target_cmd])
            else:
                ps_cmd = "& " + " ".join(f"'{arg}'" for arg in target_cmd)
                subprocess.Popen([term[0], "-NoExit", "-Command", ps_cmd])
            return 0
        except OSError as exc:
            print(Style.red("error: ") + f"failed to launch terminal: {exc}", file=sys.stderr)
            return 1

    # Linux
    try:
        subprocess.Popen([*term, *target_cmd], start_new_session=True)
        return 0
    except OSError as exc:
        print(Style.red("error: ") + f"failed to launch terminal: {exc}", file=sys.stderr)
        return 1


def _escape_applescript_str(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _register_macos(wormcroc_bin: str | None = None) -> dict:
    apps_dir = os.path.expanduser("~/Applications")
    os.makedirs(apps_dir, exist_ok=True)
    app_path = os.path.join(apps_dir, "Wormcroc Handler.app")

    bin_cmd = _resolve_wormcroc_cmd(wormcroc_bin)
    cmd_prefix = _escape_applescript_str(shlex.join(bin_cmd))

    applescript = (
        "on open location this_URL\n"
        '    if this_URL starts with "wormcroc://receive?" then\n'
        '        tell application "Terminal"\n'
        "            activate\n"
        f'            do script "{cmd_prefix} handle-uri " & quoted form of this_URL & " --hold"\n'
        "        end tell\n"
        "    end if\n"
        "end open location\n"
    )

    if os.path.exists(app_path):
        shutil.rmtree(app_path, ignore_errors=True)

    with tempfile.NamedTemporaryFile("w", suffix=".applescript", delete=False, encoding="utf-8") as tmp:
        tmp.write(applescript)
        scpt_path = tmp.name

    try:
        subprocess.run(
            ["osacompile", "-o", app_path, scpt_path],
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        try:
            os.unlink(scpt_path)
        except OSError:
            pass

    plist_path = os.path.join(app_path, "Contents", "Info.plist")
    with open(plist_path, "rb") as f:
        plist = plistlib.load(f)

    plist["CFBundleIdentifier"] = "com.wormcroc.handler"
    plist["CFBundleName"] = "Wormcroc Handler"
    plist["CFBundleURLTypes"] = [
        {
            "CFBundleURLName": "Wormcroc Receive URI",
            "CFBundleURLSchemes": ["wormcroc"],
        }
    ]
    with open(plist_path, "wb") as f:
        plistlib.dump(plist, f)

    lsregister = _LSREGISTER_PATH if os.path.exists(_LSREGISTER_PATH) else shutil.which("lsregister")
    if lsregister:
        subprocess.run([lsregister, "-f", app_path], check=False, capture_output=True, text=True)

    return {
        "platform": "macos",
        "registered": True,
        "target": app_path,
        "scheme": "wormcroc",
        "terminal": detect_terminal(),
    }


def _register_linux(wormcroc_bin: str | None = None) -> dict:
    apps_dir = os.path.expanduser("~/.local/share/applications")
    os.makedirs(apps_dir, exist_ok=True)
    desktop_path = os.path.join(apps_dir, "wormcroc-handler.desktop")

    bin_cmd = _resolve_wormcroc_cmd(wormcroc_bin)
    exec_line = f"{shlex.join(bin_cmd)} launch-uri %u"

    desktop_content = (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Wormcroc Handler\n"
        "Comment=Receive files via wormcroc:// deep link\n"
        f"Exec={exec_line}\n"
        "Terminal=false\n"
        "NoDisplay=true\n"
        "MimeType=x-scheme-handler/wormcroc;\n"
        "Categories=Network;FileTransfer;\n"
    )
    with open(desktop_path, "w", encoding="utf-8") as f:
        f.write(desktop_content)

    if shutil.which("xdg-mime"):
        subprocess.run(
            ["xdg-mime", "default", "wormcroc-handler.desktop", "x-scheme-handler/wormcroc"],
            check=False,
            capture_output=True,
            text=True,
        )
    if shutil.which("update-desktop-database"):
        subprocess.run(
            ["update-desktop-database", apps_dir],
            check=False,
            capture_output=True,
            text=True,
        )

    return {
        "platform": "linux",
        "registered": True,
        "target": desktop_path,
        "scheme": "wormcroc",
        "terminal": detect_terminal(),
    }


def _register_windows(wormcroc_bin: str | None = None) -> dict:
    import winreg

    bin_cmd = _resolve_wormcroc_cmd(wormcroc_bin)
    quoted_bin = " ".join(f'"{part}"' for part in bin_cmd)
    term = detect_terminal()
    if term and term[0].lower().endswith("wt.exe"):
        cmd_value = f'"{term[0]}" {quoted_bin} handle-uri "%1" --hold'
    elif term and term[0].lower().endswith("powershell.exe"):
        cmd_value = f'"{term[0]}" -NoExit -Command "& {quoted_bin} handle-uri \'%1\' --hold"'
    else:
        cmd_value = f'{quoted_bin} handle-uri "%1" --hold'

    base_key = r"Software\Classes\wormcroc"
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key) as key:
        winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "URL:Wormcroc Protocol")
        winreg.SetValueEx(key, "URL Protocol", 0, winreg.REG_SZ, "")

    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base_key + r"\shell\open\command") as cmd_key:
        winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, cmd_value)

    return {
        "platform": "windows",
        "registered": True,
        "target": r"HKCU\Software\Classes\wormcroc",
        "scheme": "wormcroc",
        "terminal": term,
    }


def _termux_has_external_apps(props_path: str) -> bool:
    if not os.path.isfile(props_path):
        return False
    try:
        with open(props_path, "r", encoding="utf-8") as f:
            for line in f:
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if re.match(r"^allow-external-apps\s*=\s*true$", stripped, re.IGNORECASE):
                    return True
    except OSError:
        return False
    return False


def _register_termux(consent_termux: bool = False) -> dict:
    termux_dir = os.path.expanduser("~/.termux")
    props_path = os.path.join(termux_dir, "termux.properties")
    term = detect_terminal()

    if not consent_termux:
        return {
            "platform": "termux",
            "registered": False,
            "needs_consent": True,
            "target": props_path,
            "scheme": "wormcroc",
            "terminal": term,
            "intent_action": "com.termux.RUN_COMMAND",
            "instructions": (
                "Pass --termux-consent (or set allow-external-apps = true in "
                "~/.termux/termux.properties) to enable Termux RUN_COMMAND intents."
            ),
        }

    os.makedirs(termux_dir, exist_ok=True)
    lines: list[str] = []
    if os.path.isfile(props_path):
        with open(props_path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()

    updated = False
    new_lines: list[str] = []
    for line in lines:
        if re.match(r"^\s*allow-external-apps\s*=", line):
            if not updated:
                new_lines.append("allow-external-apps = true")
                updated = True
        else:
            new_lines.append(line)

    if not updated:
        new_lines.append("allow-external-apps = true")

    with open(props_path, "w", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + "\n")

    if shutil.which("termux-reload-settings"):
        subprocess.run(["termux-reload-settings"], check=False, capture_output=True, text=True)

    return {
        "platform": "termux",
        "registered": True,
        "needs_consent": False,
        "target": props_path,
        "scheme": "wormcroc",
        "terminal": term,
        "intent_action": "com.termux.RUN_COMMAND",
        "instructions": (
            "Termux RUN_COMMAND enabled (com.termux.RUN_COMMAND). "
            "External intents can now invoke `wormcroc handle-uri <uri>`."
        ),
    }


def register_url_handler(
    wormcroc_bin: str | None = None,
    consent_termux: bool = False,
) -> dict:
    """Register the ``wormcroc://`` URL protocol handler for the current OS."""
    plat = _platform_name()
    if plat == "macos":
        return _register_macos(wormcroc_bin=wormcroc_bin)
    if plat == "linux":
        return _register_linux(wormcroc_bin=wormcroc_bin)
    if plat == "windows":
        return _register_windows(wormcroc_bin=wormcroc_bin)
    if plat == "termux":
        return _register_termux(consent_termux=consent_termux)
    return {
        "platform": plat,
        "registered": False,
        "target": None,
        "terminal": detect_terminal(),
    }


def handler_status() -> dict:
    """Check whether the ``wormcroc://`` URL handler is registered on the current OS."""
    plat = _platform_name()
    term = detect_terminal()

    if plat == "macos":
        target = os.path.expanduser("~/Applications/Wormcroc Handler.app")
        registered = False
        plist_path = os.path.join(target, "Contents", "Info.plist")
        if os.path.isdir(target) and os.path.isfile(plist_path):
            try:
                with open(plist_path, "rb") as f:
                    plist = plistlib.load(f)
                url_types = plist.get("CFBundleURLTypes") or []
                registered = any(
                    "wormcroc" in (entry.get("CFBundleURLSchemes") or [])
                    for entry in url_types
                    if isinstance(entry, dict)
                )
            except Exception:
                registered = False
        return {
            "platform": plat,
            "registered": registered,
            "target": target,
            "terminal": term,
        }

    if plat == "linux":
        target = os.path.expanduser("~/.local/share/applications/wormcroc-handler.desktop")
        registered = os.path.isfile(target)
        return {
            "platform": plat,
            "registered": registered,
            "target": target,
            "terminal": term,
        }

    if plat == "windows":
        target = r"HKCU\Software\Classes\wormcroc"
        registered = False
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, r"Software\Classes\wormcroc\shell\open\command"
            ):
                registered = True
        except OSError:
            registered = False
        return {
            "platform": plat,
            "registered": registered,
            "target": target,
            "terminal": term,
        }

    if plat == "termux":
        target = os.path.expanduser("~/.termux/termux.properties")
        return {
            "platform": plat,
            "registered": _termux_has_external_apps(target),
            "target": target,
            "terminal": term,
        }

    return {
        "platform": plat,
        "registered": False,
        "target": None,
        "terminal": term,
    }


def _maybe_hold(hold: bool) -> None:
    if hold and sys.stdin.isatty():
        try:
            input("\n  Press Enter to close...")
        except (EOFError, KeyboardInterrupt):
            pass


def handle_receive_uri(
    uri: str,
    cfg: dict | None = None,
    hold: bool = False,
) -> int:
    """Validate a ``wormcroc://receive`` URI and execute the receive transfer."""
    try:
        intent = parse_receive_uri(uri)
    except ValueError as exc:
        print(Style.red("error: ") + f"invalid wormcroc URI: {exc}", file=sys.stderr, flush=True)
        _maybe_hold(hold)
        return 1

    from .config import default_downloads_dir, load_config
    from .receive import choose_destination, do_recv

    resolved_cfg = cfg if cfg is not None else load_config()
    dest_hint = (
        resolved_cfg.get("default_receive_dir")
        or default_downloads_dir()
    )
    try:
        dest_display = choose_destination(None, resolved_cfg, interactive=False)
    except Exception:
        dest_display = dest_hint

    say("")
    say(f"  {Style.bold('wormcroc')} " + Style.dim("deep-link receive"))
    say(f"  engine:      {Style.cyan(intent.engine)}")
    say(f"  code:        {Style.green(intent.code)}")
    say(f"  destination: {Style.dim(dest_display)}")
    if intent.transfer_type:
        say(f"  type:        {Style.dim(intent.transfer_type)}")

    try:
        rc = do_recv(
            intent.code,
            engine=intent.engine,
            dest=None,
            yes=True,
            cfg=resolved_cfg,
            interactive=False,
        )
    except SystemExit as exc:
        rc = exc.code if isinstance(exc.code, int) else 1
    except FileNotFoundError as exc:
        print(Style.red("error: ") + f"required engine not found: {exc}", file=sys.stderr, flush=True)
        rc = 1
    except Exception as exc:
        print(Style.red("error: ") + f"receive failed: {exc}", file=sys.stderr, flush=True)
        rc = 1

    _maybe_hold(hold)
    return rc
