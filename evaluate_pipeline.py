"""
Evaluate the full pipeline (detection + OCR + verification + matching) against
the annotated dataset, using the results saved by run_dataset.py.

Usage (from the project root):
    python evaluate_pipeline.py            # test split
    python evaluate_pipeline.py train      # train split

Matching: as in evaluate_detection.py, each annotated tooltip is paired with the
predicted box with the best IoU >= 0.5. Each paired tooltip is then checked for:
- item name and base (compared ignoring case and small OCR differences);
- affixes: every annotated affix that fits a stat template is looked up in the
  prediction. "Found" means the same stat was read; "exact value" means the
  number used for wishlist comparisons is also right.
"""

import json
import os
import sys
from collections import Counter, defaultdict

import matcher
import wishlist as wl
from evaluate_detection import iou

ANNOTATIONS = os.path.join("Dataset", "annotations.json")
PREDICTIONS = os.path.join("Dataset", "predictions", "pipeline_{}.json")
IOU_THRESHOLD = 0.5

# Compiled regexes for reading the annotated (clean) affix text
TEMPLATE_REGEXES = []
for template in wl.all_templates():
    try:
        TEMPLATE_REGEXES.append((template, matcher.template_to_regex(template)))
    except Exception:
        continue
TEMPLATE_REGEXES.sort(key=lambda t: "%s" in t[0])


def annotated_stats(text):
    """
    Stat keys and values of an annotated affix line, or [] if it fits no template.
    """
    for template, regex in TEMPLATE_REGEXES:
        match = regex.match(text)
        if match:
            return wl.stat_keys(template, list(match.groups()))
    return []


def predicted_stats(tooltip):
    """
    All (stat key, value) pairs read from a predicted tooltip.
    """
    pairs = []
    for affix in tooltip["affixes"]:
        if affix["template"]:
            pairs += wl.stat_keys(affix["template"], affix["values"])
    return pairs


def percent(part, whole):
    """
    "part/whole (xx.x%)" for printing.
    """
    return f"{part}/{whole} ({100 * part / whole:.1f}%)" if whole else f"{part}/0 (-)"


