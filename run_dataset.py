"""
Run the full pipeline on every screenshot of the dataset and save the results
for evaluation (evaluate_pipeline.py).

Usage:
    python run_dataset.py            # both splits
    python run_dataset.py test       # one split only

Results are written to Dataset/predictions/pipeline_<split>.json after every
image, so an interrupted run keeps what it already did and resumes from there.
"""

import json
import os
import sys
import time

import cv2
import torch

import pipeline

ANNOTATIONS = os.path.join("Dataset", "annotations.json")
IMAGE_DIR = "Dataset"
OUTPUT_DIR = os.path.join("Dataset", "predictions")
CPU_THREADS = 4     # leave some CPU for the rest of the computer while OCR runs


def to_plain(value):
    """
    Convert numpy numbers and tuples to plain Python types so they can be saved as JSON.
    """
    if isinstance(value, dict):
        return {k: to_plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [to_plain(v) for v in value]
    if hasattr(value, "item"):
        return value.item()
    return value


def main(split="all"):
    torch.set_num_threads(CPU_THREADS)
    with open(ANNOTATIONS, "r", encoding="utf-8") as file:
        data = json.load(file)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    out_path = os.path.join(OUTPUT_DIR, f"pipeline_{split}.json")
    results = {}
    if os.path.exists(out_path):
        with open(out_path, "r", encoding="utf-8") as file:
            results = json.load(file)

    reader = pipeline.make_reader()
    todo = [s for s in data if (split == "all" or s["split"] == split) and s["image"] not in results]
    for count, screenshot in enumerate(todo, 1):
        print(f"[{count}/{len(todo)}] {screenshot['image']}", flush=True)
        img = cv2.imread(os.path.join(IMAGE_DIR, screenshot["image"]))

        start = time.perf_counter()
        tooltips = pipeline.scan(img, reader, debug=True, keep_rejected=True)
        seconds = time.perf_counter() - start

        results[screenshot["image"]] = {"split": screenshot["split"], "seconds": seconds,
                                        "tooltips": to_plain(tooltips)}

        # Save after every image so an interrupted run loses nothing
        with open(out_path, "w", encoding="utf-8") as file:
            json.dump(results, file, indent=1)

    print(f"Done. Results in {out_path}")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "all")
