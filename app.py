"""
D2R Loot Companion: desktop UI.

Run with:  python app.py

Tabs:
- SCAN: paste (Ctrl+V), drop or open a screenshot. The OCR pipeline runs in a
  background thread, then markers are drawn on the screenshot:
    star   = this item is on your wishlist
    green  = an affix you want, at or above the wanted value
    orange = an affix you want, below the wanted value
  A DEBUG switch shows what the pipeline read for each tooltip.
- WISHLIST: build the list of wanted items, either by pasting a list from a
  site like Maxroll or by hand with autocomplete, and save/load lists.
- ABOUT: short instructions.

The UI talks to the rest of the project through two functions:
  pipeline.scan(img, reader, debug)  -> list of tooltip dicts
  wishlist.compare(tooltips, items)  -> list of markers
If the pipeline cannot be loaded (e.g. EasyOCR is missing), the error is shown
in the DEBUG panel instead of crashing the window.
"""

import os
import sys
import time
import traceback

import cv2
import numpy as np
from PySide6.QtCore import QObject, QRectF, QSize, Qt, QThread, Signal
from PySide6.QtGui import (QAction, QBrush, QColor, QFont, QGuiApplication, QImage,
                           QKeySequence, QPainter, QPen, QPixmap, QShortcut)
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox,
                               QCompleter, QFileDialog, QFrame, QGraphicsEllipseItem,
                               QGraphicsPixmapItem, QGraphicsRectItem, QGraphicsScene,
                               QGraphicsSimpleTextItem, QGraphicsView, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QListWidget, QMainWindow,
                               QMessageBox, QPlainTextEdit, QPushButton, QSpinBox,
                               QSplitter, QTableWidget, QTableWidgetItem, QTabWidget,
                               QTextBrowser, QVBoxLayout, QWidget)

import wishlist as wl

APP_DIR = os.path.dirname(os.path.abspath(__file__))
WISHLIST_DIR = os.path.join(APP_DIR, "wishlists")

# ---------------------------------------------------------------------------
# Diablo II colors (item text colors from the game, plus a dark stone UI)
# ---------------------------------------------------------------------------
GOLD = "#c7b377"        # unique item text
GOLD_BRIGHT = "#e8d39a"
SET_GREEN = "#00c400"
MAGIC_BLUE = "#6969ff"
RARE_YELLOW = "#ffff64"
CRAFT_ORANGE = "#ffa800"
BLOOD = "#7a1010"
STONE_0 = "#0a0908"     # window background
STONE_1 = "#141210"     # panels
STONE_2 = "#1f1b16"     # inputs / raised
STONE_3 = "#3a3127"     # borders
TEXT = "#d6d0c4"
TEXT_DIM = "#8b8478"

MARK_GREEN = QColor(40, 220, 60)
MARK_ORANGE = QColor(255, 150, 20)
MARK_GOLD = QColor(GOLD_BRIGHT)

SERIF = "'Palatino Linotype', 'Book Antiqua', Palatino, Georgia, serif"

STYLE = f"""
QWidget {{ background: {STONE_0}; color: {TEXT}; font-family: {SERIF}; font-size: 14px; }}
QToolTip {{ background: {STONE_2}; color: {TEXT}; border: 1px solid {GOLD}; padding: 6px; }}

/* Top-level tabs: Synapse-style text tabs, gold pill for the selected one */
QTabWidget#main::pane {{ border: none; border-top: 1px solid {STONE_3}; }}
QTabWidget#main::tab-bar {{ alignment: center; }}
QTabWidget#main > QTabBar::tab {{
    background: transparent; color: {TEXT_DIM}; padding: 8px 22px; margin: 6px 6px;
    font-size: 15px; letter-spacing: 2px; border-radius: 15px;
}}
QTabWidget#main > QTabBar::tab:selected {{ background: {GOLD}; color: {STONE_0}; font-weight: bold; }}
QTabWidget#main > QTabBar::tab:hover:!selected {{ color: {GOLD_BRIGHT}; }}

/* Sub-tabs: underlined */
QTabWidget#sub::pane {{ border: none; }}
QTabWidget#sub > QTabBar::tab {{
    background: transparent; color: {TEXT_DIM}; padding: 6px 16px; margin-right: 4px;
    letter-spacing: 1px; border-bottom: 2px solid transparent;
}}
QTabWidget#sub > QTabBar::tab:selected {{ color: {GOLD_BRIGHT}; border-bottom: 2px solid {GOLD}; }}

QPushButton {{
    background: {STONE_2}; color: {GOLD_BRIGHT}; border: 1px solid {STONE_3};
    padding: 7px 16px; letter-spacing: 1px;
}}
QPushButton:hover {{ border-color: {GOLD}; }}
QPushButton:pressed {{ background: {STONE_3}; }}
QPushButton#primary {{ background: {BLOOD}; border: 1px solid #a83a2a; color: #f2e6c9; }}
QPushButton#primary:hover {{ background: #932018; }}
QPushButton:disabled {{ color: {TEXT_DIM}; }}

QLineEdit, QPlainTextEdit, QSpinBox, QComboBox, QTextBrowser, QListWidget, QTableWidget {{
    background: {STONE_1}; border: 1px solid {STONE_3}; selection-background-color: {STONE_3};
    selection-color: {GOLD_BRIGHT}; padding: 4px;
}}
QLineEdit:focus, QPlainTextEdit:focus, QSpinBox:focus {{ border-color: {GOLD}; }}
QComboBox QAbstractItemView {{ background: {STONE_1}; border: 1px solid {GOLD}; }}
QHeaderView::section {{ background: {STONE_2}; color: {GOLD}; border: none;
                        border-bottom: 1px solid {STONE_3}; padding: 5px; letter-spacing: 1px; }}
QTableWidget {{ gridline-color: {STONE_2}; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border: 1px solid {STONE_3}; background: {STONE_1}; }}
QCheckBox::indicator:checked {{ background: {GOLD}; border-color: {GOLD}; }}
QScrollBar:vertical {{ background: {STONE_0}; width: 10px; }}
QScrollBar::handle:vertical {{ background: {STONE_3}; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; }}
QSplitter::handle {{ background: {STONE_3}; }}
QLabel#title {{ color: {GOLD}; font-size: 20px; letter-spacing: 4px; background: transparent; }}
QLabel#hint {{ color: {TEXT_DIM}; background: transparent; }}
QLabel#status {{ color: {TEXT_DIM}; padding: 4px 8px; }}
QFrame#card {{ background: {STONE_1}; border: 1px solid {STONE_3}; }}
"""

