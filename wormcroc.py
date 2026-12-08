#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
wormcroc - one command for croc and magic-wormhole.

  https://github.com/Bvesroy/wormcroc

Single file, standard library only. Needs Python 3.8+ and at least one of
`croc` / `wormhole` installed. MIT licensed.
"""

from __future__ import annotations

import argparse
import difflib
import os
import platform
import random
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
import zipfile

__version__ = "1.0.0"
REPO = "https://github.com/Bvesroy/wormcroc"
RAW_URL = "https://raw.githubusercontent.com/Bvesroy/wormcroc/main/wormcroc.py"
WINDOWS = os.name == "nt"
IS_TERMUX = os.environ.get("PREFIX", "").startswith("/data/data/com.termux")


# --------------------------------------------------------------------------
# words used to build codes (512 short, unambiguous English words)
# --------------------------------------------------------------------------

_WORDS_RAW = """
acid acorn actor adapt adobe adult after again agent agile agree ahead alarm
album alert alien align alive alley allow alpha altar amber amend ample anchor
angel angle ankle annex anvil apple apron arbor arch arena argue arise armor
array arrow ashen aspen asset atlas attic audio audit aunts autos avoid awake
award aware awful azure badge bagel baker balance balmy bamboo banjo barge
basic basin batch beach beard beast begin being belly below bench berry bison
black blade blame bland blank blast blaze bleak blend bless blimp blind blink
block bloom blown blues blunt blush board boast bonus boost booth bound boxer
brace braid brain brake brand brass brave bread break breed brick bride brief
bring brink brisk broad brook broom brown brush buddy budge bugle build built
bulge bulky bunch bunny burnt burst buyer cabin cable cacao cadet camel canal
candle candy canoe canyon cargo carol carry carve catch cater cause cease
cedar chain chair chalk champ chant chaos charm chart chase cheap check cheer
chess chest chief child chill chime china chips chirp choir chose chunk cider
cigar civic claim clamp clash clasp class clean clear clerk click cliff climb
cling cloak clock clone close cloth cloud clove clown clump coach coast cobra
cocoa colon color comet comic coral corner corny couch cough count court cover
covet crack craft crane crank crash crater crawl crazy cream creek creep crest
crimp crisp croak crock cross crowd crown crude crumb crush crust cubic curly
curry curve cycle daily dairy daisy dance dandy dated dealt debit debut decay
decal decor decoy delay delta dense depth derby devil dijon dimly diner dirty
ditch diver dizzy dodge doing donor donut dopey dodge dough dozen draft drain
drake drama drank drape drawl drawn dread dream dress dried drift drill drink
drive droll drone drove drown druid dryer duchy dully dummy dunes dusky dusty
dwarf dwell dying eager eagle early earth ease east eater ebony echo edict
eddis eight elbow elder elect elite elope ember emcee empty enact endow enemy
enjoy enter entry envoy equal equip erase erect error erupt essay ether ethic
evade event every exact exalt excel exert exile exist expel extra fable faced
facet faded faint fairy faith false fancy farce fatal fault favor feast fence
ferry fetch fever fiber field fiend fiery fifth fifty fight filch filed filet
filly filmy final finch finer first fixed fizzy flair flake flame flank flash
flask fleet flesh flick flier fling flint float flock flood floor flora floss
flour flout flown fluid flung flush flute foamy focal focus foggy folly foods
force forge forgo forte forth forty forum found foyer frail frame frank fraud
fresh fried frill frisk frock frost frown froze fruit fudge fully fungi funny
furry fussy fuzzy gable gadget gaily gamer gamma gaudy gauge gaunt gauze
gavel gecko gecko genie genre ghost giant giddy given giver	glade gland glare
glass glaze gleam glide glint gloat globe gloom glory gloss glove glued gnome
goal goat goblet going golly gonad gooey gouge gourd grace grade grain grand
grant grape graph grasp grass grave gravy graze great greed green greet grill
grime grind gripe groan groin groom grope gross group grout grove growl grown
gruel gruff grunt guard guess guest guide guild guilt gully gusto gusty habit
hairy halve handy happy hardy harsh haste hatch haunt haven havoc hazel heart
heavy hedge hefty hello hence herb heron hilly hinge hippo hitch hoard hobby
hoist holly honey honor horde horse hotel hound house hover human humid humor
hunch hurry husky hyena icing ideal idiom idiot igloo image imply inbox incur
index inept inert infer ingot inlet inner input inter intro irate irony issue
ivory jaunt jelly jerky jetty jewel jiffy joint joker jolly joust judge juice
juicy jumbo jumpy junky jury kappa karma kayak kebab kelp kendo khaki kinda
kiosk kitty knack kneel knelt knife knock knoll known koala kudos label labor
laden ladle lager lance lanky lapel lapse large larva laser lasso latch later
lathe latte laugh layer leach leafy leaky leant leap learn lease leash least
leave ledge leech leery left legato legal lemon lemur level lever libel light
lilac limbo limit linen liner lingo lipid litter liver llama loath lobby local
locus lodge lofty logic loose lorry loser lotus louse lousy lover lower loyal
lucid lucky lumen lunch lunge lupin lurch lying lyric macaw macho macro madam
magic magma maize major maker mango manic manor maple march marsh mason match
maybe mayor meant meaty medal media melon mercy merge merit merry messy metal
meter micro midst might mimic mince minor minus mirth miser misty mixed moccasin
model modem moist molar money monk month moody moose moral morph mossy motel
motif motor motto mound mount mourn mouse mouth movie mower mucus muddy muffin
muggy mulch mummy munch mural murky mushy music musty muted mutiny myrrh nacho
nadir naive nanny nasal nasty naval navel needy neigh nerdy nerve never newer
newly news niche niece night nimble ninja ninth noble nobly noise noisy nomad
north nosey notch noted novel nudge nurse nutty nylon oasis occur ocean octet
offer often ogre olive omega onion onset opera opine optic orbit order organ
other otter ought ounce outer ovals ovary overt owing owner oxide ozone pacer
paddy pagan paint pale palm panda panel panic paper parka parry parse party
pasta paste patch patio patty pause paved payer peace peach pearl pedal penny
perch peril perky pesky petal petty phase phone photo piano picky piece piety
pilot pinch pines pinky pinto piper pitch pivot pixel pizza place plaid plain
plane plank plant plate plaza plead pleat plied plier pluck plumb plume plump
plunk plush poems poetic point poise poker polar polka poppy porch porous portly
posse pouch pound pouty power prank prawn preen press price pride prime primo
print prior prism prize probe prone prong proof props prose proud prove prowl
prune public puffy pulse pumas punch pupil puppy puree purge purse pushy putty
pylon quack quail quake qualm quark quart queen query quest queue quick quiet
quill quilt quirk quota quote rabid raced radar radio rafts rail rainy raise
rally ranch range rapid ratio raven razor reach react ready realm rebel rebus
recap recur reedy refer regal reign relax relay relic remit renal renew repay
repel reply reset resin retro reuse revel rhino rhyme rider ridge rifle right
rigid rigor rinse riper risen risky rival river roast robin robot rocky rodeo
rogue roomy roost ropes rotor rouge rough round route rover royal ruddy ruler
rumor runny rural rusty saber sadly safer saint salad salon salsa salty sandy
satin satyr sauce saucy sauna saved savor savvy scald scale scalp scant scarf
scary scene scent scoff scold scoop scoot scope score scorn scout scowl scrap
scrub scuba scuff sedan sedge seize sense sepia serum serve seven sever sewer
shade shady shaft shake shaky shale shall shame shape share shark sharp shave
shawl sheaf sheen sheep sheer sheet shelf shell shift shine shiny shirt shock
shone shoos shore short shout shove shown shrub shrug shunt shush sider sieve
sight sigma silky silly silty since sinew siren sixth sixty sized skate skiff
skill skirt skull skunk slack slain slate sleek sleep sleet slept slice slick
slide slime slimy sling slink slope slosh sloth slump slung slurp slush slyly
small smart smash smear smell smelt smile smirk smite smoke smoky snack snail
snake snaky snare snarl sneak sneer snide sniff snipe snoop snore snort snout
snowy snuck snuff soapy sober soggy solar solid solve sonar sonic sooth sorry
sound south space spade spare spark spasm spawn speak spear speck speed spell
spend spent spice spicy spied spike spill spilt spine spiny spire spite splat
split spoil spoke spoof spook spool spoon spore sport spout spray spree sprig
spunk spurn spurt squad squat squib stack staff stage staid stain stair stake
stale stalk stall stamp stand stark start state stave steak steal steam steed
steel steep steer stein stern stick stiff still stilt sting stink stint stock
stoic stoke stole stomp stone stony stood stool stoop store stork storm story
stout stove strap straw stray strip strut stuck study stuff stump stung stunt
style suave sugar suite sulky sunny super surge surly sushi swamp swarm swath
swear sweat sweep sweet swell swept swift swine swing swipe swirl swish swoop
sword sworn swung syrup table taboo tacky taffy taint taken taker tally talon
tango tangy taper tapir tardy tarot tasty tatty taunt tawny teach tease teddy
teeth tempo tenet tenor tense tenth tepee tepid terse testy thank theft their
theme there these thick thief thigh thing think third thorn those three threw
throb throw thumb thump tibia tidal tiger tight tilde timer timid tipsy titan
tithe title toast today token tonal tonic tooth topaz topic torch torso total
totem touch tough towel tower toxic trace track tract trade trail train trait
tramp trash tread treat trend triad trial tribe trick tried tripe trite troll
troop trope trout truce truck truly trump trunk trust truth tulip tumor tunic
turbo tutor twang tweak tweed tweet twice twine twirl twist typal udder ulcer
ultra umbra uncle uncut under undue unfed unfit unite unity unlit until untie
upper upset urban urged usage usher usual utter vague valet valid valor value
valve vapor vault veiny velum venom venue verb verge verse verso vicar video
vigor villa vinyl viola viper viral virus visit visor vixen vocal vodka vogue
voice voter vouch vowel wafer wager wagon waist waive waltz waned wares warty
waste watch water waver waxen weary weave wedge weedy weigh weird whale wharf
wheat wheel where which while whine whirl whisk white whole whoop widen wider
widow width wield wight wimpy wince winch windy wiper wired wiser witch witty
woken woman women woody wooed woozy wordy world worry worse worst worth would
wound woven wrath wreck wrest wring wrist write wrong wrote yacht yeast yield
young yours youth zebra zesty zonal
"""

WORDS = sorted({w for w in _WORDS_RAW.split() if re.fullmatch(r"[a-z]{3,9}", w)})
_ENTROPY_BITS = len(WORDS)


# --------------------------------------------------------------------------
# output helpers
# --------------------------------------------------------------------------

class Style:
    on = bool(sys.stdout.isatty()) and not os.environ.get("NO_COLOR")

    @staticmethod
    def _c(code, text):
        return f"\033[{code}m{text}\033[0m" if Style.on else text

    @staticmethod
    def bold(t):
        return Style._c("1", t)

    @staticmethod
    def dim(t):
        return Style._c("2", t)

    @staticmethod
    def cyan(t):
        return Style._c("36", t)

    @staticmethod
    def green(t):
        return Style._c("32", t)

    @staticmethod
    def yellow(t):
        return Style._c("33", t)

    @staticmethod
    def red(t):
        return Style._c("31", t)

    @staticmethod
    def magenta(t):
        return Style._c("35", t)


def say(*a):
    print(*a, flush=True)


def die(msg, code=1):
    print(Style.red("error: ") + msg, file=sys.stderr, flush=True)
    sys.exit(code)


def rule(ch="─", width=66):
    return Style.dim(ch * width)


def big_code(code):
    bar = "─" * (len(code) + 6)
    lines = [
        "",
        Style.green("  ┌" + bar + "┐"),
        Style.green("  │   ") + Style.bold(code) + Style.green("   │"),
        Style.green("  └" + bar + "┘"),
        "",
    ]
    return "\n".join(lines)


# --------------------------------------------------------------------------
# small platform helpers
# --------------------------------------------------------------------------

def have(binary):
    return shutil.which(binary) is not None


def os_label():
    if IS_TERMUX:
        return "termux"
    if WINDOWS:
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def copy_to_clipboard(text):
    if not text:
        return None
    candidates = []
    if WINDOWS:
        candidates = [["clip"]]
    elif sys.platform == "darwin":
        candidates = [["pbcopy"]]
    else:
        candidates = [
            ["wl-copy"],
            ["xclip", "-selection", "clipboard"],
            ["xsel", "--clipboard", "--input"],
            ["termux-clipboard-set"],
            ["clip.exe"],
        ]
    for cmd in candidates:
        if not have(cmd[0]):
            continue
        try:
            p = subprocess.run(
                cmd,
                input=text.encode("utf-8", "replace"),
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=6,
            )
            if p.returncode == 0:
                return cmd[0]
        except Exception:
            continue
    return None


def human_bytes(n):
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024.0


def path_size(p):
    try:
        if os.path.isdir(p):
            total = 0
            for root, _dirs, files in os.walk(p):
                for f in files:
                    try:
                        total += os.path.getsize(os.path.join(root, f))
                    except OSError:
                        pass
            return total
        return os.path.getsize(p)
    except OSError:
        return 0


# --------------------------------------------------------------------------
# drag & drop path repair
# --------------------------------------------------------------------------
# Terminals hand you a dropped file in wildly different shapes:
#   macOS Terminal.app   /Users/me/My\ File.pdf
#   iTerm2 / most GUIs   /Users/me/My File.pdf   or  '/Users/me/My File.pdf'
#   PowerShell / cmd     "C:\Users\me\My File.pdf"
#   any browser-ish      file:///Users/me/My%20File.pdf
#   Termux               ~/storage/shared/Download/x.pdf
# We try every plausible reading and take the first one that exists on disk.

_SHELL_ESC = re.compile(r"\\([ \\'\"()\[\]{}&$#!*?<>|;~`])")


def _path_candidates(raw):
    seen, out = set(), []

    def add(v):
        v = v.strip().replace("\u00a0", " ")
        if v and v not in seen:
            seen.add(v)
            out.append(v)

    add(raw)
    a = raw.strip()

    # file:// URLs (and file:///C:/... on Windows)
    if a.lower().startswith("file:"):
        parsed = urllib.parse.urlparse(a)
        p = urllib.parse.unquote(parsed.path)
        if re.match(r"^/[A-Za-z]:", p):
            p = p[1:]
        if parsed.netloc and parsed.netloc not in ("", "localhost"):
            p = f"//{parsed.netloc}{p}"
        add(p)

    # a pasted shell command like: open '/path/file.pdf'
    if a.startswith("& "):
        add(a[2:])

    # wrapping quotes
    while len(a) >= 2 and a[0] == a[-1] and a[0] in "'\"":
        a = a[1:-1].strip()
        add(a)

    # POSIX backslash escapes (Terminal.app drag)
    if os.sep == "/" and "\\" in a:
        add(_SHELL_ESC.sub(r"\1", a))

    # Windows: doubled backslashes from a JSON-ish paste
    if "\\\\" in a:
        add(a.replace("\\\\", "\\"))

    # leading ./ and $HOME / ~
    for v in list(out):
        if v.startswith("$HOME/") or v.startswith("${HOME}/"):
            add(v.replace("${HOME}", "~").replace("$HOME", "~"))

    return out


def resolve_paths(raws):
    """Return (existing_paths, problems)."""
    good, bad = [], []
    for raw in raws:
        picked = None
        for cand in _path_candidates(raw):
            expanded = os.path.expanduser(os.path.expandvars(cand))
            if os.path.exists(expanded):
                picked = os.path.abspath(expanded)
                break
        if picked:
            if picked not in good:
                good.append(picked)
        else:
            bad.append(raw)
    return good, bad


def suggest_path(raw):
    """Best-effort 'did you mean' for a path the OS could not find."""
    guess = os.path.expanduser(os.path.expandvars(raw.strip().strip("'\"")))
    guess = guess.replace("\\ ", " ")
    parent, name = os.path.split(guess)
    parent = parent or "."
    if not os.path.isdir(parent):
        return None
    try:
        names = os.listdir(parent)
    except OSError:
        return None
    close = difflib.get_close_matches(name, names, n=1, cutoff=0.5)
    if close:
        return os.path.join(parent, close[0])
    return None


def describe_missing(raw):
    hint = suggest_path(raw)
    msg = f"no such file or directory: {raw}"
    if hint:
        msg += f"\n  did you mean: {hint}"
    else:
        msg += (
            "\n  if you dragged a file in, quote it yourself: "
            + ('"C:\\path\\with space.pdf"' if WINDOWS else "'/path/with space.pdf'")
        )
    return msg


# --------------------------------------------------------------------------
# codes: generation, cleaning, engine detection
# --------------------------------------------------------------------------

_RNG = random.SystemRandom()


def gen_code(engine):
    """croc: word-word-word   magic-wormhole: N-word-word."""
    if engine == "wormhole":
        return "{}-{}-{}".format(
            _RNG.randint(1, 999), _RNG.choice(WORDS), _RNG.choice(WORDS)
        )
    return "{}-{}-{}".format(_RNG.choice(WORDS), _RNG.choice(WORDS), _RNG.choice(WORDS))


def clean_code(s):
    s = s.strip().strip("'\"").strip()
    if not s:
        return s
    m = re.search(r"[?&]code=([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)", s)
    if m:
        return m.group(1)
    if s.lower().startswith(("http://", "https://")):
        path = urllib.parse.urlparse(s).path.strip("/")
        if path:
            return path.split("/")[-1]
        frag = urllib.parse.urlparse(s).fragment.strip("/")
        if frag:
            return frag.split("/")[-1]
    return s


def detect_engine(code):
    """wormhole codes start with digits; croc codes are 3+ words."""
    if re.match(r"^\d+-[A-Za-z0-9]+(-[A-Za-z0-9]+)+$", code):
        return "wormhole"
    if re.match(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+){2,}$", code):
        return "croc"
    return None


def engine_binary(engine):
    return "croc" if engine == "croc" else "wormhole"


def croc_version_tuple():
    v = engine_version("croc") or ""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", v)
    return tuple(int(x) for x in m.groups()) if m else None


def croc_uses_env_secret():
    """croc >= 11.7 refuses codes on the command line (they leak into history).
    It wants CROC_SECRET in the environment instead. Older croc needs the
    positional code / --code flag."""
    v = croc_version_tuple()
    return True if v is None else v >= (11, 7, 0)


def engine_version(engine):
    if not have(engine_binary(engine)):
        return None
    try:
        out = subprocess.run(
            [engine_binary(engine), "--version"],
            capture_output=True, text=True, timeout=10,
        )
        txt = (out.stdout or out.stderr or "").strip().splitlines()
        return txt[0].strip() if txt else "installed"
    except Exception:
        return "installed"


def require_engine(engine):
    if not have(engine_binary(engine)):
        die(
            f"{engine_binary(engine)} is not installed.\n"
            f"  {install_hint(engine)}"
        )


INSTALL_HINTS = {
    "croc": {
        "macos": "brew install croc",
        "linux": "curl https://getcroc.schollz.com | bash   (or: snap install croc)",
        "termux": "pkg install croc",
        "windows": "winget install schollz.croc   (or: scoop install croc)",
    },
    "wormhole": {
        "macos": "brew install magic-wormhole",
        "linux": "pipx install magic-wormhole   (or: apt install magic-wormhole)",
        "termux": "pkg install python && pip install magic-wormhole",
        "windows": "pip install magic-wormhole   (needs Python from python.org or winget install Python.Python.3.12)",
    },
}


def install_hint(engine):
    table = INSTALL_HINTS[engine]
    return "install it: " + table.get(os_label(), table["linux"])


def default_engine(preferred=None):
    if preferred:
        require_engine(preferred)
        return preferred
    avail = [e for e in ("croc", "wormhole") if have(engine_binary(e))]
    if not avail:
        die(
            "neither croc nor magic-wormhole is installed.\n"
            "  croc     : " + INSTALL_HINTS["croc"].get(os_label(), INSTALL_HINTS["croc"]["linux"]) + "\n"
            "  wormhole : " + INSTALL_HINTS["wormhole"].get(os_label(), INSTALL_HINTS["wormhole"]["linux"])
        )
    return "croc" if "croc" in avail else "wormhole"


# --------------------------------------------------------------------------
# doctor
# --------------------------------------------------------------------------

def probe(host, port, timeout=3.0):
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:
        return False


def cmd_doctor(args):
    say("")
    say("  " + Style.bold("wormcroc") + f" {__version__}  " + Style.dim(f"({REPO})"))
    say(rule())
    say(f"  platform        {platform.system()} {platform.machine()}  [{os_label()}]")
    say(f"  python          {platform.python_version()}  ({sys.executable})")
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
    clip = None
    for c in (["pbcopy"] if sys.platform == "darwin" else ["wl-copy", "xclip", "xsel", "termux-clipboard-set", "clip"]) :
        if have(c):
            clip = c
            break
    say(f"  {Style.green('OK') if clip else Style.dim('--')}   clipboard  {clip or 'no clipboard tool found (codes will just be printed)'}")
    if not args.no_net:
        say("")
        if have("croc"):
            reachable = probe("croc.schollz.com", 9009)
            say(f"  {'OK  ' if reachable else 'WARN'} relay      croc.schollz.com:9009 {'reachable' if reachable else 'unreachable (firewall? try: croc --relay \"\" ...)'}")
        if have("wormhole"):
            reachable = probe("relay.magic-wormhole.io", 4000)
            say(f"  {'OK  ' if reachable else 'WARN'} relay      relay.magic-wormhole.io:4000 {'reachable' if reachable else 'unreachable (proxy/firewall?)'}")
    say(rule())
    say("  " + (Style.green("ready") if ok else Style.yellow("install the missing engine above to send files")))
    say("")
    return 0 if ok else 1


# --------------------------------------------------------------------------
# send
# --------------------------------------------------------------------------

def make_zip(paths, name_hint="bundle"):
    """magic-wormhole sends one thing at a time; pack the rest."""
    fd, tmp = tempfile.mkstemp(
        suffix=".zip", prefix="wormcroc-" + re.sub(r"[^A-Za-z0-9._-]+", "-", name_hint) + "-"
    )
    os.close(fd)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in paths:
            if os.path.isdir(p):
                base = os.path.basename(p.rstrip(os.sep)) or "folder"
                for root, _dirs, files in os.walk(p):
                    for f in files:
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, os.path.dirname(p))
                        z.write(full, rel)
            else:
                z.write(p, os.path.basename(p))
    return tmp


def announce(code, engine, text=None):
    say(big_code(code))
    copied = copy_to_clipboard(code)
    if copied:
        say(Style.dim(f"  code copied to your clipboard ({copied})"))
    say("  " + Style.bold("On the other machine, run:"))
    say("    " + Style.cyan(f"wormcroc get {code}"))
    if engine == "croc":
        say("    " + Style.dim(f"croc {code}"))
        say("  " + Style.bold("or open in a browser:"))
        say("    " + Style.cyan(f"https://getcroc.com/?code={code}"))
    else:
        say("    " + Style.dim(f"wormhole receive {code}"))
    if not have("wormhole") or not have("croc"):
        say("  " + Style.dim("(the receiver only needs one of the two engines)"))
    say("")
    say(rule())
    say("")


def do_send(paths, engine, text=None, qr=False, custom_code=None):
    engine = default_engine(engine)
    require_engine(engine)

    tmp_zip = None
    code = custom_code or gen_code(engine)
    payload = ""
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

    say("")
    say(f"  {Style.bold('wormcroc')} " + Style.dim(f"· {engine}") + "  →  " + payload)
    announce(code, engine, text)

    env = dict(os.environ)
    if engine == "croc":
        cmd = ["croc", "send"]
        if croc_uses_env_secret():
            env["CROC_SECRET"] = code
        else:
            cmd += ["--code", code]
        if qr:
            cmd.append("--qr")
        cmd += (["--text", text] if text is not None else paths)
    else:
        cmd = ["wormhole", "send", "--code", code]
        if qr:
            cmd.append("--qr")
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


# --------------------------------------------------------------------------
# receive
# --------------------------------------------------------------------------

def do_recv(code, engine=None, dest=None, yes=True):
    code = clean_code(code)
    if not code:
        die("no code given")
    engine = engine or detect_engine(code) or default_engine()
    require_engine(engine)

    say("")
    say(f"  {Style.bold('wormcroc')} " + Style.dim(f"· {engine}") + "  ←  " + Style.cyan(code))
    if dest:
        say("  " + Style.dim(f"saving to {os.path.abspath(dest)}"))
    else:
        say("  " + Style.dim(f"saving to {os.getcwd()}"))
    say(rule())
    say("")

    if engine == "croc":
        cmd = ["croc"] + (["--yes"] if yes else [])
        env = dict(os.environ)
        if croc_uses_env_secret():
            env["CROC_SECRET"] = code
        else:
            cmd.append(code)
        cwd = None
        if dest:
            os.makedirs(dest, exist_ok=True)
            cwd = os.path.abspath(dest)
        return subprocess.call(cmd, cwd=cwd, env=env)

    cmd = ["wormhole", "receive"]
    if yes:
        cmd.append("--accept-file")
    if dest:
        cmd += ["-o", dest]
    cmd.append(code)
    return subprocess.call(cmd)


# --------------------------------------------------------------------------
# self update
# --------------------------------------------------------------------------

def cmd_update(args):
    say(f"  checking {RAW_URL}")
    try:
        with urllib.request.urlopen(RAW_URL, timeout=30) as r:
            new = r.read().decode("utf-8")
    except Exception as exc:
        die(f"could not download: {exc}")
    m = re.search(r'^__version__ = "([^"]+)"', new, re.M)
    remote = m.group(1) if m else "?"
    if remote == __version__ and not args.force:
        say(f"  already up to date ({__version__})")
        return 0
    target = os.path.realpath(os.path.abspath(sys.argv[0]))
    if target.endswith(".pyc") or not os.access(target, os.W_OK):
        die(f"cannot write to {target}\n  reinstall instead: curl -fsSL {REPO}/raw/main/install.sh | sh")
    backup = target + ".bak"
    try:
        shutil.copy2(target, backup)
        with open(target, "w", encoding="utf-8") as fh:
            fh.write(new)
        os.chmod(target, 0o755)
    except Exception as exc:
        die(f"update failed: {exc}")
    say(Style.green(f"  updated {__version__} -> {remote}  ({target})"))
    return 0


# --------------------------------------------------------------------------
# interactive mode (drag & drop lives here)
# --------------------------------------------------------------------------

def prompt(msg="  wormcroc › "):
    try:
        return input(msg)
    except (EOFError, KeyboardInterrupt):
        print()
        return None


def show_menu():
    say("")
    say("  " + Style.bold("wormcroc") + f" {__version__}  " + Style.dim(REPO))
    say(rule())
    engines = []
    for e in ("croc", "wormhole"):
        v = engine_version(e)
        engines.append(
            (Style.green("● ") if v else Style.yellow("○ ")) + e +
            (Style.dim(" " + v) if v else Style.dim(" (not installed)"))
        )
    say("  " + "   ".join(engines))
    say(rule())
    say("   " + Style.bold("1") + "  send files or a folder      " + Style.dim("croc - fastest"))
    say("   " + Style.bold("2") + "  send files or a folder      " + Style.dim("magic-wormhole"))
    say("   " + Style.bold("3") + "  send text")
    say("   " + Style.bold("4") + "  receive  " + Style.dim("(paste a code)"))
    say("   " + Style.bold("5") + "  doctor   " + Style.dim("(check install & relays)"))
    say("   " + Style.bold("q") + "  quit")
    say(rule())
    say("  " + Style.dim("Drag a file into this window (or type a path) to send it right away."))
    say("  " + Style.dim("Type a code (for example 4-purple-horse) to receive."))
    say("")


def parse_file_args(line_or_list):
    """Split a typed/dragged line into paths without breaking quoted names."""
    if isinstance(line_or_list, str):
        try:
            parts = shlex.split(line_or_list, posix=not WINDOWS)
        except ValueError:
            parts = line_or_list.split()
    else:
        parts = list(line_or_list)
    return [p for p in parts if p]


def send_flow(raw_args, engine):
    paths, bad = resolve_paths(raw_args)
    if bad:
        die(describe_missing(bad[0]))
    if not paths:
        say("  " + Style.dim("no files given"))
        return 1
    total = sum(path_size(p) for p in paths)
    say("  " + Style.dim(f"{len(paths)} item(s), {human_bytes(total)}"))
    return do_send(paths, engine)


def recv_flow(code, engine=None, dest=None):
    return do_recv(code, engine=engine, dest=dest, yes=True)


def interactive():
    show_menu()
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
            show_menu()
            continue
        if low in ("1", "2"):
            engine = "croc" if low == "1" else "wormhole"
            if not have(engine_binary(engine)):
                say("  " + Style.yellow(f"{engine} is not installed."))
                say("  " + install_hint(engine))
                continue
            typed = prompt("  drag files here or type a path › ")
            if typed is None:
                continue
            if not typed.strip():
                continue
            try:
                send_flow(parse_file_args(typed), engine)
            except SystemExit:
                pass
            say("")
            continue
        if low == "3":
            eng = "wormhole" if have("wormhole") else "croc"
            msg = prompt("  text to send › ")
            if msg is None or not msg.strip():
                continue
            try:
                do_send([], eng, text=msg)
            except SystemExit:
                pass
            say("")
            continue
        if low in ("4", "get", "recv", "receive"):
            code = prompt("  paste the code › ")
            if code is None or not code.strip():
                continue
            try:
                recv_flow(parse_file_args(code)[0] if parse_file_args(code) else code)
            except SystemExit:
                pass
            say("")
            continue
        if low == "5" or low == "doctor":
            cmd_doctor(argparse.Namespace(no_net=False))
            continue

        if low.startswith(("get ", "recv ", "receive ", "download ")):
            rest = line.split(" ", 1)[1].strip()
            parts = parse_file_args(rest)
            if parts:
                try:
                    recv_flow(parts[0], dest=parts[1] if len(parts) > 1 else None)
                except SystemExit:
                    pass
                say("")
            continue

        guessed = detect_engine(clean_code(line))
        if guessed and " " not in line:
            try:
                recv_flow(clean_code(line))
            except SystemExit:
                pass
            say("")
            continue

        # anything else is treated as one or more paths (that's a drag & drop)
        try:
            send_flow(parse_file_args(line), None)
        except SystemExit:
            pass
        say("")


# --------------------------------------------------------------------------
# argument parsing
# --------------------------------------------------------------------------

COMMANDS = {
    "send", "upload", "put",
    "get", "recv", "receive", "download", "fetch",
    "doctor", "update", "menu", "help",
}

EPILOG = """examples:
  wormcroc                                  open the interactive menu
  wormcroc send report.pdf                   send with croc (default)
  wormcroc send --wormhole report.pdf        send with magic-wormhole
  wormcroc send ~/Downloads/photos/          send a whole folder
  wormcroc send --text "hello there"         send a short text message
  wormcroc get hence-antique-color           receive (engine auto-detected)
  wormcroc get 4-purple-horse -o ~/Downloads receive into a folder
  wormcroc ~/Pictures/cat.jpg                bare path works too
  wormcroc 4-purple-horse                    bare code works too
  wormcroc doctor                            check engines, clipboard, relays

