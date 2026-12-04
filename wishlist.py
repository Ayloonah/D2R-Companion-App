"""
Wishlist handling for the D2R Loot Companion.

This module is the bridge between what the user wants and what the OCR
pipeline found on screen. It does three things:

1. Defines a common "stat key" for every affix, so a tooltip line such as
   "Fire Resist +30%" and a Maxroll shorthand such as "30 fr" end up with the
   same key and can be compared.
2. Parses wishlists, either pasted from Maxroll ("Nagelring Ring 75 ar 30 mf")
   or built by hand, into WishItem objects.
3. Compares scanned tooltips against a wishlist and produces the markers the UI
   draws: a star for a wanted item, and green/orange for affixes that meet or
   miss the wanted value.

Stat keys are based on the game's own stat templates (data/stat_templates.json).
A few templates the game builds at runtime (class skills, skill trees, sockets)
are missing from that file, so they are added in EXTRA_TEMPLATES below.
"""

import difflib
import json
import os
import re
from dataclasses import dataclass, field

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")

# ---------------------------------------------------------------------------
# Game data
# ---------------------------------------------------------------------------

CLASSES = ["Amazon", "Sorceress", "Necromancer", "Paladin", "Barbarian",
           "Druid", "Assassin", "Warlock"]

# Class-specific skill trees, as D2R prints them ("+3 to Cold Skills (Sorceress Only)")
SKILL_TREES = {
    "Amazon": ["Bow and Crossbow Skills", "Passive and Magic Skills", "Javelin and Spear Skills"],
    "Sorceress": ["Fire Skills", "Lightning Skills", "Cold Skills"],
    "Necromancer": ["Curses", "Poison and Bone Skills", "Summoning Skills"],
    "Paladin": ["Combat Skills", "Offensive Auras", "Defensive Auras"],
    "Barbarian": ["Combat Skills", "Masteries", "Warcries"],
    "Druid": ["Summoning Skills", "Shape Shifting Skills", "Elemental Skills"],
    "Assassin": ["Martial Arts", "Shadow Disciplines", "Traps"],
    "Warlock": ["Chaos Skills", "Demon Skills"],
}

# Templates the game builds at runtime that are not in stat_templates.json.
# The OCR pipeline should match against these too (see all_templates()).
EXTRA_TEMPLATES = (
    [f"%+d to {c} Skill Levels" for c in CLASSES]
    + [f"%+d to {t} ({c} Only)" for c, trees in SKILL_TREES.items() for t in trees]
    + [f"%+d to {e} Skills" for e in ("Fire", "Cold", "Lightning", "Poison", "Magic")]
    + ["Socketed (%d)", "Ethereal (Cannot be Repaired)"]
)


def load_json(name):
    """
    Load one of the generated game data files from the data folder.
    """
    with open(os.path.join(DATA_DIR, name), "r", encoding="utf-8") as file:
        return json.load(file)


ITEMS = load_json("items.json")
AFFIX_NAMES = load_json("affix_names.json")
STAT_TEMPLATES = load_json("stat_templates.json")

# Base name -> slot (helm, ring, charm, ...)
BASE_SLOTS = {base["name"]: base["slot"] for base in ITEMS["bases"]}

# Exact names of uniques, sets and runewords, mapped to (kind, base or None)
NAMED_ITEMS = {}
for unique in ITEMS["uniques"]:
    NAMED_ITEMS[unique["name"]] = ("unique", unique.get("base"))
for set_item in ITEMS["sets"]:
    NAMED_ITEMS[set_item["name"]] = ("set", set_item.get("base"))
for runeword in ITEMS["runewords"]:
    NAMED_ITEMS[runeword["name"]] = ("runeword", None)
for rune in ITEMS["runes"]:
    NAMED_ITEMS[rune] = ("rune", None)
for gem in ITEMS["gems"]:
    NAMED_ITEMS[gem] = ("gem", None)


def all_templates():
    """
    Every stat template the game can print, without duplicates: the templates
    from stat_templates.json (single and grouped versions) plus EXTRA_TEMPLATES.
    The OCR pipeline matches tooltip lines against this list.
    """
    seen = []
    for template in STAT_TEMPLATES:
        for text in (template["pos"], template["grpstrpos"]):
            if text and text not in seen:
                seen.append(text)
    for text in EXTRA_TEMPLATES:
        if text not in seen:
            seen.append(text)
    return seen