def main(split="test"):
    with open(ANNOTATIONS, "r", encoding="utf-8") as file:
        annotations = {s["image"]: s for s in json.load(file)}
    with open(PREDICTIONS.format(split), "r", encoding="utf-8") as file:
        predictions = json.load(file)

    count = Counter()
    by_rarity = defaultdict(Counter)
    failures = []

    for image, result in predictions.items():
        truth = annotations[image]["tooltips"]
        kept = [t for t in result["tooltips"] if not t.get("rejected")]
        rejected = [t for t in result["tooltips"] if t.get("rejected")]
        count["images"] += 1
        count["seconds"] += result["seconds"]
        if not truth:
            count["negative images"] += 1
            count["negative detections"] += len(result["tooltips"])
            count["negative kept"] += len(kept)

        # Pair annotated tooltips with predictions (kept or rejected) by IoU
        used = set()
        pairs = []
        for gt in truth:
            best, best_iou = None, IOU_THRESHOLD
            for index, tooltip in enumerate(result["tooltips"]):
                if index in used:
                    continue
                overlap = iou(gt["bbox"], tooltip["bbox"])
                if overlap >= best_iou:
                    best, best_iou = index, overlap
            if best is not None:
                used.add(best)
            pairs.append((gt, None if best is None else result["tooltips"][best]))

        # Detections that don't match any annotation
        for index, tooltip in enumerate(result["tooltips"]):
            if index not in used:
                count["junk detections"] += 1
                count["junk kept"] += not tooltip.get("rejected")

        for gt, tooltip in pairs:
            rarity = gt.get("rarity") or "?"
            count["tooltips"] += 1
            by_rarity[rarity]["tooltips"] += 1
            if tooltip is None:
                count["missed by detection"] += 1
                failures.append((image, gt["name"], "missed by detection"))
                continue
            count["detected"] += 1
            if tooltip.get("rejected"):
                count["wrongly rejected"] += 1
                failures.append((image, gt["name"], "detected but rejected by verification"))
                continue
            count["kept"] += 1
            by_rarity[rarity]["kept"] += 1

            # Item name and base
            if wl._same_name(tooltip["name"], gt["name"]):
                count["name correct"] += 1
                by_rarity[rarity]["name correct"] += 1
            else:
                failures.append((image, gt["name"], f"name read as {tooltip['name']!r}"))
            if gt.get("base"):
                count["with base"] += 1
                count["base correct"] += wl._same_name(tooltip["base"], gt["base"])

            # Affixes (set bonuses are annotated separately but appear in the tooltip too)
            wanted = list(gt["affixes"])
            if gt.get("set"):
                wanted += gt["set"].get("set_bonuses", [])
            read = predicted_stats(tooltip)
            read_keys = {key for key, _ in read}
            for text in wanted:
                count["affixes"] += 1
                stats = annotated_stats(text)
                if not stats:
                    count["affixes without template"] += 1
                    continue
                count["affixes scored"] += 1
                by_rarity[rarity]["affixes scored"] += 1
                if all(key in read_keys for key, _ in stats):
                    count["affix found"] += 1
                    by_rarity[rarity]["affix found"] += 1
                    if all((key, value) in read for key, value in stats):
                        count["affix value exact"] += 1
                        by_rarity[rarity]["affix value exact"] += 1

            # How many matched affix lines were not annotated affixes (false matches)
            truth_keys = {key for text in wanted for key, _ in annotated_stats(text)}
            for line in gt.get("base_lines", []):
                truth_keys |= {key for key, _ in annotated_stats(line)}
            for affix in tooltip["affixes"]:
                if affix["template"]:
                    count["affix lines matched"] += 1
                    keys = {key for key, _ in wl.stat_keys(affix["template"], affix["values"])}
                    count["affix lines matched correctly"] += bool(keys & truth_keys)

    c = count
    print(f"\n=== {split.upper()} SPLIT: {c['images']} screenshots, {c['tooltips']} annotated tooltips ===\n")
    print("Detection and verification")
    print(f"  Tooltips detected (IoU >= 0.5):        {percent(c['detected'], c['tooltips'])}")
    print(f"  Tooltips kept after verification:      {percent(c['kept'], c['tooltips'])}")
    print(f"  Real tooltips wrongly rejected:        {c['wrongly rejected']}")
    print(f"  Junk detections removed:               {percent(c['junk detections'] - c['junk kept'], c['junk detections'])}")
    print(f"  Junk kept on negative screenshots:     {c['negative kept']} (of {c['negative detections']} detections on {c['negative images']} images)")
    kept_total = c['kept'] + c['junk kept']
    print(f"  Precision before / after verification: "
          f"{100 * c['detected'] / max(1, c['detected'] + c['junk detections']):.1f}% / "
          f"{100 * c['kept'] / max(1, kept_total):.1f}%")
    print("\nItem identification (kept tooltips)")
    print(f"  Name correct:                          {percent(c['name correct'], c['kept'])}")
    print(f"  Base correct:                          {percent(c['base correct'], c['with base'])}")
    print("\nAffixes (kept tooltips)")
    print(f"  Annotated affixes scored:              {c['affixes scored']} (of {c['affixes']}; {c['affixes without template']} fit no template)")
    print(f"  Stat found:                            {percent(c['affix found'], c['affixes scored'])}")
    print(f"  Stat found with exact value:           {percent(c['affix value exact'], c['affixes scored'])}")
    print(f"  Matched lines that are real stats:     {percent(c['affix lines matched correctly'], c['affix lines matched'])}")
    print("\nSpeed")
    print(f"  Average per screenshot:                {c['seconds'] / max(1, c['images']):.2f} s")

    print("\nBy rarity (kept / name correct / stat found / exact value)")
    for rarity, r in sorted(by_rarity.items()):
        print(f"  {rarity:9} {r['kept']:3}/{r['tooltips']:<3}  names {percent(r['name correct'], r['kept']):18}"
              f" stats {percent(r['affix found'], r['affixes scored']):18} exact {percent(r['affix value exact'], r['affixes scored'])}")

    print("\nFailures")
    for image, name, reason in failures:
        print(f"  {image}: {name} -> {reason}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "test")