KIND_COLORS = {"unique": GOLD, "set": SET_GREEN, "runeword": GOLD, "rune": CRAFT_ORANGE,
               "gem": TEXT, "magic": MAGIC_BLUE, "rare": RARE_YELLOW, "base": TEXT}


# ---------------------------------------------------------------------------
# Background OCR
# ---------------------------------------------------------------------------

class ScanWorker(QObject):
    """
    Runs the OCR pipeline off the UI thread. The EasyOCR reader is created once,
    on the first scan, and reused afterwards (loading it takes a few seconds).
    """
    finished = Signal(object, float)    # tooltips, seconds
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self):
        super().__init__()
        self.reader = None
        self.scan_fn = None

    def load_pipeline(self):
        """
        Import the pipeline and load the OCR models (only on the first scan).
        """
        if self.scan_fn:
            return
        import pipeline
        self.progress.emit("Loading OCR models (first scan only)...")
        self.reader = pipeline.make_reader()
        self.scan_fn = pipeline.scan

    def run(self, img, debug):
        """
        Scan one screenshot (BGR numpy array) and emit the tooltips found.
        """
        try:
            self.load_pipeline()
            self.progress.emit("Reading tooltips...")
            start = time.perf_counter()
            tooltips = self.scan_fn(img, self.reader, debug=debug)
            self.finished.emit(tooltips, time.perf_counter() - start)
        except Exception:
            self.failed.emit(traceback.format_exc())


# ---------------------------------------------------------------------------
# Screenshot view with markers
# ---------------------------------------------------------------------------