# ---------------------------------------------------------------------------
# Stat keys
# ---------------------------------------------------------------------------

RESISTS = ["Fire Resist %+d%%", "Lightning Resist %+d%%", "Cold Resist %+d%%", "Poison Resist %+d%%"]
ALL_RES = "All Resistances %+d"
ATTRIBUTES = ["%+d to Strength", "%+d to Dexterity", "%+d to Vitality", "%+d to Energy"]
ALL_ATTRIBUTES = "%+d to all Attributes"

_TREE_PATTERN = re.compile(r"^%\+d to (.+?) \((\w+) Only\)$")
_CLASS_PATTERN = re.compile(r"^%\+d to (\w+) Skill Levels$")
_ELEM_PATTERN = re.compile(r"^%\+d to (Fire|Cold|Lightning|Poison|Magic) Skills$")


def tree_key(tree_name):
    """
    Key for a skill tree: its name without "Skills"/"Spells", so the class-only
    line "+3 to Cold Skills (Sorceress Only)" and the generic "+3 to Cold Skills"
    both become "tree:COLD".
    """
    name = re.sub(r" (SKILLS|SPELLS)$", "", tree_name.upper().strip())
    return f"tree:{name}"


def first_number(values):
    """
    Return the first numeric value in a list of captured values, or None.
    For two-value affixes ("Adds 3-7 Damage") this is the minimum, which is
    what wishlist comparisons use.
    """
    for value in values:
        match = re.search(r"[+-]?\d+", str(value))
        if match:
            return int(match.group())
    return None


def stat_keys(template, values):
    """
    Turn a matched template and its captured values into a list of
    (stat key, number) pairs.

    Most templates are their own key. A few need special handling:
    - Grouped lines ("All Resistances +12") expand to one pair per stat,
      so they can satisfy a wish for a single resist.
    - Skill lines are keyed by the skill or tree name, since the same template
      ("%+d to %s %s") is used for every skill.
    - Skill trees are keyed by element when there is one ("tree:COLD"), so
      "+3 to Cold Spells (Sorceress Only)" and "+3 to Cold Skills" both satisfy
      a "3 cold sk" wish.
    """
    number = first_number(values)
    texts = [str(v) for v in values if not re.fullmatch(r"[+-]?\d+%?", str(v).strip())]

    if template == ALL_RES:
        return [(key, number) for key in RESISTS]
    if template == ALL_ATTRIBUTES:
        return [(key, number) for key in ATTRIBUTES]

    tree = _TREE_PATTERN.match(template)
    if tree:
        return [(tree_key(tree.group(1)), number)]

    element = _ELEM_PATTERN.match(template)
    if element:
        return [(tree_key(element.group(1)), number)]

    class_skills = _CLASS_PATTERN.match(template)
    if class_skills:
        return [(f"class:{class_skills.group(1).upper()}", number)]

    if template in ("%+d to %s %s", "%+d to %s") and texts:
        return [(f"skill:{normalize_words(texts[0])}", number)]
    if template == "Level %d %s Aura When Equipped" and texts:
        return [(f"aura:{normalize_words(texts[0])}", number)]
    if template == "Level %d %s (%d/%d Charges)" and texts:
        return [(f"charges:{normalize_words(texts[0])}", number)]

    return [(template, number)]


def normalize_words(text):
    """
    Uppercase a skill or item name and drop anything that is not a letter,
    digit or space, so names compare the same however they were typed or read.
    """
    text = re.sub(r"\(.*?\)", " ", text)
    return " ".join(re.sub(r"[^A-Z0-9' ]", " ", text.upper()).split())


def pretty_key(key):
    """
    A short readable label for a stat key, used in the UI.
    """
    for prefix, label in (("tree:", "skill tree"), ("class:", "class skills"),
                          ("skill:", "skill"), ("aura:", "aura"),
                          ("charges:", "charges"), ("text:", "text")):
        if key.startswith(prefix):
            return f"{key[len(prefix):].title()} ({label})"
    return key.replace("%+d", "#").replace("%d", "#").replace("%%", "%")


