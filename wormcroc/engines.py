"""Transfer engine discovery, selection, codes, and archive helpers."""

from __future__ import annotations

import os
import random
import re
import subprocess
import sys
import tempfile
import urllib.parse
import zipfile
from typing import Any

from .utils import Style, die, have, os_label, prompt, say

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

WORDS: list[str] = sorted({w for w in _WORDS_RAW.split() if re.fullmatch(r"[a-z]{3,9}", w)})
_ENTROPY_BITS = len(WORDS)
_RNG = random.SystemRandom()

INSTALL_HINTS: dict[str, dict[str, str]] = {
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


def gen_code(engine: str) -> str:
    """Generate a transfer code: ``word-word-word`` for croc, ``N-word-word`` for wormhole."""
    if engine == "wormhole":
        return "{}-{}-{}".format(
            _RNG.randint(1, 999), _RNG.choice(WORDS), _RNG.choice(WORDS)
        )
    return "{}-{}-{}".format(_RNG.choice(WORDS), _RNG.choice(WORDS), _RNG.choice(WORDS))


def clean_code(s: str) -> str:
    """Extract a clean transfer code from raw text or a getcroc.com URL."""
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


def detect_engine(code: str) -> str | None:
    """Detect engine from code shape: wormhole starts with digits, croc is 3+ words."""
    if re.match(r"^\d+-[A-Za-z0-9]+(-[A-Za-z0-9]+)+$", code):
        return "wormhole"
    if re.match(r"^[A-Za-z0-9]+(-[A-Za-z0-9]+){2,}$", code):
        return "croc"
    return None


def engine_binary(engine: str) -> str:
    """Return the CLI binary name for *engine*."""
    return "croc" if engine == "croc" else "wormhole"


def engine_version(engine: str) -> str | None:
    """Return the installed version string for *engine*, or None if missing."""
    if not have(engine_binary(engine)):
        return None
    try:
        out = subprocess.run(
            [engine_binary(engine), "--version"],
            capture_output=True,
            text=True,
            timeout=10,
        )
        txt = (out.stdout or out.stderr or "").strip().splitlines()
        return txt[0].strip() if txt else "installed"
    except Exception:
        return "installed"


def croc_version_tuple() -> tuple[int, int, int] | None:
    """Parse installed croc semantic version as a 3-tuple."""
    v = engine_version("croc") or ""
    m = re.search(r"(\d+)\.(\d+)\.(\d+)", v)
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def croc_uses_env_secret() -> bool:
    """Return True if croc requires ``CROC_SECRET`` in env (>= 11.7.0)."""
    v = croc_version_tuple()
    return True if v is None else v >= (11, 7, 0)


def install_hint(engine: str) -> str:
    """Return a platform-appropriate install instruction for *engine*."""
    table = INSTALL_HINTS[engine]
    return "install it: " + table.get(os_label(), table["linux"])


def require_engine(engine: str) -> None:
    """Exit with install instructions if *engine* is not installed."""
    if not have(engine_binary(engine)):
        die(
            f"{engine_binary(engine)} is not installed.\n"
            f"  {install_hint(engine)}"
        )


def select_engine(
    preferred: str | None = None,
    cfg: dict[str, Any] | None = None,
    interactive: bool = False,
) -> str:
    """Choose between ``croc`` and ``wormhole``, prompting when appropriate."""
    avail = [e for e in ("croc", "wormhole") if have(engine_binary(e))]
    if not avail:
        die(
            "neither croc nor magic-wormhole is installed.\n"
            "  croc     : " + INSTALL_HINTS["croc"].get(os_label(), INSTALL_HINTS["croc"]["linux"]) + "\n"
            "  wormhole : " + INSTALL_HINTS["wormhole"].get(os_label(), INSTALL_HINTS["wormhole"]["linux"])
        )

    if preferred in ("croc", "wormhole"):
        if preferred in avail:
            return preferred
        other = avail[0]
        say("  " + Style.yellow(f"{engine_binary(preferred)} is not installed."))
        say("  " + install_hint(preferred))
        if interactive or sys.stdin.isatty():
            ans = prompt(f"  use {other} instead? [Y/n] › ")
            if ans is not None and ans.strip().lower() in ("", "y", "yes"):
                return other
        die(f"{engine_binary(preferred)} is not installed.\n  {install_hint(preferred)}")

    pref = (cfg or {}).get("preferred_engine", "ask")

    if len(avail) == 1:
        only = avail[0]
        if pref in ("croc", "wormhole") and pref != only:
            print(
                Style.yellow(f"warning: preferred_engine '{pref}' is not installed ")
                + Style.dim(f"({install_hint(pref)})"),
                file=sys.stderr,
                flush=True,
            )
            if interactive:
                ans = prompt(f"  use {only} instead? [Y/n] › ")
                if ans is None or ans.strip().lower() not in ("", "y", "yes"):
                    die(f"{engine_binary(pref)} is not installed.\n  {install_hint(pref)}")
        return only

    # Both engines are installed.
    if pref in ("croc", "wormhole"):
        return pref

    if interactive or sys.stdin.isatty():
        say("")
        say("  " + Style.bold("Both croc and magic-wormhole are installed."))
        while True:
            choice = prompt("  [1] croc (fastest, native folders)  [2] magic-wormhole  › ")
            if choice is None:
                die("cancelled", 130)
            c = choice.strip().lower()
            if c in ("1", "c", "croc"):
                return "croc"
            if c in ("2", "w", "wormhole", "magic-wormhole"):
                return "wormhole"
            say("  " + Style.yellow("please enter 1 or 2"))

    print(
        "note: both croc and magic-wormhole are installed; defaulting to croc in non-interactive mode "
        "(pass --croc/--wormhole or set preferred_engine)",
        file=sys.stderr,
        flush=True,
    )
    return "croc"


default_engine = select_engine


def make_zip(paths: list[str], name_hint: str = "bundle") -> str:
    """Pack multiple files/folders into a temporary zip archive for magic-wormhole."""
    fd, tmp = tempfile.mkstemp(
        suffix=".zip", prefix="wormcroc-" + re.sub(r"[^A-Za-z0-9._-]+", "-", name_hint) + "-"
    )
    os.close(fd)
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in paths:
            if os.path.isdir(p):
                for root, _dirs, files in os.walk(p):
                    for f in files:
                        full = os.path.join(root, f)
                        rel = os.path.relpath(full, os.path.dirname(p))
                        z.write(full, rel)
            else:
                z.write(p, os.path.basename(p))
    return tmp
