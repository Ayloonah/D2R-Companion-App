"""
Tooltip verification and reading for D2R screenshots.

Takes the boxes found by detect.py and, for each one: crops it, preprocesses it
for OCR, reads the text with EasyOCR, groups the text into lines, cleans up
common OCR mistakes, then matches the lines against the game's own data (item
names, bases and stat templates). Boxes where nothing matches the game data are
discarded, which removes detections that are not item tooltips.

Usage:
    from verification import make_reader, read_tooltips
    reader = make_reader()
    tooltips = read_tooltips(img, boxes, reader)

Each tooltip is a dict:
    {"name", "base", "bbox", "name_bbox",
     "affixes": [{"template", "values", "text", "bbox"}, ...],
     "debug": {...}}
All boxes are (xmin, ymin, xmax, ymax) in the original screenshot's pixels.
"""

import difflib
import re
import string

import cv2
import easyocr as ocr
import numpy as np

import detect
import matcher
import wishlist as wl

# Cropping
OCR_PADDING = 200               # extra pixels on each side of the box (at WORK_WIDTH), since boxes can be too narrow

# Preprocessing
UPSCALE_FACTOR = 2.0            # upscale small crops so letters have more pixels
UPSCALE_MAX_HEIGHT = 400        # crops taller than this are not upscaled (text is big enough, and OCR gets slow)

# OCR
ALLOWED_CHARS = string.ascii_letters + string.digits + " +-%:'(),./"
WIDTH_THS = 0.7                 # EasyOCR joins words closer than this (x line height) into one box
SEGMENT_GAP = 1.5               # a gap wider than this (x line height) splits a line into separate pieces

# Matching
FUZZY_CUTOFF = 0.8              # minimum similarity for a fuzzy match to a template or name
RARE_WORD_CUTOFF = 0.6          # minimum similarity when snapping a rare name word to the affix list
MIN_AFFIXES_FOR_TOOLTIP = 2     # a box with no item name/base needs this many matched affixes to be kept
QUALITY_WORDS = r"^(SUPERIOR|LOW QUALITY|CRACKED|CRUDE|DAMAGED) "


def make_reader():
    """
    Load EasyOCR's English models once. This takes a few seconds, so the reader
    should be created once and passed to every call.
    """
    return ocr.Reader(["en"])


# ---------------------------------------------------------------------------
# Reading the text
# ---------------------------------------------------------------------------

