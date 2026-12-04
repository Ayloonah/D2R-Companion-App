# Diablo II: Resurrected Companion – Item Tooltip Recognition

CAP 5415 Computer Vision term project, Fall 2026 (Judhy Germain Bouchard).

Diablo II: Resurrected players constantly compare equipment tooltips against their desired builds to decide whether to keep or discard items. This app takes a game screenshot, detects the item tooltips in it, reads them with OCR, and marks what matches the player's wishlist:

- ★ next to the item name if it is an exact item the player wants
- green dot next to an affix that meets the player's minimum value
- orange dot next to a wanted affix that is below it

The full write-up is in the report (`Judhy_Germain-Bouchard_Report.pdf`).

## Requirements

- Windows 10/11 (the app should also work on macOS/Linux with the manual setup below)
- Python 3.10 or newer (developed on Python 3.14)
- About 2 GB of free disk space for the packages (PyTorch is installed by EasyOCR)
- Internet access on the first scan: EasyOCR downloads its text models (about 100 MB) once
- A GPU is optional. With an NVIDIA GPU a scan takes under a second; on CPU it takes a few seconds.

Libraries used: OpenCV (`opencv-python`), NumPy, EasyOCR (with PyTorch), and PySide6. They are listed in `requirements.txt`.

## Running the app

### Quick start (Windows)

Double-click `run_app.bat`. The first time, it creates a virtual environment in `.venv` and installs the packages, which takes a few minutes. After that it launches the app directly.

### Manual setup

From the project folder:

```
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python app.py
```

To use an NVIDIA GPU, install the CUDA build of PyTorch from https://pytorch.org before installing the requirements. EasyOCR uses the GPU automatically when one is available.

### Using the app

1. **WISHLIST tab.** A sample list from the `wishlists` folder is loaded at startup. You can:
   - **PASTE FROM MAXROLL:** paste an item list in the usual Maxroll format, one item per line, e.g. `Nagelring Ring 75 ar 30 mf` or `Goldwrap Heavy Belt 60% def 80% gold`, then replace or add to the wishlist.
   - **MANUAL:** pick an item and/or affixes with autocompletion and set a minimum value for each.
   - **LISTS:** load one of the sample lists in `wishlists/`, or save your own as JSON.
2. **SCAN tab.** Load a screenshot with **OPEN SCREENSHOT**, drag and drop an image onto the window, or paste one with **Ctrl+V**. OCR runs in the background, and the markers appear on the screenshot when it is done.
3. **DEBUG** (checkbox, top right) opens a side panel with each tooltip's parsed name, base and affixes, the stat each line was matched to, and the raw OCR output.

A good first test: load `wishlists/sample_gf_barb.txt` and scan a screenshot with a Goldwrap belt, or load `sample_mf_sorc.txt` and scan `Dataset/0004_set_chest_equipped.png`.

The app was built for 16:9 screenshots (any resolution, as they are resized to 1920×1080) taken with the in-game settings listed in the report, notably with large font mode off.

## Dataset

The dataset is shared separately: https://github.com/Ayloonah/D2R-Companion-App/tree/main/Dataset

Download it from GitHub (for example with "Download ZIP" on the repository page, or by cloning it). It contains 160 screenshots (108 train, 52 test, including 16 without any tooltip) and `annotations.json` with the ground truth for every image (tooltip bounding boxes, rarity, name, base, affixes, and more; the format is described in `notes.md`). To reproduce the results, extract it so that the screenshots and `annotations.json` are in a `Dataset` folder in the project root.

## Reproducing the results

Run from the project root:

```
python evaluate_detection.py train      # detection only (train / test / all)
python evaluate_detection.py test

python run_dataset.py test              # full pipeline on a split (or no argument for both)
python run_dataset.py train
python evaluate_pipeline.py test        # scores the saved results
python evaluate_pipeline.py train
```

`run_dataset.py` saves its results to `Dataset/predictions/pipeline_<split>.json` after every image and resumes from that file if interrupted, so delete the file first for a fresh run. The results used in the report are included in `Dataset/predictions/`.

## Project structure

| File | Description |
|---|---|
| `app.py` | PySide6 desktop UI (scan, wishlist and about tabs, debug panel) |
| `pipeline.py` | Runs detection and verification on one screenshot |
| `detect.py` | Tooltip detection (max-channel threshold, closing, line grouping, merging, region growing) |
| `verification.py` | OCR preprocessing, EasyOCR reading, line cleanup, affix and item name matching, tooltip verification |
| `matcher.py` | Converts the game's stat templates into regular expressions |
| `wishlist.py` | Wishlist model, Maxroll list parser and marker logic |
| `evaluate_detection.py` | Detection evaluation (precision, recall, F1, mean IoU) |
| `run_dataset.py`, `evaluate_pipeline.py` | Full pipeline run and evaluation on the dataset |
| `dataset_detection.py`, `dataset_verification.py` | Development scripts used for the detection and OCR experiments |
| `build.py` | Converts the game files into the JSON files in `data/` (needs a local game installation, see below) |
| `data/` | Generated game data: item names and bases, affix names, stat templates |
| `wishlists/` | Sample build wishlists |
| `notes.md` | Development notes for every step of the project |

## Game data

The item names, affixes and stat templates were extracted from a local Diablo II: Resurrected installation with CascView and converted with `build.py`. The original game files belong to Blizzard and are not included; only the generated JSON files in `data/` are (also available at https://github.com/Ayloonah/D2R-Companion-App/tree/main/data). Those are all the app needs.

## Known limitations

- Miscellaneous items (potions, tomes, scrolls, essences) are not in the game data, so their tooltips are rejected.
- Long proc lines (e.g. "% chance to cast level X ... when struck") are the hardest affixes to read.
- Some UI text can still be detected as a tooltip, mostly on busy screens.
- All screenshots in the dataset have the item tooltip button prompts enabled; the app was not tested without them.

## Use of AI

Claude AI was used throughout the project, as detailed in the report and in `notes.md`. The detection code is our own; the OCR text matching, the wishlist logic, the UI and the evaluation scripts were written by Claude AI following our instructions.