def describe(key, value):
    """
    Human-readable text for a stat key with a value filled in,
    e.g. ("Fire Resist %+d%%", 30) -> "Fire Resist +30%".
    """
    v = "?" if value is None else value
    signed = v if isinstance(v, str) else f"{v:+d}"
    if key.startswith("tree:") and key.endswith(("AURAS", "CURSES", "WARCRIES", "TRAPS", "MASTERIES",
                                                 "MARTIAL ARTS", "SHADOW DISCIPLINES")):
        return f"{signed} to {key[5:].title()}"
    for prefix, label in (("tree:", "{} Skills"), ("class:", "{} Skill Levels"),
                          ("skill:", "{}"), ("aura:", "Level # {} Aura"),
                          ("charges:", "{} Charges"), ("text:", "\"{}\"")):
        if key.startswith(prefix):
            name = key[len(prefix):].title()
            if prefix == "aura:":
                return label.format(name).replace("#", str(v))
            return f"{signed} to " + label.format(name) if prefix in ("tree:", "class:", "skill:") \
                else f"{v} " + label.format(name)
    text = key.replace("%+d", str(signed), 1).replace("%d", str(v), 1)
    return text.replace("%+d", "#").replace("%d", "#").replace("%%", "%")


# ---------------------------------------------------------------------------
# Maxroll shorthand
# ---------------------------------------------------------------------------