drag & drop:
  Run `wormcroc`, then drag files into the terminal window and press enter.
  macOS Terminal escapes spaces (My\\ File.pdf), iTerm2/PowerShell quote them
  ("My File.pdf"), browsers paste file:// URIs - all of it is understood.
"""


def build_parser():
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
    sp.add_argument("--qr", action="store_true", help="also show a QR code for the receiver")

    gp = sub.add_parser("get", aliases=["recv", "receive", "download", "fetch"], help="receive a transfer")
    gp.add_argument("code", help="the code phrase (or the getcroc.com link)")
    gp.add_argument("-o", "--out", metavar="DIR", help="save into this directory")
    gp.add_argument("--croc", dest="engine", action="store_const", const="croc", help="force croc")
    gp.add_argument("--wormhole", dest="engine", action="store_const", const="wormhole", help="force magic-wormhole")
    gp.add_argument("--ask", action="store_true", help="ask before accepting (default: accept automatically)")

    dp = sub.add_parser("doctor", help="check the install, clipboard and relay reachability")
    dp.add_argument("--no-net", action="store_true", help="skip the relay reachability probe")

    up = sub.add_parser("update", help="update wormcroc in place from GitHub")
    up.add_argument("--force", action="store_true")

    sub.add_parser("menu", help="interactive menu (default when run with no arguments)")
    return p


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)

    # `wormcroc <path>` / `wormcroc <code>` shorthand
    if argv and not argv[0].startswith("-") and argv[0].lower() not in COMMANDS:
        head = argv[0]
        if os.path.exists(os.path.expanduser(head)):
            argv = ["send"] + argv
        elif detect_engine(clean_code(head)):
            argv = ["get"] + argv

    parser = build_parser()
    args = parser.parse_args(argv)

    cmd = (args.cmd or "").lower()
    if cmd in ("send", "upload", "put"):
        if args.text is None and not args.paths:
            die("nothing to send. drag a file in, or use --text 'message'\n  see: wormcroc send --help")
        paths, bad = resolve_paths(args.paths)
        if bad:
            die(describe_missing(bad[0]))
        return do_send(paths, args.engine, text=args.text, qr=args.qr, custom_code=args.code)
    if cmd in ("get", "recv", "receive", "download", "fetch"):
        return do_recv(args.code, engine=args.engine, dest=args.out, yes=not args.ask)
    if cmd == "doctor":
        return cmd_doctor(args)
    if cmd == "update":
        return cmd_update(args)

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