def preprocess(crop):
    """
    Prepare a tooltip crop for OCR: keep the brightest channel (so every text
    color stays bright), upscale small crops, then apply Otsu thresholding.
    Returns (mask, scale) where scale is the upscale factor used.
    """

    # Keep only the brightest pixel value in RGB channels to convert to 1 channel
    v_channel = np.max(crop, axis=2)

    # Upscale small crops only; big ones are readable as they are and slow to OCR
    scale = UPSCALE_FACTOR if crop.shape[0] < UPSCALE_MAX_HEIGHT else 1.0
    if scale != 1.0:
        v_channel = cv2.resize(v_channel, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)

    # Otsu picks the threshold that best separates text from background for this crop
    _, mask = cv2.threshold(v_channel, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    return mask, scale


def read_text(img, box, reader, others=()):
    """
    Read the text inside one detected box. The crop is padded sideways, but never
    into another detected box on the same rows (side-by-side tooltips), given in
    others.
    Returns EasyOCR results with their boxes converted to screenshot coordinates,
    and the upscale factor that was used.
    """
    xmin, ymin, xmax, ymax = box

    # Crop the box, with horizontal padding scaled to the screenshot's resolution
    padding = OCR_PADDING * img.shape[1] / detect.WORK_WIDTH
    crop_left = max(0, int(xmin - padding))
    crop_right = min(int(xmax + padding), img.shape[1])
    for other in others:
        if other[1] < ymax and other[3] > ymin:            # shares some rows with this box
            if other[2] <= xmin:
                crop_left = max(crop_left, int(other[2]))   # neighbor on the left
            elif other[0] >= xmax:
                crop_right = min(crop_right, int(other[0]))  # neighbor on the right
    crop = img[int(ymin):int(ymax), crop_left:crop_right]
    if crop.size == 0:
        return [], 1.0

    mask, scale = preprocess(crop)
    results = reader.readtext(mask, width_ths=WIDTH_THS, allowlist=ALLOWED_CHARS)

    # Update the box values to be in screenshot coordinates
    for result in results:
        for coords in result[0]:
            coords[0] = round((coords[0] / scale) + crop_left)
            coords[1] = round((coords[1] / scale) + ymin)

    return results, scale


def make_lines(results, box):
    """
    Groups text that belongs together.
    Returns a list of (text, left, top, right, bottom), one per line, top to bottom.

    The crop is padded, so it can contain text from a window or tooltip next to
    this one (e.g. two tooltips side by side when comparing items). Each line is
    split wherever there is a wide gap, and only the piece that overlaps the
    detected box the most is kept.
    """

    lines = []
    for result in results:
        tl, tr, br, bl = result[0]

        # Calculate the center point of a line
        half_line = ((bl[1] - tl[1]) / 2)
        line_center = tl[1] + half_line

        # If two lines have centers within half a line height of each other, group them
        for line in lines:
            last = line[-1]
            ltl, ltr, lbr, lbl = last[0]
            last_center = ltl[1] + ((lbl[1] - ltl[1]) / 2)
            if abs(line_center - last_center) < half_line:
                line.append(result)
                break
        # Otherwise, start a new group
        else:
            lines.append([result])

    # Sort the lines by their y values
    lines.sort(key=lambda line: line[0][0][0][1])

    # Merge a line's text into a single string and update its coordinates
    box_left, box_right = box[0], box[2]
    merged_lines = []
    for line in lines:

        line.sort(key=lambda fragment: fragment[0][0][0])
        height = max(piece[0][3][1] - piece[0][0][1] for piece in line)

        # Split the line into pieces wherever the gap between fragments is wide
        pieces = [[line[0]]]
        for fragment in line[1:]:
            gap = fragment[0][0][0] - pieces[-1][-1][0][1][0]
            if gap > SEGMENT_GAP * height:
                pieces.append([fragment])
            else:
                pieces[-1].append(fragment)

        # Keep the piece that overlaps the detected box the most
        def overlap(piece):
            return min(piece[-1][0][1][0], box_right) - max(piece[0][0][0][0], box_left)
        piece = max(pieces, key=overlap)
        if overlap(piece) <= 0:
            continue

        merged_text = " ".join(fragment[1] for fragment in piece)
        left = piece[0][0][0][0]
        right = piece[-1][0][1][0]
        top = min(fragment[0][0][1] for fragment in piece)
        bottom = max(fragment[0][3][1] for fragment in piece)

        merged_lines.append((merged_text, left, top, right, bottom))

    return merged_lines


def clean_lines(lines):
    """
    Uppercases the lines, removes extra spaces, and fixes incorrect characters.
    Returns the cleaned lines, keeping each line's box.
    """

    # Clean each line of text one at a time
    cleaned_lines = []
    for line in lines:

        # Uppercase the line
        clean_line = line[0].upper()

        # Fix characters EasyOCR misreads as 1 when they sit in a number
        clean_line = re.sub(r"(?<=[+\-])\s*[I/(|]\s*(?=[\d%\s])", "1", clean_line)  # "+I0", "+ I 5", "+ /5"
        clean_line = re.sub(r"(?<=\d)I(?=[\d%])", "1", clean_line)                   # "2I%" -> "21%"
        clean_line = re.sub(r"(?<![A-Z0-9])[I|](?=\d)", "1", clean_line)              # "I0 %" -> "10 %"
        clean_line = re.sub(r"(?<= )[I(/|]$", "1", clean_line)                        # "...BY I" at the end
        clean_line = re.sub(r"(?<= )[I|](?= \d)", "1", clean_line)                    # "BY I 5" -> "BY 1 5"

        # Fix O and 0 mixed up between words and numbers
        clean_line = re.sub(r"(?<=[\d+])O(?=[\d%])", "0", clean_line)   # "1O%" -> "10%"
        clean_line = re.sub(r"(?<![\d+])0(?=[A-Z])", "O", clean_line)   # "0F" -> "OF"
        clean_line = re.sub(r"(?<=[A-Z])0(?![\d%])", "O", clean_line)   # "T0" -> "TO"

        # Join numbers split by spaces, and tidy spaces around + and %
        clean_line = re.sub(r"(?<=\d)\s+(?=\d)", "", clean_line)   # "86 3" -> "863"
        clean_line = re.sub(r"(?<=\d)\s+%", "%", clean_line)       # "15 %" -> "15%"
        clean_line = re.sub(r"\+\s+(?=\d)", "+", clean_line)       # "+ 6" -> "+6"

        # Collapse leftover runs of spaces
        clean_line = re.sub(r"\s+", " ", clean_line).strip()

        # Keep the line's box with its cleaned text
        cleaned_lines.append((clean_line, line[1], line[2], line[3], line[4]))

    return cleaned_lines


# ---------------------------------------------------------------------------
# Matching against the game data
# ---------------------------------------------------------------------------

def template_skeleton(template):
    """
    Uppercase a stat template and replace its placeholders with "#" (numbers) or
    "@" (text), so it can be compared with an OCR line whose numbers are "#".
    """
    skeleton = template.upper().replace("%+D", "#").replace("%D", "#").replace("%S", "@")
    skeleton = re.sub(r"%\d", "@", skeleton)
    return skeleton.replace("%%", "%")


def line_skeleton(text):
    """
    Replace every number in an OCR line with "#".
    """
    return re.sub(r"[+-]?\d+", "#", text)


def build_templates():
    """
    Prepare every stat template once: (template, exact regex, skeleton).
    Templates with text placeholders (%s, e.g. skill names) go last, so a
    specific template like "%+d to Strength" wins over "%+d to %s".
    """
    templates = []
    for template in wl.all_templates():
        try:
            regex = matcher.template_to_regex(template)
            # Same template with every O written as E, to match lines where the game
            # font's O was read as E ("+1 TE IRON SKIN")
            regex_e = matcher.template_to_regex(template.replace("o", "e").replace("O", "E"))
            # ... and with spaces removed, for lines where OCR split words
            regex_tight = matcher.template_to_regex(template.replace("o", "e").replace("O", "E").replace(" ", ""))
            templates.append((template, regex, regex_e, template_skeleton(template), regex_tight))
        except re.error:
            continue
    templates.sort(key=lambda t: "@" in t[3])
    # Each entry: (template, regex, regex with O as E, skeleton, regex with O as E and no spaces)
    return templates


TEMPLATES = build_templates()
NAMES = list(wl.NAMED_ITEMS)                      # uniques, sets, runewords, runes, gems
NAMES_UPPER = [name.upper() for name in NAMES]
BASES = list(wl.BASE_SLOTS)
BASES_UPPER = [base.upper() for base in BASES]
BASES_BY_LENGTH = sorted(zip(BASES, BASES_UPPER), key=lambda b: -len(b[0]))
RARE_PREFIXES = [p.upper() for p in wl.AFFIX_NAMES["rare_prefixes"]]
RARE_SUFFIXES = [s.upper() for s in wl.AFFIX_NAMES["rare_suffixes"]]


def fuzzy_affix(text):
    """
    Fuzzy match: compare the line's skeleton with every template skeleton (both
    with O written as E, the font's most common misread). Templates with text
    placeholders can't be compared this way and are skipped.
    Returns (template, score) for the closest template.
    """
    skeleton = line_skeleton(text).replace("O", "E")
    best, best_score = None, 0.0
    for template, _, _, template_skel, _ in TEMPLATES:
        if "@" in template_skel:
            continue
        score = difflib.SequenceMatcher(None, skeleton, template_skel.replace("O", "E")).ratio()
        if score > best_score:
            best, best_score = template, score
    return best, best_score


def match_affix(text):
    """
    Match one cleaned line to a stat template.
    Returns (template, values, score), or (None, [], best score) when nothing is
    close enough.
    """

    # 1. Exact: the line fits a template's regex
    exact = None
    for template, regex, _, _, _ in TEMPLATES:
        match = regex.match(text)
        if match:
            exact = (template, list(match.groups()))
            break

    # 2. Exact, ignoring O/E mix-ups. This is the only way to match templates with
    #    text in them (skill names). The values are taken from the original line,
    #    since O -> E keeps every position.
    if not exact:
        text_e = text.replace("O", "E")
        for template, _, regex_e, _, _ in TEMPLATES:
            match = regex_e.match(text_e)
            if match:
                spans = (match.span(g) for g in range(1, len(match.groups()) + 1))
                exact = (template, [text[start:end] for start, end in spans])
                break

    # 2b. Exact, ignoring spaces too ("ON STRIKIN G"), for long proc/skill lines
    if not exact:
        squashed = text.replace("O", "E").replace(" ", "")
        for template, _, _, _, regex_tight in TEMPLATES:
            match = regex_tight.match(squashed)
            if match:
                exact = (template, list(match.groups()))
                break

    # Text templates ("%+d to %s" = a skill) accept any words, so a garbled stat
    # line like "+84 TE IANA" would become a skill called "IANA". Prefer a
    # close fuzzy match to a real stat when there is one.
    if exact and "%s" in exact[0] and "ONLY)" not in text:
        fuzzy, score = fuzzy_affix(text)
        if fuzzy and score >= FUZZY_CUTOFF:
            return fuzzy, re.findall(r"[+-]?\d+", text), score
    if exact:
        return exact[0], exact[1], 1.0

    # 3. Fuzzy
    best, best_score = fuzzy_affix(text)
    if best and best_score >= FUZZY_CUTOFF:
        return best, re.findall(r"[+-]?\d+", text), best_score

    return None, [], best_score


def canonical(text):
    """
    Squash the OCR mistakes that letter-for-letter comparisons trip on: spaces
    inside words ("SLIPPE RS"), and the game font's O (drawn with a cross) being
    read as E or 0. Both sides of a comparison go through this, so "LERE" and
    "LORE" become the same string.
    """
    text = re.sub(r"[^A-Z0-9']", "", text.upper())
    return text.replace("0", "O").replace("O", "E")


def closest(text, pool_canonical, pool):
    """
    Closest name in a pool (uniques, bases, ...) to an OCR line, or None.
    """
    match = difflib.get_close_matches(canonical(text), pool_canonical, n=1, cutoff=FUZZY_CUTOFF)
    return pool[pool_canonical.index(match[0])] if match else None


def name_inside(text):
    """
    A unique/set/runeword name that appears whole inside a longer line, for
    name lines that picked up text from a neighboring window ("LT PEACE NTERY").
    """
    if re.search(r"\d", text):
        return None     # stat panels ("STRENGTH 200") are not item names
    words = canonical(text)
    for name, name_canonical in NAMES_BY_LENGTH:
        if wl.NAMED_ITEMS[name][0] in ("rune", "gem"):
            continue
        if len(name_canonical) >= 4 and name_canonical in words and len(words) >= len(name_canonical) + 3:
            return name
    return None


NAMES_CANONICAL = [canonical(name) for name in NAMES]
BASES_CANONICAL = [canonical(base) for base in BASES]
NAMES_BY_LENGTH = sorted(zip(NAMES, NAMES_CANONICAL), key=lambda n: -len(n[1]))
RARE_PREFIXES_CANONICAL = [canonical(p) for p in RARE_PREFIXES]
RARE_SUFFIXES_CANONICAL = [canonical(s) for s in RARE_SUFFIXES]


def fix_rare_name(text):
    """
    Rare names are always "Prefix Suffix" from a fixed list, so snap each word
    to the closest one ("BLEED EYE" -> "Blood Eye").
    """
    words = text.split()
    if len(words) == 2:
        prefix = difflib.get_close_matches(canonical(words[0]), RARE_PREFIXES_CANONICAL, n=1, cutoff=RARE_WORD_CUTOFF)
        suffix = difflib.get_close_matches(canonical(words[1]), RARE_SUFFIXES_CANONICAL, n=1, cutoff=RARE_WORD_CUTOFF)
        if prefix and suffix:
            prefix = RARE_PREFIXES[RARE_PREFIXES_CANONICAL.index(prefix[0])]
            suffix = RARE_SUFFIXES[RARE_SUFFIXES_CANONICAL.index(suffix[0])]
            return f"{prefix} {suffix}".title()
    return text.title()


def identify_item(lines):
    """
    Work out the item name and base from the first lines of a tooltip.

    Tooltip layouts:
      unique / set / rare / runeword:  name line, then base line
      magic:                           one line with the base inside the name
      normal / rune / gem:             one line with the base (or rune/gem) name

    Returns (name, base, first_line_index, number_of_name_lines), or
    (None, None, 0, 0) when nothing matched. The first lines of a crop can be
    junk (e.g. a shop's "Sell value" line), so the first three lines are tried.
    """
    texts = [line[0] for line in lines]
    for i, text in enumerate(texts[:3]):
        next_base = None
        if i + 1 < len(texts):
            next_base = closest(re.sub(QUALITY_WORDS, "", texts[i + 1]), BASES_CANONICAL, BASES)

        # Known unique / set / runeword / rune / gem name
        name = closest(text, NAMES_CANONICAL, NAMES)
        if name:
            return name, next_base, i, 2 if next_base else 1

        # A short line followed by a base line: rare (or a unique/set read badly)
        if next_base and 1 <= len(text.split()) <= 4 and not re.search(r"\d", text):
            return fix_rare_name(text), next_base, i, 2


        # A base on its own: normal item
        base = closest(re.sub(QUALITY_WORDS, "", text), BASES_CANONICAL, BASES)
        if base:
            return base, base, i, 1

        # A base inside a longer line: magic item
        for base, base_upper in BASES_BY_LENGTH:
            if len(base_upper) >= 4 and len(text) > len(base_upper) + 2 \
                    and re.search(rf"\b{re.escape(base_upper)}\b", text):
                return text.title(), base, i, 1

    # Last resort: a known name with extra text around it from a neighboring window
    for i, text in enumerate(texts[:3]):
        name = name_inside(text)
        if name:
            next_base = None
            if i + 1 < len(texts):
                next_base = closest(re.sub(QUALITY_WORDS, "", texts[i + 1]), BASES_CANONICAL, BASES)
            return name, next_base, i, 2 if next_base else 1

    return None, None, 0, 0


def parse_tooltip(box, lines):
    """
    Turn one tooltip's cleaned lines into a tooltip dict (see module docstring).
    """
    name, base, first, count = identify_item(lines)
    name_bbox = tuple(lines[first][1:]) if lines and count else tuple(int(v) for v in box)

    affixes = []
    for text, left, top, right, bottom in lines[first + count:]:
        template, values, _ = match_affix(text)
        affixes.append({"template": template, "values": values, "text": text,
                        "bbox": (left, top, right, bottom)})

    return {"name": name, "base": base, "bbox": tuple(int(v) for v in box),
            "name_bbox": name_bbox, "affixes": affixes}


def is_real_tooltip(tooltip):
    """
    Verification: keep a box only if something in it matched the game data,
    either an item name/base or enough stat lines.
    """
    if tooltip["name"] or tooltip["base"]:
        return True
    matched = sum(1 for affix in tooltip["affixes"] if affix["template"])
    return matched >= MIN_AFFIXES_FOR_TOOLTIP


def read_tooltips(img, boxes, reader, debug=False, keep_rejected=False):
    """
    Read and verify every detected box in a BGR screenshot.

    Returns the list of tooltip dicts that passed verification. With debug=True,
    each dict has a "debug" entry with the raw and cleaned OCR lines. With
    keep_rejected=True, rejected boxes are returned too, marked "rejected": True
    (used for evaluation).
    """
    tooltips = []
    for box in boxes:
        others = [b for b in boxes if b is not box]
        results, scale = read_text(img, box, reader, others)
        raw_lines = make_lines(results, box)
        lines = clean_lines(raw_lines)
        tooltip = parse_tooltip(box, lines)
        real = is_real_tooltip(tooltip)

        if debug:
            tooltip["debug"] = {"upscale": scale,
                                "raw OCR lines": [line[0] for line in raw_lines],
                                "cleaned lines": [line[0] for line in lines]}
        if real or keep_rejected:
            tooltip["rejected"] = not real
            tooltips.append(tooltip)

    return tooltips