# Shorthand -> template. Keys are lowercase; "%" variants are looked up when the
# number had a percent sign ("60% def" is Enhanced Defense, "92 def" is flat).
ABBREVIATIONS = {
    "str": "%+d to Strength", "strength": "%+d to Strength",
    "dex": "%+d to Dexterity", "dexterity": "%+d to Dexterity",
    "vit": "%+d to Vitality", "vitality": "%+d to Vitality",
    "ene": "%+d to Energy", "energy": "%+d to Energy",
    "all stats": ALL_ATTRIBUTES, "all attributes": ALL_ATTRIBUTES, "attributes": ALL_ATTRIBUTES,
    "life": "%+d to Life", "hp": "%+d to Life",
    "mana": "%+d to Mana",
    "%life": "Increase Maximum Life %d%%", "%hp": "Increase Maximum Life %d%%",
    "%mana": "Increase Maximum Mana %d%%",
    "def": "%+d Defense", "defense": "%+d Defense", "ac": "%+d Defense",
    "%def": "%+d%% Enhanced Defense", "%defense": "%+d%% Enhanced Defense",
    "ed": "%+d%% Enhanced Damage", "%ed": "%+d%% Enhanced Damage",
    "%dmg": "%+d%% Enhanced Damage", "%damage": "%+d%% Enhanced Damage",
    "ar": "%+d to Attack Rating", "%ar": "%d%% Bonus to Attack Rating",
    "max": "%+d to Maximum Damage", "max dmg": "%+d to Maximum Damage", "max damage": "%+d to Maximum Damage",
    "min": "%+d to Minimum Damage", "min dmg": "%+d to Minimum Damage", "min damage": "%+d to Minimum Damage",
    "mf": "%d%% Better Chance of Getting Magic Items", "%mf": "%d%% Better Chance of Getting Magic Items",
    "gold": "%d%% Extra Gold from Monsters", "gf": "%d%% Extra Gold from Monsters",
    "%gold": "%d%% Extra Gold from Monsters", "%gf": "%d%% Extra Gold from Monsters",
    "fr": "Fire Resist %+d%%", "fire res": "Fire Resist %+d%%", "fire resist": "Fire Resist %+d%%",
    "lr": "Lightning Resist %+d%%", "light res": "Lightning Resist %+d%%", "lightning resist": "Lightning Resist %+d%%",
    "cr": "Cold Resist %+d%%", "cold res": "Cold Resist %+d%%", "cold resist": "Cold Resist %+d%%",
    "pr": "Poison Resist %+d%%", "poison res": "Poison Resist %+d%%", "poison resist": "Poison Resist %+d%%",
    "@": ALL_RES, "res": ALL_RES, "all res": ALL_RES, "allres": ALL_RES, "resists": ALL_RES,
    "dr": "Damage Reduced by %d", "%dr": "Physical Damage Received Reduced by %d%%",
    "pdr": "Physical Damage Received Reduced by %d%%", "%pdr": "Physical Damage Received Reduced by %d%%",
    "mdr": "Magic Damage Reduced by %d",
    "fcr": "%+d%% Faster Cast Rate", "%fcr": "%+d%% Faster Cast Rate",
    "fhr": "%+d%% Faster Hit Recovery", "%fhr": "%+d%% Faster Hit Recovery",
    "frw": "%+d%% Faster Run/Walk", "%frw": "%+d%% Faster Run/Walk",
    "ias": "%+d%% Increased Attack Speed", "%ias": "%+d%% Increased Attack Speed",
    "fbr": "%+d%% Faster Block Rate", "%fbr": "%+d%% Faster Block Rate",
    "ll": "%d%% Life stolen per hit", "%ll": "%d%% Life stolen per hit",
    "ml": "%d%% Mana stolen per hit", "%ml": "%d%% Mana stolen per hit",
    "repl": "Replenish Life %+d", "replenish": "Replenish Life %+d", "rep": "Replenish Life %+d",
    "thorns": "Attacker Takes Damage of %d",
    "mana reg": "Regenerate Mana %d%%", "%mana reg": "Regenerate Mana %d%%",
    "mana regen": "Regenerate Mana %d%%", "%mana regen": "Regenerate Mana %d%%",
    "cb": "%+d%% Chance of Crushing Blow", "%cb": "%+d%% Chance of Crushing Blow",
    "ds": "%+d%% Deadly Strike", "%ds": "%+d%% Deadly Strike",
    "ow": "%+d%% Chance of Open Wounds", "%ow": "%+d%% Chance of Open Wounds",
    "skills": "%+d to All Skills", "all skills": "%+d to All Skills", "all": "%+d to All Skills",
    "lah": "%+d Life after each Kill", "life after kill": "%+d Life after each Kill",
    "mae": "%+d to Mana after each Kill", "mana after kill": "%+d to Mana after each Kill",
    "lr radius": "%+d to Light Radius", "light radius": "%+d to Light Radius",
    "os": "Socketed (%d)", "sock": "Socketed (%d)", "sockets": "Socketed (%d)", "soc": "Socketed (%d)",
    "%cold sd": "%+d%% to Cold Skill Damage", "%fire sd": "%+d%% to Fire Skill Damage",
    "%light sd": "%+d%% to Lightning Skill Damage", "%poison sd": "%+d%% to Poison Skill Damage",
    "laek": "%+d Life after each Kill", "lae": "%+d Life after each Kill",
    "maek": "%+d to Mana after each Kill",
    "crit": "%+d%% Deadly Strike", "%crit": "%+d%% Deadly Strike",
    "block": "%d%% Increased Chance of Blocking", "%block": "%d%% Increased Chance of Blocking",
    "dtm": "%+d%% Damage Taken Goes To Mana", "%dtm": "%+d%% Damage Taken Goes To Mana",
    "magic abs": "%+d Magic Absorb", "mabs": "%+d Magic Absorb",
    "fire abs": "%+d Fire Absorb", "cold abs": "%+d Cold Absorb", "light abs": "%+d Lightning Absorb",
    "%fire abs": "Fire Absorb %+d%%", "%cold abs": "Cold Absorb %+d%%", "%light abs": "Lightning Absorb %+d%%",
    "stats": ALL_ATTRIBUTES, "exp": "%+d%% to Experience Gained", "%exp": "%+d%% to Experience Gained",
    "xp": "%+d%% to Experience Gained", "%xp": "%+d%% to Experience Gained",
    "dmg": "Damage %+d", "damage": "Damage %+d",
    "psn pierce": "-%d%% to Enemy Poison Resistance", "%psn pierce": "-%d%% to Enemy Poison Resistance",
    "cold pierce": "-%d%% to Enemy Cold Resistance", "%cold pierce": "-%d%% to Enemy Cold Resistance",
    "fire pierce": "-%d%% to Enemy Fire Resistance", "%fire pierce": "-%d%% to Enemy Fire Resistance",
    "light pierce": "-%d%% to Enemy Lightning Resistance", "%light pierce": "-%d%% to Enemy Lightning Resistance",
    "life/lvl": "%+d to Life", "mana/lvl": "%+d to Mana",
    "-cr": "-%d%% to Enemy Cold Resistance", "-fr": "-%d%% to Enemy Fire Resistance",
    "-lr": "-%d%% to Enemy Lightning Resistance", "-pr": "-%d%% to Enemy Poison Resistance",
}

CLASS_SHORTHAND = {
    "ama": "Amazon", "zon": "Amazon", "amazon": "Amazon",
    "sorc": "Sorceress", "sorceress": "Sorceress",
    "nec": "Necromancer", "necro": "Necromancer", "necromancer": "Necromancer",
    "pal": "Paladin", "pala": "Paladin", "pally": "Paladin", "paladin": "Paladin",
    "barb": "Barbarian", "barbarian": "Barbarian",
    "dru": "Druid", "druid": "Druid",
    "sin": "Assassin", "assa": "Assassin", "assassin": "Assassin",
    "lock": "Warlock", "warlock": "Warlock",
}