class ScreenshotView(QGraphicsView):
    """
    Shows the screenshot scaled to fit, accepts drag-and-drop of image files,
    and draws the wishlist markers next to tooltip lines.
    """
    image_dropped = Signal(str)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        self.setAcceptDrops(True)
        self.setFrameShape(QFrame.NoFrame)
        self.setBackgroundBrush(QBrush(QColor(STONE_1)))
        self.pixmap_item = None
        self.marker_items = []
        self.show_placeholder()

    def show_placeholder(self):
        """
        Empty state: tell the user how to load a screenshot.
        """
        scene = self.scene()
        scene.clear()
        self.pixmap_item = None
        self.marker_items = []
        text = scene.addText("Paste a screenshot (Ctrl+V), drop an image here,\nor use Open Screenshot")
        text.setDefaultTextColor(QColor(TEXT_DIM))
        text.setFont(QFont("Palatino Linotype", 16))
        scene.setSceneRect(text.boundingRect().adjusted(-40, -40, 40, 40))

    def set_image(self, img_bgr):
        """
        Display a BGR numpy image and remove any old markers.
        """
        scene = self.scene()
        scene.clear()
        self.marker_items = []
        rgb = cv2.cvtColor(img_bgr, cv2.COLOR_BGR2RGB)
        h, w = rgb.shape[:2]
        qimg = QImage(rgb.data, w, h, 3 * w, QImage.Format_RGB888).copy()
        self.pixmap_item = QGraphicsPixmapItem(QPixmap.fromImage(qimg))
        scene.addItem(self.pixmap_item)
        scene.setSceneRect(0, 0, w, h)
        self.fitInView(self.pixmap_item, Qt.KeepAspectRatio)

    def clear_markers(self):
        """
        Remove all markers from the screenshot.
        """
        for item in self.marker_items:
            self.scene().removeItem(item)
        self.marker_items = []

    def draw_markers(self, markers):
        """
        Draw markers: a gold star left of the item name, and a colored dot plus
        a thin outline around each wanted affix line. Hovering shows the reason.
        """
        self.clear_markers()
        if not self.pixmap_item:
            return
        for marker in markers:
            x1, y1, x2, y2 = marker.bbox
            h = max(12, y2 - y1)
            if marker.kind == "star":
                star = QGraphicsSimpleTextItem("★")
                font = QFont("Segoe UI Symbol", int(h * 1.1))
                star.setFont(font)
                star.setBrush(QBrush(MARK_GOLD))
                star.setPen(QPen(QColor(0, 0, 0), max(1, h // 14)))
                rect = star.boundingRect()
                star.setPos(x1 - rect.width() - h * 0.3, y1 + h / 2 - rect.height() / 2)
                star.setToolTip(marker.reason)
                self.scene().addItem(star)
                self.marker_items.append(star)
                continue

            color = MARK_GREEN if marker.kind == "green" else MARK_ORANGE
            outline = QGraphicsRectItem(QRectF(x1 - 4, y1 - 2, x2 - x1 + 8, h + 4))
            fill = QColor(color)
            fill.setAlpha(40)
            outline.setBrush(QBrush(fill))
            outline.setPen(QPen(color, max(2, h // 10)))
            outline.setToolTip(marker.reason)
            dot_size = h * 0.7
            dot = QGraphicsEllipseItem(x1 - dot_size - h * 0.5, y1 + (h - dot_size) / 2, dot_size, dot_size)
            dot.setBrush(QBrush(color))
            dot.setPen(QPen(QColor(0, 0, 0), max(1, h // 12)))
            dot.setToolTip(marker.reason)
            for item in (outline, dot):
                self.scene().addItem(item)
                self.marker_items.append(item)

    def resizeEvent(self, event):
        """
        Keep the screenshot fitted to the view when the window is resized.
        """
        super().resizeEvent(event)
        if self.pixmap_item:
            self.fitInView(self.pixmap_item, Qt.KeepAspectRatio)

    def dragEnterEvent(self, event):
        """
        Accept drags that carry a file.
        """
        if event.mimeData().hasUrls() or event.mimeData().hasImage():
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        event.acceptProposedAction()

    def dropEvent(self, event):
        """
        Pass the dropped file path to the Scan tab.
        """
        urls = event.mimeData().urls()
        if urls:
            self.image_dropped.emit(urls[0].toLocalFile())


def qimage_to_bgr(qimg):
    """
    Convert a QImage (e.g. from the clipboard) to a BGR numpy array for OpenCV.
    """
    qimg = qimg.convertToFormat(QImage.Format_RGB888)
    w, h = qimg.width(), qimg.height()
    ptr = qimg.constBits()
    arr = np.frombuffer(ptr, np.uint8, count=qimg.bytesPerLine() * h).reshape(h, qimg.bytesPerLine())
    arr = arr[:, :w * 3].reshape(h, w, 3)
    return cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)


def read_image(path):
    """
    Read an image file into a BGR array. Uses imdecode so Windows paths with
    non-ASCII characters work too.
    """
    data = np.fromfile(path, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


# ---------------------------------------------------------------------------
# Scan tab
# ---------------------------------------------------------------------------

class ScanTab(QWidget):
    """
    Load a screenshot, run the pipeline in the background, show markers, and
    optionally a debug panel with everything the pipeline read.
    """
    request_scan = Signal(object, bool)

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.img = None
        self.tooltips = []
        self.busy = False

        open_btn = QPushButton("OPEN SCREENSHOT")
        open_btn.clicked.connect(self.open_file)
        paste_btn = QPushButton("PASTE  (Ctrl+V)")
        paste_btn.clicked.connect(self.paste)
        self.rescan_btn = QPushButton("SCAN AGAIN")
        self.rescan_btn.setObjectName("primary")
        self.rescan_btn.clicked.connect(self.start_scan)
        self.rescan_btn.setEnabled(False)
        self.debug_box = QCheckBox("DEBUG")
        self.debug_box.toggled.connect(self.toggle_debug)
        self.list_label = QLabel()
        self.list_label.setObjectName("hint")

        bar = QHBoxLayout()
        for w in (open_btn, paste_btn, self.rescan_btn):
            bar.addWidget(w)
        bar.addSpacing(16)
        bar.addWidget(self.list_label)
        bar.addStretch()
        bar.addWidget(self.legend())
        bar.addSpacing(16)
        bar.addWidget(self.debug_box)

        self.view = ScreenshotView()
        self.view.image_dropped.connect(self.load_path)
        self.debug_panel = QTextBrowser()
        self.debug_panel.setVisible(False)
        self.debug_panel.setMinimumWidth(380)

        splitter = QSplitter()
        splitter.addWidget(self.view)
        splitter.addWidget(self.debug_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        self.status = QLabel("Ready")
        self.status.setObjectName("status")

        layout = QVBoxLayout(self)
        layout.addLayout(bar)
        layout.addWidget(splitter, 1)
        layout.addWidget(self.status)

    def legend(self):
        """
        Small legend explaining the three markers.
        """
        label = QLabel(f"<span style='color:{GOLD_BRIGHT}'>★</span> wanted item &nbsp; "
                       f"<span style='color:#28dc3c'>●</span> meets wish &nbsp; "
                       f"<span style='color:#ff9614'>●</span> below wish")
        label.setObjectName("hint")
        return label

    def refresh_list_label(self):
        """
        Show which wishlist is active and how many items it has.
        """
        items = self.main.wishlist_items
        self.list_label.setText(f"Wishlist: {self.main.wishlist_name} ({len(items)} items)")

    def open_file(self):
        """
        Pick a screenshot with a file dialog.
        """
        path, _ = QFileDialog.getOpenFileName(self, "Open screenshot", "",
                                              "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self.load_path(path)

    def paste(self):
        """
        Load an image from the clipboard (a screenshot, or a copied image file).
        """
        clip = QGuiApplication.clipboard()
        mime = clip.mimeData()
        if mime.hasImage():
            img = qimage_to_bgr(clip.image())
            self.set_image(img, "pasted screenshot")
        elif mime.hasUrls():
            self.load_path(mime.urls()[0].toLocalFile())
        else:
            self.status.setText("The clipboard has no image in it.")

    def load_path(self, path):
        """
        Load a screenshot from disk and scan it.
        """
        img = read_image(path) if path else None
        if img is None:
            self.status.setText(f"Could not open {path}")
            return
        self.set_image(img, os.path.basename(path))

    def set_image(self, img, label):
        """
        Show a new screenshot and start scanning it.
        """
        self.img = img
        self.view.set_image(img)
        self.status.setText(f"Loaded {label} ({img.shape[1]}x{img.shape[0]})")
        self.rescan_btn.setEnabled(True)
        self.start_scan()

    def start_scan(self):
        """
        Ask the background worker to scan the current screenshot.
        """
        if self.img is None or self.busy:
            return
        self.busy = True
        self.rescan_btn.setEnabled(False)
        self.view.clear_markers()
        self.request_scan.emit(self.img, True)

    def scan_progress(self, text):
        self.status.setText(text)

    def scan_done(self, tooltips, seconds):
        """
        Pipeline finished: compare with the wishlist and draw markers.
        """
        self.busy = False
        self.rescan_btn.setEnabled(True)
        self.tooltips = tooltips
        markers = self.apply_wishlist()
        stars = sum(m.kind == "star" for m in markers)
        greens = sum(m.kind == "green" for m in markers)
        oranges = sum(m.kind == "orange" for m in markers)
        self.status.setText(f"{len(tooltips)} tooltip(s) found in {seconds:.1f}s:  "
                            f"{stars} wanted, {greens} green, {oranges} orange")
        self.update_debug(markers, seconds)

    def scan_failed(self, error):
        """
        Show pipeline errors instead of crashing.
        """
        self.busy = False
        self.rescan_btn.setEnabled(True)
        self.status.setText("Scan failed (turn on DEBUG for details)")
        self.debug_panel.setPlainText(error)

    def apply_wishlist(self):
        """
        Redraw markers for the current tooltips with the current wishlist.
        """
        markers = wl.compare(self.tooltips, self.main.wishlist_items) if self.tooltips else []
        self.view.draw_markers(markers)
        return markers

    def toggle_debug(self, on):
        self.debug_panel.setVisible(on)

    def update_debug(self, markers, seconds):
        """
        Fill the debug panel: per tooltip, its name, base, affixes with their
        stat keys and markers, and any extra debug info from the pipeline.
        """
        def esc(s):
            return str(s).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

        by_box = {}
        for m in markers:
            by_box.setdefault(tuple(m.bbox), []).append(m.kind)
        html = [f"<p style='color:{TEXT_DIM}'>Pipeline time: {seconds:.2f}s</p>"]
        if not self.tooltips:
            html.append("<p>No tooltips found.</p>")
        for i, tip in enumerate(self.tooltips, 1):
            slot = wl.tooltip_slot(tip) or "?"
            star = " ★" if "star" in by_box.get(tuple(tip.get("name_bbox") or tip["bbox"]), []) else ""
            html.append(f"<h3 style='color:{GOLD}'>Tooltip {i}{star}</h3>")
            html.append(f"<b>Name:</b> {esc(tip.get('name'))}<br><b>Base:</b> {esc(tip.get('base'))}"
                        f" &nbsp; <b>Slot:</b> {esc(slot)}<br><b>Box:</b> {esc(tip.get('bbox'))}")
            html.append("<table cellspacing=0 cellpadding=3 width='100%'>")
            for affix in tip.get("affixes", []):
                kinds = by_box.get(tuple(affix["bbox"]), [])
                color = {"green": "#28dc3c", "orange": "#ff9614"}.get(kinds[0] if kinds else "", TEXT)
                # Escape the stat keys, but keep the "no template" note in italics
                keys = esc(", ".join(f"{wl.pretty_key(k)}={v}" for k, v in
                                     wl.stat_keys(affix["template"], affix.get("values", [])))) \
                    if affix.get("template") else "<i>no template</i>"
                html.append(f"<tr><td style='color:{color}'>{esc(affix.get('text'))}</td></tr>"
                            f"<tr><td style='color:{TEXT_DIM}; padding-left:14px'>{keys}</td></tr>")
            html.append("</table>")
            for key, value in (tip.get("debug") or {}).items():
                if isinstance(value, (list, tuple)):
                    value = "<br>".join(esc(v) for v in value)
                else:
                    value = esc(value)
                html.append(f"<p><b style='color:{GOLD}'>{esc(key)}</b><br>"
                            f"<span style='color:{TEXT_DIM}'>{value}</span></p>")
        self.debug_panel.setHtml("".join(html))


# ---------------------------------------------------------------------------
# Wishlist tab
# ---------------------------------------------------------------------------

def wish_table(rows=0):
    """
    A read-only table for showing wishlist items.
    """
    table = QTableWidget(rows, 4)
    table.setHorizontalHeaderLabels(["ITEM", "TYPE", "WANTED STATS", "NOT UNDERSTOOD"])
    table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeToContents)
    table.horizontalHeader().setSectionResizeMode(2, QHeaderView.Stretch)
    table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
    table.verticalHeader().setVisible(False)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setWordWrap(False)
    table.verticalHeader().setDefaultSectionSize(30)
    return table


def fill_wish_table(table, items):
    """
    Show WishItems in a table: name in its rarity color, wanted stats, and any
    pieces that were not understood in red (loose text matches get a ~).
    """
    table.setRowCount(len(items))
    for row, item in enumerate(items):
        label = item.name or item.base or item.line
        if item.name and item.base and item.kind in ("unique", "set", "runeword", "rare"):
            label = f"{item.name}  ({item.base})"
        name = QTableWidgetItem(label)
        name.setForeground(QColor(KIND_COLORS.get(item.kind, TEXT)))
        name.setToolTip(item.line)
        kind = QTableWidgetItem(f"{item.kind} / {item.slot or '?'}")
        kind.setForeground(QColor(TEXT_DIM))
        wants = ",  ".join(wl.describe(w.key, w.value) + (" ~" if w.loose else "")
                           for w in _merge_res(item.wants))
        if item.flags:
            wants += "   [" + ", ".join(item.flags) + "]"
        stats = QTableWidgetItem(wants or "(any roll)")
        unknown = QTableWidgetItem(", ".join(item.unknown))
        unknown.setForeground(QColor("#ff5a4a"))
        stats.setToolTip(wants)
        for col, cell in enumerate((name, kind, stats, unknown)):
            table.setItem(row, col, cell)


def _merge_res(wants):
    """
    For display only: show four equal resist wants as one "All Resistances" entry.
    """
    res = [w for w in wants if w.key in wl.RESISTS]
    if len(res) == 4 and len({w.value for w in res}) == 1 and len({w.source for w in res}) == 1:
        merged = wl.Want(wl.ALL_RES, res[0].value, res[0].source)
        out, done = [], False
        for w in wants:
            if w.key in wl.RESISTS:
                if not done:
                    out.append(merged)
                    done = True
            else:
                out.append(w)
        return out
    return wants


class PasteTab(QWidget):
    """
    Paste a list from Maxroll (or anywhere, one item per line), parse it, check
    how each line was understood, then add it to or replace the wishlist.
    """

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.parsed = []
        hint = QLabel("Paste one item per line, like Maxroll's lists: item name, then stats as "
                      "\"number abbreviation\" (e.g. <i>Nagelring Ring 75 ar 30 mf</i>). "
                      "Red = not understood, ~ = matched by text only.")
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        self.edit = QPlainTextEdit()
        self.edit.setPlaceholderText("Harlequin Crest Shako 141 def\nChaos Touch Ring 20 str 40 life 11 cr 41 fr 15 mf\n...")
        self.edit.textChanged.connect(self.parse)
        self.table = wish_table()
        add_btn = QPushButton("ADD TO WISHLIST")
        add_btn.clicked.connect(lambda: self.commit(False))
        replace_btn = QPushButton("REPLACE WISHLIST")
        replace_btn.setObjectName("primary")
        replace_btn.clicked.connect(lambda: self.commit(True))
        self.count = QLabel()
        self.count.setObjectName("hint")

        buttons = QHBoxLayout()
        buttons.addWidget(self.count)
        buttons.addStretch()
        buttons.addWidget(add_btn)
        buttons.addWidget(replace_btn)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.edit)
        splitter.addWidget(self.table)
        splitter.setSizes([180, 400])

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(splitter, 1)
        layout.addLayout(buttons)

    def parse(self):
        """
        Re-parse the pasted text as the user types or pastes.
        """
        self.parsed = wl.parse_list(self.edit.toPlainText())
        fill_wish_table(self.table, self.parsed)
        problems = sum(1 for i in self.parsed if i.unknown)
        self.count.setText(f"{len(self.parsed)} item(s) parsed"
                           + (f", {problems} with parts not understood" if problems else ""))

    def commit(self, replace):
        """
        Add the parsed items to the wishlist, or replace it.
        """
        if not self.parsed:
            return
        if replace:
            self.main.set_wishlist(list(self.parsed), "pasted list")
        else:
            self.main.set_wishlist(self.main.wishlist_items + list(self.parsed), self.main.wishlist_name)
        self.main.flash(f"{len(self.parsed)} item(s) {'set as' if replace else 'added to'} the wishlist")


class ManualTab(QWidget):
    """
    Build a wishlist item by hand: an item (autocomplete over unique, set,
    runeword, rune, gem and base names) plus stats (autocomplete over every stat
    template the game prints) with a minimum value.
    """

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.stats = []
        self.template_labels = {}
        for template in wl.all_templates():
            if "%" in template:
                self.template_labels[wl.pretty_key(template)] = template

        self.item_edit = QLineEdit()
        self.item_edit.setPlaceholderText("Item name or base, e.g. Harlequin Crest, Ring, Small Charm")
        names = sorted(set(wl.NAMED_ITEMS) | set(wl.BASE_SLOTS))
        item_completer = QCompleter(names)
        item_completer.setCaseSensitivity(Qt.CaseInsensitive)
        item_completer.setFilterMode(Qt.MatchContains)
        self.item_edit.setCompleter(item_completer)

        self.stat_edit = QLineEdit()
        self.stat_edit.setPlaceholderText("Stat, e.g. Faster Cast Rate, Fire Resist, to Life")
        stat_completer = QCompleter(sorted(self.template_labels))
        stat_completer.setCaseSensitivity(Qt.CaseInsensitive)
        stat_completer.setFilterMode(Qt.MatchContains)
        self.stat_edit.setCompleter(stat_completer)
        self.value_spin = QSpinBox()
        self.value_spin.setRange(-999, 99999)
        self.value_spin.setPrefix("min ")
        add_stat = QPushButton("ADD STAT")
        add_stat.clicked.connect(self.add_stat)
        self.stat_edit.returnPressed.connect(add_stat.click)

        self.stat_list = QListWidget()
        remove_stat = QPushButton("REMOVE STAT")
        remove_stat.clicked.connect(self.remove_stat)
        add_item = QPushButton("ADD ITEM TO WISHLIST")
        add_item.setObjectName("primary")
        add_item.clicked.connect(self.add_item)
        self.message = QLabel()
        self.message.setObjectName("hint")

        stat_row = QHBoxLayout()
        stat_row.addWidget(self.stat_edit, 1)
        stat_row.addWidget(self.value_spin)
        stat_row.addWidget(add_stat)
        bottom = QHBoxLayout()
        bottom.addWidget(remove_stat)
        bottom.addWidget(self.message, 1)
        bottom.addWidget(add_item)

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("ITEM"))
        layout.addWidget(self.item_edit)
        layout.addSpacing(10)
        layout.addWidget(QLabel("WANTED STATS  (leave empty to want any roll)"))
        layout.addLayout(stat_row)
        layout.addWidget(self.stat_list, 1)
        layout.addLayout(bottom)

    def add_stat(self):
        """
        Add the chosen stat and minimum value to the item being built.
        """
        label = self.stat_edit.text().strip()
        template = self.template_labels.get(label)
        if not template:
            matches = [l for l in self.template_labels if label.lower() in l.lower()]
            if len(matches) == 1:
                label, template = matches[0], self.template_labels[matches[0]]
        if not template:
            self.message.setText("Pick a stat from the suggestions.")
            return
        value = self.value_spin.value()
        self.stats.append((template, value))
        self.stat_list.addItem(f"{label}   (min {value})")
        self.stat_edit.clear()
        self.message.clear()

    def remove_stat(self):
        """
        Remove the selected stat from the item being built.
        """
        row = self.stat_list.currentRow()
        if row >= 0:
            self.stat_list.takeItem(row)
            del self.stats[row]

    def add_item(self):
        """
        Turn the item and its stats into a WishItem and add it to the wishlist.
        """
        text = self.item_edit.text().strip()
        if not text:
            self.message.setText("Enter an item name or base first.")
            return
        item = wl.make_manual_item(text, self.stats)
        if item.base is None and item.name is None:
            self.message.setText(f"'{text}' is not a known item or base.")
            return
        self.main.set_wishlist(self.main.wishlist_items + [item], self.main.wishlist_name)
        self.main.flash(f"Added {item.name or item.base} to the wishlist")
        self.item_edit.clear()
        self.stat_list.clear()
        self.stats = []
        self.message.clear()


class ListsTab(QWidget):
    """
    The current wishlist, plus saving and loading lists. Lists in the
    wishlists/ folder (JSON saved by the app, or plain .txt Maxroll pastes)
    are shown for one-click loading.
    """

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.name_label = QLabel()
        self.name_label.setObjectName("title")
        self.table = wish_table()
        remove_btn = QPushButton("REMOVE SELECTED")
        remove_btn.clicked.connect(self.remove_selected)
        clear_btn = QPushButton("CLEAR")
        clear_btn.clicked.connect(lambda: self.main.set_wishlist([], "new list"))
        save_btn = QPushButton("SAVE AS...")
        save_btn.clicked.connect(self.save)
        load_btn = QPushButton("LOAD FILE...")
        load_btn.clicked.connect(self.load_dialog)

        self.saved = QListWidget()
        self.saved.setMaximumWidth(260)
        self.saved.itemDoubleClicked.connect(lambda it: self.load_path(os.path.join(WISHLIST_DIR, it.text())))
        saved_label = QLabel("SAVED LISTS  (double-click to load)")
        saved_label.setObjectName("hint")

        left = QVBoxLayout()
        left.addWidget(saved_label)
        left.addWidget(self.saved, 1)
        right = QVBoxLayout()
        right.addWidget(self.name_label)
        right.addWidget(self.table, 1)
        buttons = QHBoxLayout()
        for b in (remove_btn, clear_btn):
            buttons.addWidget(b)
        buttons.addStretch()
        for b in (load_btn, save_btn):
            buttons.addWidget(b)
        right.addLayout(buttons)

        layout = QHBoxLayout(self)
        layout.addLayout(left)
        layout.addLayout(right, 1)
        self.refresh_saved()

    def refresh(self):
        """
        Redraw the current list.
        """
        self.name_label.setText(self.main.wishlist_name.upper())
        fill_wish_table(self.table, self.main.wishlist_items)

    def refresh_saved(self):
        """
        List the files in the wishlists/ folder.
        """
        self.saved.clear()
        if os.path.isdir(WISHLIST_DIR):
            for name in sorted(os.listdir(WISHLIST_DIR)):
                if name.lower().endswith((".json", ".txt")):
                    self.saved.addItem(name)

    def remove_selected(self):
        """
        Remove the selected rows from the wishlist.
        """
        rows = sorted({i.row() for i in self.table.selectedIndexes()}, reverse=True)
        items = list(self.main.wishlist_items)
        for row in rows:
            del items[row]
        self.main.set_wishlist(items, self.main.wishlist_name)

    def save(self):
        """
        Save the current wishlist as JSON (defaults to the wishlists/ folder).
        """
        os.makedirs(WISHLIST_DIR, exist_ok=True)
        path, _ = QFileDialog.getSaveFileName(self, "Save wishlist",
                                              os.path.join(WISHLIST_DIR, "my_wishlist.json"),
                                              "Wishlist (*.json)")
        if path:
            wl.save_wishlist(self.main.wishlist_items, path)
            self.main.set_wishlist(self.main.wishlist_items, os.path.splitext(os.path.basename(path))[0])
            self.refresh_saved()
            self.main.flash(f"Saved {os.path.basename(path)}")

    def load_dialog(self):
        path, _ = QFileDialog.getOpenFileName(self, "Load wishlist", WISHLIST_DIR,
                                              "Wishlists (*.json *.txt)")
        if path:
            self.load_path(path)

    def load_path(self, path):
        """
        Load a wishlist: JSON saved by the app, or a .txt Maxroll-style list.
        """
        try:
            if path.lower().endswith(".txt"):
                with open(path, "r", encoding="utf-8") as file:
                    items = wl.parse_list(file.read())
            else:
                items = wl.load_wishlist(path)
        except Exception as error:
            QMessageBox.warning(self, "Could not load", str(error))
            return
        self.main.set_wishlist(items, os.path.splitext(os.path.basename(path))[0])
        self.main.flash(f"Loaded {os.path.basename(path)} ({len(items)} items)")


class AboutTab(QWidget):
    """
    Short how-to for first-time users and graders.
    """

    def __init__(self):
        super().__init__()
        text = QTextBrowser()
        text.setOpenExternalLinks(True)
        text.setHtml(f"""
        <h2 style='color:{GOLD}; letter-spacing:3px'>D2R LOOT COMPANION</h2>
        <p>Finds item tooltips in Diablo II: Resurrected screenshots, reads them with OCR,
        and marks the items and stats you are looking for.</p>
        <h3 style='color:{GOLD}'>1. Make a wishlist</h3>
        <p><b>WISHLIST → PASTE FROM MAXROLL</b>: paste a list, one item per line
        (e.g. <i>Chaos Touch Ring 20 str 40 life 41 fr 15 mf</i>), then <b>REPLACE WISHLIST</b>.<br>
        <b>WISHLIST → MANUAL</b>: pick an item and stats with autocomplete.<br>
        <b>WISHLIST → LISTS</b>: load a saved list (sample lists are in the <i>wishlists</i> folder).</p>
        <h3 style='color:{GOLD}'>2. Scan a screenshot</h3>
        <p>On <b>SCAN</b>, press <b>Ctrl+V</b> to paste a screenshot, drop an image file
        on the window, or use <b>OPEN SCREENSHOT</b>. The first scan loads the OCR models
        and takes longer.</p>
        <h3 style='color:{GOLD}'>3. Read the markers</h3>
        <p><span style='color:{GOLD_BRIGHT}'>★</span> the item is on your wishlist<br>
        <span style='color:#28dc3c'>●</span> a stat you want, at or above the wanted value<br>
        <span style='color:#ff9614'>●</span> a stat you want, below the wanted value<br>
        Hover a marker to see which wish it matched. Stats are compared against wishlist items
        of the same slot (a ring against your wanted rings), or against the item's own line
        if it is starred.</p>
        <h3 style='color:{GOLD}'>Debug mode</h3>
        <p>Tick <b>DEBUG</b> on the Scan tab to see what was read for each tooltip: the name, base,
        each affix line and the stat it was matched to.</p>
        """)
        layout = QVBoxLayout(self)
        layout.addWidget(text)


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    """
    Top-level window: title bar area plus SCAN / WISHLIST / ABOUT tabs.
    Holds the active wishlist and the background scan thread.
    """

    def __init__(self):
        super().__init__()
        self.setWindowTitle("D2R Loot Companion")
        self.resize(1400, 860)
        self.wishlist_items = []
        self.wishlist_name = "new list"

        # Background worker thread for OCR
        self.thread = QThread(self)
        self.worker = ScanWorker()
        self.worker.moveToThread(self.thread)
        self.thread.start()

        title = QLabel("D2R LOOT COMPANION")
        title.setObjectName("title")
        self.flash_label = QLabel()
        self.flash_label.setObjectName("hint")
        header = QHBoxLayout()
        header.setContentsMargins(16, 10, 16, 0)
        header.addWidget(title)
        header.addStretch()
        header.addWidget(self.flash_label)

        self.scan_tab = ScanTab(self)
        self.scan_tab.request_scan.connect(self.worker.run)
        self.worker.finished.connect(self.scan_tab.scan_done)
        self.worker.failed.connect(self.scan_tab.scan_failed)
        self.worker.progress.connect(self.scan_tab.scan_progress)

        self.lists_tab = ListsTab(self)
        wishlist_tabs = QTabWidget()
        wishlist_tabs.setObjectName("sub")
        wishlist_tabs.tabBar().setExpanding(False)
        wishlist_tabs.tabBar().setDrawBase(False)
        wishlist_tabs.addTab(PasteTab(self), "PASTE FROM MAXROLL")
        wishlist_tabs.addTab(ManualTab(self), "MANUAL")
        wishlist_tabs.addTab(self.lists_tab, "LISTS")
        wishlist_page = QWidget()
        wishlist_layout = QVBoxLayout(wishlist_page)
        wishlist_layout.addWidget(wishlist_tabs)

        tabs = QTabWidget()
        tabs.setObjectName("main")
        tabs.tabBar().setExpanding(False)
        tabs.tabBar().setDrawBase(False)
        tabs.addTab(self.scan_tab, "SCAN")
        tabs.addTab(wishlist_page, "WISHLIST")
        tabs.addTab(AboutTab(), "ABOUT")

        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(header)
        layout.addWidget(tabs, 1)
        self.setCentralWidget(central)

        # Ctrl+V pastes a screenshot from anywhere except text fields
        paste = QShortcut(QKeySequence.Paste, self)
        paste.setContext(Qt.WindowShortcut)
        paste.activated.connect(self.global_paste)
        self.tabs = tabs

        self.load_default_wishlist()

    def global_paste(self):
        """
        Ctrl+V: paste into a text field if one has focus, otherwise treat it as
        a screenshot paste and switch to the Scan tab.
        """
        focus = QApplication.focusWidget()
        if isinstance(focus, (QLineEdit, QPlainTextEdit)):
            focus.paste()
            return
        self.tabs.setCurrentWidget(self.scan_tab)
        self.scan_tab.paste()

    def load_default_wishlist(self):
        """
        Start with the first saved list in wishlists/, if there is one.
        """
        if os.path.isdir(WISHLIST_DIR):
            for name in sorted(os.listdir(WISHLIST_DIR)):
                if name.lower().endswith((".json", ".txt")):
                    self.lists_tab.load_path(os.path.join(WISHLIST_DIR, name))
                    return
        self.set_wishlist([], "new list")

    def set_wishlist(self, items, name):
        """
        Replace the active wishlist and update everything that shows it,
        including the markers on the current screenshot.
        """
        self.wishlist_items = items
        self.wishlist_name = name
        self.lists_tab.refresh()
        self.scan_tab.refresh_list_label()
        if self.scan_tab.tooltips:
            self.scan_tab.update_debug(self.scan_tab.apply_wishlist(), 0)

    def flash(self, text):
        """
        Show a short confirmation message in the header.
        """
        self.flash_label.setText(text)

    def closeEvent(self, event):
        """
        Stop the worker thread cleanly when the window closes.
        """
        self.thread.quit()
        self.thread.wait(2000)
        super().closeEvent(event)


def main():
    """
    Start the application.
    """
    app = QApplication(sys.argv)
    app.setStyleSheet(STYLE)
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