# Skill tree shorthand -> tree name (see tree_key)
TREE_SHORTHAND = {
    "fire": "FIRE", "cold": "COLD", "light": "LIGHTNING", "lightning": "LIGHTNING", "ltng": "LIGHTNING",
    "poison": "POISON", "magic": "MAGIC",
    "bow": "BOW AND CROSSBOW", "bow and crossbow": "BOW AND CROSSBOW", "bowazon": "BOW AND CROSSBOW",
    "p&m": "PASSIVE AND MAGIC", "passive": "PASSIVE AND MAGIC", "passive and magic": "PASSIVE AND MAGIC",
    "jav": "JAVELIN AND SPEAR", "java": "JAVELIN AND SPEAR", "javelin": "JAVELIN AND SPEAR",
    "curse": "CURSES", "curses": "CURSES",
    "p&b": "POISON AND BONE", "pnb": "POISON AND BONE", "poison and bone": "POISON AND BONE",
    "summ": "SUMMONING", "summon": "SUMMONING", "summoning": "SUMMONING", "nec summ": "SUMMONING",
    "dru summ": "SUMMONING", "nec summon": "SUMMONING",
    "combat": "COMBAT", "off auras": "OFFENSIVE AURAS", "offensive auras": "OFFENSIVE AURAS",
    "offensive": "OFFENSIVE AURAS", "def auras": "DEFENSIVE AURAS", "defensive auras": "DEFENSIVE AURAS",
    "defensive": "DEFENSIVE AURAS",
    "masteries": "MASTERIES", "warcries": "WARCRIES", "warcry": "WARCRIES", "wc": "WARCRIES",
    "shape": "SHAPE SHIFTING", "shapeshifting": "SHAPE SHIFTING", "shape shifting": "SHAPE SHIFTING",
    "ele": "ELEMENTAL", "elemental": "ELEMENTAL",
    "ma": "MARTIAL ARTS", "martial arts": "MARTIAL ARTS", "martial": "MARTIAL ARTS",
    "shadow": "SHADOW DISCIPLINES", "shadow disc": "SHADOW DISCIPLINES", "shadow disciplines": "SHADOW DISCIPLINES",
    "trap": "TRAPS", "traps": "TRAPS",
    "chaos": "CHAOS", "demon": "DEMON",
}

# What "a/b" or "a/b/c" means for items Maxroll writes that way
SLASH_STATS = {
    "Hellfire Torch": [ALL_ATTRIBUTES, ALL_RES],
    "Annihilus": [ALL_ATTRIBUTES, ALL_RES, "%+d%% to Experience Gained"],
    "Gheed's Fortune": ["%d%% Extra Gold from Monsters", "Reduces all Vendor Prices %d%%",
                        "%d%% Better Chance of Getting Magic Items"],
}

# Words that describe the item rather than a stat; kept as notes, not compared
FLAGS = {"eth", "ethereal", "ebug", "ebugged", "superior", "sup", "perfect", "max", "charges",
         "upped", "unid", "kb", "visio"}


@dataclass
class Want:
    """
    One wanted stat on a wishlist item: its key, the minimum value, and the
    original text it was parsed from (shown in the UI).
    """
    key: str
    value: int | None
    source: str
    loose: bool = False     # True when matched by plain text instead of a known stat


@dataclass
class WishItem:
    """
    One line of a wishlist: what item it is and which stats are wanted.

    kind is "unique", "set", "runeword", "rune", "gem", "magic", "rare" or
    "base" (only the base type is known). slot comes from the base and decides
    which on-screen items get compared against this wish for green/orange.
    """
    line: str
    name: str | None = None        # unique/set/runeword name, or rare/magic name
    base: str | None = None
    kind: str = "base"
    slot: str | None = None
    wants: list = field(default_factory=list)
    flags: list = field(default_factory=list)
    unknown: list = field(default_factory=list)   # pieces that could not be understood

    def to_dict(self):
        """
        Convert to plain data for saving a wishlist to JSON.
        """
        return {"line": self.line, "name": self.name, "base": self.base, "kind": self.kind,
                "slot": self.slot, "flags": self.flags, "unknown": self.unknown,
                "wants": [w.__dict__ for w in self.wants]}

    @staticmethod
    def from_dict(data):
        """
        Rebuild a WishItem from data saved with to_dict.
        """
        item = WishItem(line=data["line"], name=data.get("name"), base=data.get("base"),
                        kind=data.get("kind", "base"), slot=data.get("slot"),
                        flags=data.get("flags", []), unknown=data.get("unknown", []))
        item.wants = [Want(**w) for w in data.get("wants", [])]
        return item


# A stat chunk: a number (optionally signed / percent) followed by words, up to the next number.
# "30@" and "+150 def" are both handled.
_CHUNK = re.compile(r"([+-]?\d+(?:[-/][+-]?\d+)*)\s*(%?)\s*([^\d+-][^\d]*?)?(?=\s*[+-]?\d|$)")


def parse_name(name_text):
    """
    Work out what item a wishlist name describes.

    Tries, in order: an exact unique/set/runeword/rune/gem name (optionally
    followed by its base, e.g. "Harlequin Crest Shako"), then a base type with
    magic or rare affix names around it (e.g. "Fortuitous Ring of Fortune",
    "Chaos Touch Ring"). Returns (name, base, kind).
    """
    text = " ".join(name_text.split())
    lower = text.lower()

    # Longest base name that appears in the text
    base = None
    for candidate in sorted(BASE_SLOTS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(candidate.lower())}\b", lower):
            base = candidate
            break

    # Named items: the whole text, or the text minus its base, is a known name
    trimmed = text
    if base:
        trimmed = re.sub(rf"\s*\b{re.escape(base)}\b\s*", " ", text, flags=re.IGNORECASE).strip()
    for candidate in (text, trimmed):
        match = _lookup_named(candidate)
        if match:
            name, (kind, named_base) = match
            return name, base or named_base, kind

    if not base:
        close = difflib.get_close_matches(text, list(NAMED_ITEMS), n=1, cutoff=0.85)
        if close:
            kind, named_base = NAMED_ITEMS[close[0]]
            return close[0], named_base, kind
        return None, None, "base"

    # Magic or rare: words before/after the base
    before, _, after = re.split(rf"\b({re.escape(base)})\b", text, maxsplit=1, flags=re.IGNORECASE)
    before, after = before.strip(), after.strip()
    if after.lower().startswith("of ") or (before and before in AFFIX_NAMES["magic_prefixes"]):
        return text, base, "magic"
    if before:
        parts = before.split()
        if parts and parts[0] in AFFIX_NAMES["rare_prefixes"]:
            return before, base, "rare"
        return text, base, "magic"
    return None, base, "base"


def _lookup_named(text):
    """
    Exact (case-insensitive) lookup of a unique/set/runeword/rune/gem name.
    """
    for name, info in NAMED_ITEMS.items():
        if name.lower() == text.lower():
            return name, info
    return None


def parse_stat(number, percent, words):
    """
    Turn one Maxroll stat chunk ("60", "%", "def") into a Want, or None.
    Unknown words become a loose text match so random lists still work.
    """
    words = " ".join(words.lower().replace("(", " ").replace(")", " ").split())
    source = f"{number}{percent} {words}".strip()
    value = int(re.match(r"[+-]?\d+", number).group())     # "10-30 dmg" -> 10 (the minimum)
    if not words:
        return None

    # Exact shorthand, trying the percent version first when there was a "%"
    for key in ([("%" + words)] if percent else []) + [words]:
        if key in ABBREVIATIONS:
            template = ABBREVIATIONS[key]
            keys = stat_keys(template, [value])
            return [Want(k, value, source) for k, _ in keys]

    # Class skills: "2 sorc"
    if words in CLASS_SHORTHAND:
        return [Want(f"class:{CLASS_SHORTHAND[words].upper()}", value, source)]

    # Skill trees: "3 cold sk", "3 warcries", "3 p&b", "2 def auras"
    tree_words = re.sub(r" (sk|skill|skills|spells|tree)$", "", words)
    if tree_words in TREE_SHORTHAND and (tree_words != words or tree_words not in ("fire", "cold", "light",
                                                                                   "lightning", "poison", "magic")):
        return [Want(f"tree:{TREE_SHORTHAND[tree_words]}", value, source)]

    # Anything else after a small number is most likely a skill name: "3 blizzard"
    if abs(value) <= 20 and re.fullmatch(r"[a-z' ]+", words):
        return [Want(f"skill:{normalize_words(words)}", value, source, loose=True)]

    text = normalize_words(words)
    if len(text.replace(" ", "")) < 3:
        return None
    return [Want(f"text:{text}", value, source, loose=True)]


def parse_line(line):
    """
    Parse one wishlist line, e.g. "Chaos Touch Ring 20 str 40 life 11 cr".

    The item name is everything before the first number. The rest is read as
    "number [%] words" chunks. Words that describe the item (eth, ebug) are kept
    as flags. Returns a WishItem, with anything not understood in .unknown.
    """
    text = line.strip().lstrip("*-•· ").strip()
    if not text:
        return None

    first_num = re.search(r"(?<![A-Za-z])[+-]?\d", text)
    name_text = text[:first_num.start()] if first_num else text
    rest = text[first_num.start():] if first_num else ""

    # Trailing flag words in the name part ("... Sacred Armor eth")
    name_words = name_text.split()
    flags = []
    class_wants = []
    while name_words and (name_words[-1].lower() in FLAGS or name_words[-1].lower() in CLASS_SHORTHAND):
        word = name_words.pop().lower()
        if word in CLASS_SHORTHAND:
            # "Hellfire Torch Large Charm barb": the torch's class, any value
            class_wants.append(Want(f"class:{CLASS_SHORTHAND[word].upper()}", None, word))
        else:
            flags.insert(0, word)

    name, base, kind = parse_name(" ".join(name_words))
    item = WishItem(line=text, name=name, base=base, kind=kind,
                    slot=BASE_SLOTS.get(base) if base else None, flags=flags)
    if kind in ("rune", "gem"):
        item.slot = kind
    if name is None and base is None:
        item.unknown.append(" ".join(name_words))
    item.wants += class_wants

    for number, percent, words in _CHUNK.findall(rest):
        words = (words or "").strip()
        # "20/20" or "20/20/10" with no words: meaning depends on the item
        if "/" in number and not words:
            slash_stats = SLASH_STATS.get(name)
            values = [int(v) for v in re.findall(r"[+-]?\d+", number)]
            if slash_stats and len(values) <= len(slash_stats):
                for template, value in zip(slash_stats, values):
                    for key, _ in stat_keys(template, [value]):
                        item.wants.append(Want(key, value, f"{number} ({describe(template, value)})"))
            else:
                item.unknown.append(number)
            continue
        # Flags can trail a stat ("2295 def ebug")
        tail_flags = []
        parts = words.split()
        while parts and parts[-1].lower() in FLAGS:
            tail_flags.insert(0, parts.pop().lower())
        item.flags += tail_flags
        wants = parse_stat(number, percent, " ".join(parts))
        if wants:
            item.wants += wants
        elif not tail_flags:
            item.unknown.append(f"{number}{percent}")
    return item


def parse_list(text):
    """
    Parse a pasted list (one item per line) into WishItems.
    """
    items = []
    for line in text.splitlines():
        item = parse_line(line)
        if item:
            items.append(item)
    return items


def make_manual_item(item_text, stats):
    """
    Build a WishItem from the manual editor: an item name/base string and a
    list of (template, value) pairs picked from autocomplete.
    """
    name, base, kind = parse_name(item_text)
    item = WishItem(line=item_text, name=name, base=base, kind=kind,
                    slot=BASE_SLOTS.get(base) if base else None)
    if kind in ("rune", "gem"):
        item.slot = kind
    for template, value in stats:
        for key, _ in stat_keys(template, [value]):
            item.wants.append(Want(key, value, f"{pretty_key(template).replace('#', str(value))}"))
    item.line = item_text + "".join(f" {w.value} [{pretty_key(w.key)}]" for w in item.wants)
    return item


def save_wishlist(items, path):
    """
    Save a wishlist to a JSON file.
    """
    with open(path, "w", encoding="utf-8") as file:
        json.dump([item.to_dict() for item in items], file, indent=2)


def load_wishlist(path):
    """
    Load a wishlist saved with save_wishlist.
    """
    with open(path, "r", encoding="utf-8") as file:
        return [WishItem.from_dict(d) for d in json.load(file)]


# ---------------------------------------------------------------------------
# Comparing scanned tooltips with the wishlist
# ---------------------------------------------------------------------------

@dataclass
class Marker:
    """
    One marker for the UI to draw: where (screenshot pixel box of the line),
    what ("star", "green" or "orange"), and why (shown as a hover tooltip).
    """
    kind: str
    bbox: tuple
    reason: str


def _same_name(a, b):
    """
    Loose name equality for OCR output: compare letters only, allow small errors.
    """
    if not a or not b:
        return False
    a, b = normalize_words(a).replace(" ", ""), normalize_words(b).replace(" ", "")
    return a == b or difflib.SequenceMatcher(None, a, b).ratio() >= 0.85


def tooltip_slot(tooltip):
    """
    Slot of a scanned tooltip, from its base (or its name for runes and gems).
    """
    base = tooltip.get("base")
    if base in BASE_SLOTS:
        return BASE_SLOTS[base]
    name = tooltip.get("name")
    if name in NAMED_ITEMS and NAMED_ITEMS[name][0] in ("rune", "gem"):
        return NAMED_ITEMS[name][0]
    if name in NAMED_ITEMS and NAMED_ITEMS[name][1] in BASE_SLOTS:
        return BASE_SLOTS[NAMED_ITEMS[name][1]]
    return None


def is_wanted_item(tooltip, wish):
    """
    True when a scanned tooltip is the exact item a wishlist line asks for.
    Uniques, sets, runewords, runes and gems match by name. Magic and rare
    items match by name and base. A base-only wish never gets a star.
    """
    if wish.kind in ("unique", "set", "runeword", "rune", "gem"):
        return _same_name(tooltip.get("name"), wish.name)
    if wish.kind in ("magic", "rare"):
        return _same_name(tooltip.get("name"), wish.name) and (
            not wish.base or _same_name(tooltip.get("base"), wish.base))
    return False


def _line_matches_loose(want, affix):
    """
    Loose match for wants that are not a known stat: the wanted words appear in
    the tooltip line (allowing for OCR errors).
    """
    words = want.key.split(":", 1)[1]
    if len(words.replace(" ", "")) < 3:
        return False    # too short to match safely (lists saved by older versions)
    line = normalize_words(affix.get("text", ""))
    if words in line:
        return True
    return difflib.SequenceMatcher(None, words, line).find_longest_match(
        0, len(words), 0, len(line)).size >= max(4, int(len(words) * 0.8))


def compare(tooltips, wishlist):
    """
    Compare scanned tooltips with a wishlist and return the markers to draw.

    For each tooltip:
    - a "star" marker on its name line if it is an item on the wishlist;
    - for each affix, look at the wishlist lines for the same slot (the exact
      item's line if it is wanted). If one of them wants that stat, the affix
      gets "green" when its value is at least the wanted value, else "orange".

    Each tooltip is a dict as returned by the pipeline's scan():
      {"name", "base", "bbox", "name_bbox", "affixes": [{"template", "values", "text", "bbox"}]}
    """
    markers = []
    for tooltip in tooltips:
        slot = tooltip_slot(tooltip)
        exact = [w for w in wishlist if is_wanted_item(tooltip, w)]
        if exact:
            markers.append(Marker("star", tooltip.get("name_bbox") or tooltip["bbox"],
                                  "On your wishlist: " + exact[0].line))
            relevant = exact
        else:
            relevant = [w for w in wishlist if w.slot and w.slot == slot]
        if not relevant:
            continue

        for affix in tooltip.get("affixes", []):
            if not affix.get("template"):
                pairs = []
            else:
                pairs = stat_keys(affix["template"], affix.get("values", []))
            results = []
            for wish in relevant:
                for want in wish.wants:
                    if want.key.startswith("text:") or (want.loose and want.key.startswith("skill:")
                                                        and not any(k == want.key for k, _ in pairs)):
                        if not _line_matches_loose(want, affix):
                            continue
                        have = first_number(affix.get("values", [])) if affix.get("values") \
                            else first_number([affix.get("text", "")])
                    else:
                        have = next((v for k, v in pairs if k == want.key), None)
                        if not any(k == want.key for k, _ in pairs):
                            continue
                    ok = want.value is None or (have is not None and have >= want.value)
                    results.append((ok, f"{want.source} wanted ({wish.line}), have {have}"))
            if results:
                good = any(ok for ok, _ in results)
                markers.append(Marker("green" if good else "orange", affix["bbox"],
                                      "\n".join(reason for _, reason in results)))
    return markers
