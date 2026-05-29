#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ASTM Universal Parser — GUI v13.0
Scientific Biotech Specialties, Inc.
"""

import sys
import os
import json
import csv
import base64
from datetime import datetime
from io import StringIO
from typing import Any, Dict, List, Optional
from pathlib import Path

# PEP 8: module level import at top of file
import astm_db_integration

_here = os.path.dirname(os.path.abspath(__file__)) if "__file__" in dir() else os.getcwd()
for _p in [_here, os.getcwd()]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

try:
    from PyQt6.QtWidgets import (
        QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
        QTextEdit, QTreeWidget, QTreeWidgetItem, QPushButton, QFileDialog,
        QLabel, QSplitter, QTabWidget, QMessageBox, QGroupBox, QCheckBox,
        QProgressBar, QStatusBar, QDialog, QLineEdit, QFormLayout, QFrame,
    )
    from PyQt6.QtCore import Qt, QThread, pyqtSignal, QTimer
    from PyQt6.QtGui import QFont, QColor, QBrush, QPalette, QPixmap, QPainter
    from PyQt6.QtSvg import QSvgRenderer
except ImportError:
    print("PyQt6 not installed. Run:  pip install PyQt6")
    sys.exit(1)

try:
    from astm_parser_v13 import (
        UniversalASTMParser, ParseOutput,
        get_severity, validate_record_completeness, intelligence_report,
    )
except ImportError as e:
    print(f"Cannot import astm_parser_v13: {e}")
    sys.exit(1)


# ═══════════════════════════════════════════════════════════════════════════════
#  DESIGN TOKENS
# ═══════════════════════════════════════════════════════════════════════════════

C = {
    "navy_900":  "#042C53",
    "navy_800":  "#0C447C",
    "navy_700":  "#185FA5",
    "navy_600":  "#2472C8",
    "navy_400":  "#378ADD",
    "navy_200":  "#85B7EB",
    "navy_100":  "#B5D4F4",
    "navy_50":   "#E6F1FB",

    "surface_0": "#FFFFFF",
    "surface_1": "#F4F7FA",
    "surface_2": "#EAF0F6",

    "text_primary":   "#0D1B2A",
    "text_secondary": "#3D5470",
    "text_tertiary":  "#7A90A8",
    "text_invert":    "#FFFFFF",

    "border_subtle": "#D0DCE9",
    "border_mid":    "#A8BDD4",

    "red_800":  "#791F1F", "red_600": "#A32D2D",
    "red_400":  "#E24B4A", "red_200": "#F09595",
    "red_100":  "#F7C1C1", "red_50":  "#FCEBEB",

    "amber_800": "#633806", "amber_600": "#854F0B",
    "amber_200": "#EF9F27", "amber_100": "#FAC775",
    "amber_50":  "#FAEEDA",

    "green_800": "#27500A", "green_600": "#3B6D11",
    "green_200": "#97C459", "green_100": "#C0DD97",
    "green_50":  "#EAF3DE",

    "teal_800": "#085041", "teal_600": "#0F6E56",
    "teal_400": "#1D9E75", "teal_50":  "#E1F5EE",

    "gray_400": "#888780", "gray_200": "#B4B2A9",

    # SBSI brand colors
    "sbsi_blue":    "#0D1C6E",
    "sbsi_teal":    "#00A3A6",
    "sbsi_aqua":    "#00D2D6",
    "sbsi_indigo":  "#0B1347",
}


# ═══════════════════════════════════════════════════════════════════════════════
#  STYLESHEET  — explicit white text on dark buttons, dark text everywhere else
# ═══════════════════════════════════════════════════════════════════════════════

STYLESHEET = f"""
QMainWindow, QDialog {{
    background: {C['surface_1']};
    color: {C['text_primary']};
}}
QWidget {{
    font-family: 'Segoe UI', 'SF Pro Text', 'Helvetica Neue', sans-serif;
    font-size: 13px;
    color: {C['text_primary']};
    background: {C['surface_1']};
}}

/* ── Scroll bars ── */
QScrollBar:vertical {{
    background: {C['surface_2']}; width: 6px; border-radius: 3px; margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {C['border_mid']}; border-radius: 3px; min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{ background: {C['navy_600']}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar:horizontal {{
    background: {C['surface_2']}; height: 6px; border-radius: 3px;
}}
QScrollBar::handle:horizontal {{
    background: {C['border_mid']}; border-radius: 3px; min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{ background: {C['navy_600']}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}

/* ── Group box ── */
QGroupBox {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 8px;
    margin-top: 16px;
    padding: 12px 14px 14px 14px;
    font-size: 10px; font-weight: 700;
    color: {C['navy_700']};
    letter-spacing: 1px;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 12px; top: -1px;
    padding: 2px 8px;
    background: {C['surface_0']};
    border-radius: 4px;
    color: {C['navy_700']};
    font-size: 10px; font-weight: 700; letter-spacing: 1px;
}}

/* ── Buttons — base (light bg, dark text) ── */
QPushButton {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 5px;
    color: {C['text_secondary']};
    padding: 5px 14px;
    font-size: 12px; font-weight: 500;
}}
QPushButton:hover {{
    background: {C['navy_50']};
    border-color: {C['navy_400']};
    color: {C['navy_800']};
}}
QPushButton:pressed {{
    background: {C['navy_100']};
    border-color: {C['navy_700']};
    color: {C['navy_900']};
}}
QPushButton:disabled {{
    background: {C['surface_1']};
    color: {C['text_tertiary']};
    border-color: {C['border_subtle']};
}}

/* Primary — navy bg, WHITE text, always */
QPushButton#btnPrimary {{
    background: {C['navy_800']};
    border: 1px solid {C['navy_900']};
    color: #FFFFFF;
    font-weight: 600; padding: 6px 18px; border-radius: 5px;
}}
QPushButton#btnPrimary:hover {{
    background: {C['navy_700']};
    border-color: {C['navy_800']};
    color: #FFFFFF;
}}
QPushButton#btnPrimary:pressed {{
    background: {C['navy_900']};
    color: #FFFFFF;
}}

/* Success — teal bg, WHITE text, always */
QPushButton#btnSuccess {{
    background: {C['teal_600']};
    border: 1px solid {C['teal_800']};
    color: #FFFFFF;
    font-weight: 600; padding: 6px 18px; border-radius: 5px;
}}
QPushButton#btnSuccess:hover {{
    background: {C['teal_400']};
    border-color: {C['teal_800']};
    color: #FFFFFF;
}}
QPushButton#btnSuccess:pressed {{
    background: {C['teal_800']};
    color: #FFFFFF;
}}

/* Danger — outline red, red text */
QPushButton#btnDanger {{
    background: {C['surface_0']};
    border: 1px solid {C['red_200']};
    color: {C['red_600']};
    font-weight: 500; padding: 5px 14px; border-radius: 5px;
}}
QPushButton#btnDanger:hover {{
    background: {C['red_50']};
    border-color: {C['red_400']};
    color: {C['red_800']};
}}

/* Ghost — transparent, secondary text */
QPushButton#btnGhost {{
    background: transparent;
    border: 1px solid {C['border_subtle']};
    color: {C['text_secondary']};
    padding: 5px 12px; font-size: 12px; border-radius: 5px;
}}
QPushButton#btnGhost:hover {{
    background: {C['surface_2']};
    border-color: {C['border_mid']};
    color: {C['text_primary']};
}}

/* Settings button on header (dark bg context) */
QPushButton#btnHeaderSettings {{
    background: transparent;
    border: 1px solid {C['navy_700']};
    color: {C['navy_200']};
    padding: 5px 14px; font-size: 12px;
    border-radius: 5px; font-weight: 500;
}}
QPushButton#btnHeaderSettings:hover {{
    background: {C['navy_800']};
    border-color: {C['navy_400']};
    color: #FFFFFF;
}}

/* ── Text / Line edit ── */
QTextEdit {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 6px;
    color: {C['text_primary']};
    padding: 10px 12px;
    font-family: 'Cascadia Code', 'Consolas', 'Courier New', monospace;
    font-size: 12px;
    selection-background-color: {C['navy_200']};
}}
QTextEdit:focus {{ border-color: {C['navy_600']}; }}

QLineEdit {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 5px;
    color: {C['text_primary']};
    padding: 6px 10px; font-size: 13px;
    selection-background-color: {C['navy_200']};
}}
QLineEdit:focus {{ border: 1.5px solid {C['navy_600']}; }}

/* ── Tabs ── */
QTabWidget::pane {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 0 6px 6px 6px;
    top: -1px;
}}
QTabBar::tab {{
    background: {C['surface_2']};
    color: {C['text_tertiary']};
    border: 1px solid {C['border_subtle']};
    border-bottom: none;
    padding: 7px 16px; margin-right: 2px;
    border-radius: 5px 5px 0 0;
    font-size: 12px; font-weight: 500; min-width: 80px;
}}
QTabBar::tab:selected {{
    background: {C['surface_0']};
    color: {C['navy_800']};
    border-bottom: 2px solid {C['navy_700']};
    font-weight: 600;
}}
QTabBar::tab:hover:!selected {{
    background: {C['navy_50']}; color: {C['navy_700']};
}}

/* ── Tree ── */
QTreeWidget {{
    background: {C['surface_0']};
    border: 1px solid {C['border_subtle']};
    border-radius: 6px;
    color: {C['text_primary']};
    font-size: 12px;
    alternate-background-color: {C['surface_1']};
    outline: none;
    show-decoration-selected: 1;
}}
QTreeWidget::item {{ padding: 3px 6px; border-radius: 3px; }}
QTreeWidget::item:hover {{ background: {C['navy_50']}; }}
QTreeWidget::item:selected {{ background: {C['navy_700']}; color: #FFFFFF; }}
QHeaderView::section {{
    background: {C['surface_2']};
    color: {C['text_tertiary']};
    border: none; border-bottom: 1px solid {C['border_subtle']};
    padding: 6px 10px;
    font-size: 10px; font-weight: 700; letter-spacing: 0.8px;
}}

/* ── Progress bar ── */
QProgressBar {{
    background: {C['surface_2']}; border: none; border-radius: 0;
    height: 3px; text-align: center; color: transparent;
}}
QProgressBar::chunk {{ background: {C['navy_700']}; border-radius: 0; }}

/* ── Status bar ── */
QStatusBar {{
    background: {C['navy_900']};
    color: {C['navy_200']};
    border-top: 1px solid {C['navy_800']};
    font-size: 11px; padding: 0 6px; min-height: 26px;
}}
QStatusBar QLabel {{
    color: {C['navy_200']}; padding: 3px 10px; font-size: 11px;
}}

/* ── Checkbox ── */
QCheckBox {{ color: {C['text_secondary']}; font-size: 12px; spacing: 7px; }}
QCheckBox::indicator {{
    width: 15px; height: 15px; border-radius: 3px;
    border: 1px solid {C['border_mid']}; background: {C['surface_0']};
}}
QCheckBox::indicator:checked {{
    background: {C['navy_700']}; border-color: {C['navy_700']};
}}
QCheckBox:hover {{ color: {C['text_primary']}; }}

/* ── Splitter ── */
QSplitter::handle {{ background: {C['border_subtle']}; width: 1px; }}
QSplitter::handle:hover {{ background: {C['navy_400']}; }}

/* ── Form ── */
QFormLayout QLabel {{
    color: {C['text_secondary']}; font-size: 12px; font-weight: 500;
}}

/* ── MessageBox ── */
QMessageBox {{ background: {C['surface_0']}; color: {C['text_primary']}; }}
QMessageBox QLabel {{ background: transparent; color: {C['text_primary']}; }}
QMessageBox QPushButton {{ min-width: 80px; padding: 6px 16px; }}
"""


# ═══════════════════════════════════════════════════════════════════════════════
#  LOGO HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

LOGO_PATH = Path(_here) / "SBSI-Logo.png"

def _make_logo_pixmap(w: int = 240, h: int = 48) -> QPixmap:
    if LOGO_PATH.exists():
        px = QPixmap(str(LOGO_PATH))
        if not px.isNull():
            # Original scaling behavior, preserving transparency
            return px.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatio, 
                             Qt.TransformationMode.SmoothTransformation)
    
    # Fallback to standard SVG
    px = QPixmap(w, h)
    px.fill(Qt.GlobalColor.transparent)
    svg_data = b"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 240 48">
      <rect x="1" y="1" width="46" height="46" rx="6"
            fill="none" stroke="#378ADD" stroke-width="1" stroke-dasharray="3,2"/>
      <text x="24" y="19" font-family="'Segoe UI',sans-serif" font-size="9"
            font-weight="700" fill="#B5D4F4" text-anchor="middle" letter-spacing="1">YOUR</text>
      <text x="24" y="30" font-family="'Segoe UI',sans-serif" font-size="9"
            font-weight="700" fill="#B5D4F4" text-anchor="middle" letter-spacing="1">LOGO</text>
      <text x="24" y="40" font-family="'Segoe UI',sans-serif" font-size="7"
            font-weight="400" fill="#378ADD" text-anchor="middle">HERE</text>
      <line x1="58" y1="10" x2="58" y2="38" stroke="#185FA5" stroke-width="0.75"/>
      <text x="67" y="23" font-family="'Segoe UI',sans-serif" font-size="15"
            font-weight="700" fill="#FFFFFF" letter-spacing="0.5">SBSI</text>
      <text x="67" y="36" font-family="'Segoe UI',sans-serif" font-size="9"
            font-weight="400" fill="#85B7EB" letter-spacing="0.5">Scientific Biotech Specialties, Inc.</text>
      <line x1="198" y1="10" x2="198" y2="38" stroke="#185FA5" stroke-width="0.75"/>
      <text x="207" y="22" font-family="'Segoe UI',sans-serif" font-size="8.5"
            font-weight="600" fill="#85B7EB" letter-spacing="0.4">ASTM Parser</text>
      <text x="207" y="34" font-family="'Segoe UI',sans-serif" font-size="8"
            font-weight="400" fill="#378ADD" letter-spacing="0.3">v13.0</text>
    </svg>"""
    r = QSvgRenderer(svg_data)
    p = QPainter(px)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r.render(p)
    p.end()
    return px


def _logo(w: int = 240, h: int = 48) -> QPixmap:
    return _make_logo_pixmap(w, h)


def _logo_b64() -> str:
    """Returns the logo as a base64 string for embedding in HTML reports."""
    if LOGO_PATH.exists():
        try:
            return base64.b64encode(LOGO_PATH.read_bytes()).decode('utf-8')
        except Exception:
            pass
    return ""


# ═══════════════════════════════════════════════════════════════════════════════
#  SMALL HELPERS
# ═══════════════════════════════════════════════════════════════════════════════

class HRule(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.HLine)
        self.setFixedHeight(1)
        self.setStyleSheet(
            f"background:{C['border_subtle']}; border:none; margin:0;")


class VRule(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFrameShape(QFrame.Shape.VLine)
        self.setFixedWidth(1)
        self.setStyleSheet(
            f"background:{C['border_subtle']}; border:none; margin:0;")


class MetricCard(QWidget):
    def __init__(self, label: str, value="—", accent=None, parent=None):
        super().__init__(parent)
        self._accent = accent or C["navy_700"]
        self.setFixedHeight(58)
        self.setMinimumWidth(90)
        self.setStyleSheet(
            f"QWidget {{ background:{C['surface_0']};"
            f"border:1px solid {C['border_subtle']};"
            f"border-radius:6px; }}"
        )
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 7, 12, 7)
        lay.setSpacing(1)
        self.val_lbl = QLabel(str(value))
        self.val_lbl.setStyleSheet(
            f"color:{self._accent}; font-size:20px; font-weight:700;"
            f"background:transparent; border:none; padding:0;"
        )
        self.key_lbl = QLabel(label)
        self.key_lbl.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:9px; font-weight:700;"
            f"letter-spacing:0.9px; text-transform:uppercase;"
            f"background:transparent; border:none; padding:0;"
        )
        lay.addWidget(self.val_lbl)
        lay.addWidget(self.key_lbl)

    def set_value(self, v: str, accent: str = None):
        self.val_lbl.setText(str(v))
        c = accent or self._accent
        self.val_lbl.setStyleSheet(
            f"color:{c}; font-size:20px; font-weight:700;"
            f"background:transparent; border:none; padding:0;"
        )


class DBPill(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(24)
        self.setStyleSheet(
            f"QWidget {{ background:{C['navy_800']};"
            f"border:1px solid {C['navy_700']};"
            f"border-radius:12px; }}"
        )
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 0, 10, 0)
        lay.setSpacing(5)
        self.dot = QLabel("●")
        self.dot.setStyleSheet(
            f"color:{C['gray_400']}; font-size:7px;"
            f"background:transparent; border:none;")
        self.lbl = QLabel("Database: checking")
        self.lbl.setStyleSheet(
            f"color:{C['navy_200']}; font-size:11px;"
            f"background:transparent; border:none;")
        lay.addWidget(self.dot)
        lay.addWidget(self.lbl)

    def set_alive(self, alive: bool):
        if alive:
            self.dot.setStyleSheet(
                f"color:{C['teal_400']}; font-size:7px;"
                f"background:transparent; border:none;")
            self.lbl.setText("Database: connected")
            self.lbl.setStyleSheet(
                f"color:{C['green_100']}; font-size:11px;"
                f"background:transparent; border:none;")
        else:
            self.dot.setStyleSheet(
                f"color:{C['red_400']}; font-size:7px;"
                f"background:transparent; border:none;")
            self.lbl.setText("Database: offline")
            self.lbl.setStyleSheet(
                f"color:{C['red_100']}; font-size:11px;"
                f"background:transparent; border:none;")

    def set_checking(self):
        self.dot.setStyleSheet(
            f"color:{C['gray_400']}; font-size:7px;"
            f"background:transparent; border:none;")
        self.lbl.setText("Database: checking")
        self.lbl.setStyleSheet(
            f"color:{C['navy_200']}; font-size:11px;"
            f"background:transparent; border:none;")


# ═══════════════════════════════════════════════════════════════════════════════
#  SETTINGS
# ═══════════════════════════════════════════════════════════════════════════════

SETTINGS_FILE = Path(_here) / "db_config.json"
DEFAULT_SETTINGS: Dict[str, Any] = {
    "host": "localhost", "port": 3306,
    "user": "root", "password": "",
    "database": "machine_data",
    "machine_name": "",
}


def load_settings() -> dict:
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        except Exception:
            pass
    return dict(DEFAULT_SETTINGS)


def save_settings(data: dict):
    SETTINGS_FILE.write_text(
        json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# ═══════════════════════════════════════════════════════════════════════════════
#  WORKERS
# ═══════════════════════════════════════════════════════════════════════════════

class ParseWorker(QThread):
    finished = pyqtSignal(object)
    db_done  = pyqtSignal(object)
    db_error = pyqtSignal(str)
    error    = pyqtSignal(str)
    progress = pyqtSignal(int)

    def __init__(self, parser, source_type, source, db_config=None):
        super().__init__()
        self.parser = parser
        self.source_type = source_type
        self.source = source
        self.db_config = db_config or {}

    def run(self):
        try:
            self.progress.emit(10)
            if self.source_type == "text":
                r = self.parser.parse_text(self.source)
            elif self.source_type == "bytes":
                r = self.parser.parse_bytes(self.source)
            elif self.source_type == "file":
                r = self.parser.parse_file(self.source)
            elif self.source_type == "lines":
                r = self.parser.parse_lines(self.source)
            else:
                raise ValueError(f"Unknown source type: {self.source_type}")
            self.progress.emit(60)
            self.finished.emit(r)
            if self.db_config:
                try:
                    conn = astm_db_integration.get_connection(
                        host=self.db_config.get("host"),
                        port=int(self.db_config.get("port", 3306)),
                        user=self.db_config.get("user"),
                        password=self.db_config.get("password"),
                        database=self.db_config.get("database"),
                    )
                    ig = astm_db_integration.ASTMDBIntegrator(
                        conn,
                        instrument=self.db_config.get("machine_name") or None)
                    self.db_done.emit(ig.commit(r))
                except Exception as e:
                    self.db_error.emit(str(e))
            self.progress.emit(100)
        except Exception as e:
            self.error.emit(str(e))


class HeartbeatWorker(QThread):
    status = pyqtSignal(bool)

    def __init__(self, config):
        super().__init__()
        self.config = config

    def run(self):
        try:
            conn = astm_db_integration.get_connection(
                host=self.config.get("host"),
                port=int(self.config.get("port", 3306)),
                user=self.config.get("user"),
                password=self.config.get("password"),
                database=self.config.get("database"),
            )
            alive = conn.is_connected()
            conn.close()
            self.status.emit(alive)
        except Exception:
            self.status.emit(False)


# ═══════════════════════════════════════════════════════════════════════════════
#  SETTINGS DIALOG
# ═══════════════════════════════════════════════════════════════════════════════

class SettingsDialog(QDialog):
    def __init__(self, current: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Settings — SBSI ASTM Parser v13.0")
        self.setMinimumWidth(500)
        self.result_config = None
        self._build(current)

    def _groupbox_style(self) -> str:
        return (
            f"QGroupBox {{ background:{C['surface_0']};"
            f"border:1px solid {C['border_subtle']}; border-radius:8px;"
            f"margin-top:16px; padding:12px 14px 14px 14px;"
            f"font-size:10px; font-weight:700; color:{C['navy_700']};"
            f"letter-spacing:1px; }}"
            f"QGroupBox::title {{ subcontrol-origin:margin;"
            f"subcontrol-position:top left; left:12px; top:-1px;"
            f"padding:2px 8px; background:{C['surface_0']};"
            f"border-radius:4px; color:{C['navy_700']};"
            f"font-size:10px; font-weight:700; letter-spacing:1px; }}"
        )

    def _build(self, s: dict):
        root = QVBoxLayout(self)
        root.setSpacing(0)
        root.setContentsMargins(0, 0, 0, 0)

        # Header
        hdr = QWidget()
        hdr.setFixedHeight(64)
        hdr.setStyleSheet(
            f"background:{C['navy_900']};"
            f"border-bottom:1px solid {C['navy_800']};")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(20, 0, 20, 0)
        logo_lbl = QLabel()
        logo_lbl.setPixmap(_logo(220, 44))
        logo_lbl.setStyleSheet("background:transparent; border:none;")
        hl.addWidget(logo_lbl)
        hl.addStretch()
        t = QLabel("Application Settings")
        t.setStyleSheet(
            f"color:{C['navy_100']}; font-size:13px; font-weight:600;"
            f"background:transparent;")
        hl.addWidget(t)
        root.addWidget(hdr)

        inner = QVBoxLayout()
        inner.setSpacing(12)
        inner.setContentsMargins(24, 16, 24, 24)

        # Machine group
        mg = QGroupBox("Machine Identity")
        mg.setStyleSheet(self._groupbox_style())
        mf = QFormLayout(mg)
        mf.setSpacing(10)
        mf.setContentsMargins(14, 22, 14, 14)

        existing = s.get("machine_name", "")
        if "_" in existing:
            parts = existing.split("_", 1)  # split on FIRST underscore only
            mname_display = parts[0]
            serial_display = parts[1]
        else:
            mname_display = existing
            serial_display = ""

        self.e_mname = QLineEdit(mname_display)
        self.e_serial = QLineEdit(serial_display)


        self.e_mname.setPlaceholderText("e.g. Pentra C400")
        self.e_serial.setPlaceholderText("e.g. SN-12345")
        mf.addRow("Machine name:", self.e_mname)
        mf.addRow("Serial number:", self.e_serial)
        inner.addWidget(mg)

        note = QLabel(
            "Machine name must match specimen.instrument in the database exactly. "
            "Stored locally and reused every session.")
        note.setWordWrap(True)
        note.setStyleSheet(
            f"color:{C['amber_800']}; font-size:11px;"
            f"background:{C['surface_1']}; border:1px solid {C['border_subtle']};"
            f"border-radius:5px; padding:8px 12px;")
        inner.addWidget(note)

        # DB group
        dg = QGroupBox("Database Connection")
        dg.setStyleSheet(self._groupbox_style())
        df = QFormLayout(dg)
        df.setSpacing(10)
        df.setContentsMargins(14, 22, 14, 14)
        self.e_host = QLineEdit(s.get("host", "localhost"))
        self.e_port = QLineEdit(str(s.get("port", 3306)))
        self.e_user = QLineEdit(s.get("user", "root"))
        self.e_pass = QLineEdit(s.get("password", ""))
        self.e_pass.setEchoMode(QLineEdit.EchoMode.Password)
        self.e_db = QLineEdit(s.get("database", "machine_data"))
        df.addRow("Host:", self.e_host)
        df.addRow("Port:", self.e_port)
        df.addRow("User:", self.e_user)
        df.addRow("Password:", self.e_pass)
        df.addRow("Database:", self.e_db)
        inner.addWidget(dg)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(
            f"color:{C['text_secondary']}; font-size:12px; padding:4px 0;")
        inner.addWidget(self.status_lbl)

        inner.addWidget(HRule())

        btns = QHBoxLayout()
        cancel = QPushButton("Cancel")
        cancel.setObjectName("btnGhost")
        cancel.clicked.connect(self.reject)
        btns.addWidget(cancel)
        btns.addStretch()

        save = QPushButton("Save and test connection")
        save.setStyleSheet(
            f"background:{C['navy_800']}; border:1px solid {C['navy_900']};"
            f"color:#FFFFFF; font-weight:600; padding:7px 18px;"
            f"border-radius:5px; font-size:13px;"
        )
        save.clicked.connect(self._save)
        btns.addWidget(save)
        inner.addLayout(btns)

        root.addLayout(inner)

    def _save(self):
        self.status_lbl.setText("Testing connection…")
        self.status_lbl.setStyleSheet(
            f"color:{C['navy_700']}; font-size:12px; padding:4px 0;")
        QApplication.processEvents()
        try:
            mname_raw = self.e_mname.text().strip()
            serial_raw = self.e_serial.text().strip()
            
            if mname_raw and serial_raw:
                combined_mname = f"{mname_raw}_{serial_raw}"
            else:
                combined_mname = mname_raw or serial_raw

            cfg = {
                "host": self.e_host.text().strip(),
                "port": int(self.e_port.text().strip()),
                "user": self.e_user.text().strip(),
                "password": self.e_pass.text(),
                "database": self.e_db.text().strip(),
                # Save combined display value and the serial separately
                "machine_name": combined_mname or "",
                "machine_serial": serial_raw or "",
            }

            conn = astm_db_integration.get_connection(
                host=cfg["host"], port=cfg["port"],
                user=cfg["user"], password=cfg["password"],
                database=cfg["database"],
            )
            conn.close()
            save_settings(cfg)
            self.result_config = cfg
            self.status_lbl.setText("Connection verified — settings saved.")
            self.status_lbl.setStyleSheet(
                f"color:{C['green_800']}; font-size:12px;"
                f"background:{C['green_50']}; border:1px solid {C['green_100']};"
                f"border-radius:5px; padding:8px 12px;")
            QApplication.processEvents()
            QTimer.singleShot(800, self.accept)
        except Exception as exc:
            self.status_lbl.setText(f"Connection failed: {exc}")
            self.status_lbl.setStyleSheet(
                f"color:{C['red_800']}; font-size:12px;"
                f"background:{C['red_50']}; border:1px solid {C['red_100']};"
                f"border-radius:5px; padding:8px 12px;")


# ═══════════════════════════════════════════════════════════════════════════════
#  HEADER BAR
# ═══════════════════════════════════════════════════════════════════════════════

class HeaderBar(QWidget):
    settings_requested = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(58)
        self.setStyleSheet(
            f"QWidget {{ background:{C['navy_900']};"
            f"border-bottom:1px solid {C['navy_800']}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(18, 0, 16, 0)
        lay.setSpacing(16)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(_logo(240, 48))
        logo_lbl.setToolTip(
            "Scientific Biotech Specialties, Inc. — ASTM Universal Parser v13.0")
        logo_lbl.setStyleSheet("background:transparent; border:none;")
        lay.addWidget(logo_lbl)

        lay.addWidget(VRule())

        self.instrument_lbl = QLabel("Instrument: not configured")
        self.instrument_lbl.setStyleSheet(
            f"color:{C['navy_200']}; font-size:11px;"
            f"background:transparent; border:none;")
        lay.addWidget(self.instrument_lbl)

        lay.addStretch()

        self.db_pill = DBPill()
        lay.addWidget(self.db_pill)

        lay.addWidget(VRule())

        settings_btn = QPushButton("Settings")
        settings_btn.setObjectName("btnHeaderSettings")
        settings_btn.clicked.connect(self.settings_requested)
        lay.addWidget(settings_btn)

    def set_instrument(self, name: str, serial: str):
        if name or serial:
            parts = [p for p in [name, serial] if p]
            self.instrument_lbl.setText(f"Instrument: {' · '.join(parts)}")
            self.instrument_lbl.setStyleSheet(
                f"color:{C['navy_100']}; font-size:11px; font-weight:500;"
                f"background:transparent; border:none;")
        else:
            self.instrument_lbl.setText("Instrument: not configured")
            self.instrument_lbl.setStyleSheet(
                f"color:{C['navy_200']}; font-size:11px;"
                f"background:transparent; border:none;")


# ═══════════════════════════════════════════════════════════════════════════════
#  TOOLBAR
# ═══════════════════════════════════════════════════════════════════════════════

class ToolBar(QWidget):
    open_file_clicked = pyqtSignal()
    parse_clicked = pyqtSignal()
    clear_clicked = pyqtSignal()
    export_json_clicked = pyqtSignal()
    export_csv_clicked = pyqtSignal()
    strict_changed = pyqtSignal(bool)
    partial_changed = pyqtSignal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(50)
        self.setStyleSheet(
            f"QWidget {{ background:{C['surface_1']};"
            f"border-bottom:1px solid {C['border_subtle']}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 0, 14, 0)
        lay.setSpacing(6)

        # Explicit inline styles guarantee white text on dark buttons
        btn_open = QPushButton("Open file")
        btn_open.setFixedHeight(32)
        btn_open.setStyleSheet(
            f"background:{C['navy_800']}; border:1px solid {C['navy_900']};"
            f"color:#FFFFFF; font-weight:600; padding:0 18px;"
            f"border-radius:5px; font-size:12px;"
        )
        btn_open.clicked.connect(self.open_file_clicked)

        btn_parse = QPushButton("Parse")
        btn_parse.setFixedHeight(32)
        btn_parse.setStyleSheet(
            f"background:{C['teal_600']}; border:1px solid {C['teal_800']};"
            f"color:#FFFFFF; font-weight:600; padding:0 18px;"
            f"border-radius:5px; font-size:12px;"
        )
        btn_parse.clicked.connect(self.parse_clicked)

        btn_clear = QPushButton("Clear")
        btn_clear.setObjectName("btnDanger")
        btn_clear.setFixedHeight(32)
        btn_clear.clicked.connect(self.clear_clicked)

        lay.addWidget(btn_open)
        lay.addWidget(btn_parse)
        lay.addWidget(btn_clear)

        lay.addWidget(VRule())

        self.strict_cb = QCheckBox("Strict mode")
        self.partial_cb = QCheckBox("Emit partial")
        self.partial_cb.setChecked(True)
        self.strict_cb.setStyleSheet(
            f"color:{C['text_secondary']}; background:transparent;")
        self.partial_cb.setStyleSheet(
            f"color:{C['text_secondary']}; background:transparent;")
        self.strict_cb.toggled.connect(self.strict_changed)
        self.partial_cb.toggled.connect(self.partial_changed)
        lay.addWidget(self.strict_cb)
        lay.addWidget(self.partial_cb)

        lay.addStretch()

        export_actions = [
            ("Export JSON", self.export_json_clicked),
            ("Export CSV", self.export_csv_clicked)
        ]
        for label, sig in export_actions:
            b = QPushButton(label)
            b.setObjectName("btnGhost")
            b.setFixedHeight(32)
            b.clicked.connect(sig)
            lay.addWidget(b)


# ═══════════════════════════════════════════════════════════════════════════════
#  STATS BAR
# ═══════════════════════════════════════════════════════════════════════════════

class StatsBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(74)
        self.setStyleSheet(
            f"QWidget {{ background:{C['surface_1']};"
            f"border-bottom:1px solid {C['border_subtle']}; }}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 14, 8)
        lay.setSpacing(8)

        self.c_msgs = MetricCard("Messages",  "—", C["navy_700"])
        self.c_records = MetricCard("Records",   "—", C["text_secondary"])
        self.c_results = MetricCard("Results",   "—", C["teal_600"])
        self.c_critical = MetricCard("Critical",  "—", C["text_tertiary"])
        self.c_skipped = MetricCard("Skipped",   "—", C["text_tertiary"])
        for card in self._cards():
            lay.addWidget(card)

        lay.addSpacing(8)
        lay.addWidget(VRule())
        lay.addSpacing(8)

        self.status_lbl = QLabel(
            "Ready — open a file or paste ASTM data to begin.")
        self.status_lbl.setWordWrap(True)
        self.status_lbl.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:11px; font-style:italic;"
            f"background:transparent; border:none;")
        lay.addWidget(self.status_lbl, stretch=1)

    def _cards(self):
        return [self.c_msgs, self.c_records, self.c_results,
                self.c_critical, self.c_skipped]

    def reset(self):
        for c in self._cards():
            c.set_value("—")
        self.status_lbl.setText(
            "Ready — open a file or paste ASTM data to begin.")
        self.status_lbl.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:11px; font-style:italic;"
            f"background:transparent; border:none;")

    def update_parse(self, n_msgs, n_records, n_results, n_critical):
        self.c_msgs.set_value(str(n_msgs), C["navy_700"])
        self.c_records.set_value(str(n_records), C["text_secondary"])
        self.c_results.set_value(str(n_results), C["teal_600"])
        cc = C["red_600"] if n_critical else C["text_tertiary"]
        self.c_critical.set_value(str(n_critical), cc)
        suf = f"  ·  {n_critical} critical alert(s)" if n_critical else ""
        self.status_lbl.setText(
            f"Parsed {n_msgs} message(s), {n_records} records, "
            f"{n_results} results{suf}.")
        tc = C["red_600"] if n_critical else C["teal_600"]
        self.status_lbl.setStyleSheet(
            f"color:{tc}; font-size:11px; font-weight:500;"
            f"background:transparent; border:none;")

    def update_skipped(self, n: int):
        c = C["amber_600"] if n else C["text_tertiary"]
        self.c_skipped.set_value(str(n), c)


# ═══════════════════════════════════════════════════════════════════════════════
#  INPUT PANEL
# ═══════════════════════════════════════════════════════════════════════════════

class InputPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"QWidget {{ background:{C['surface_1']}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 6, 12)
        lay.setSpacing(8)

        lbl = QLabel("ASTM Raw Input")
        lbl.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:10px; font-weight:700;"
            f"letter-spacing:1px; background:transparent; border:none;")
        lay.addWidget(lbl)

        self.text_edit = QTextEdit()
        self.text_edit.setPlaceholderText(
            "Paste ASTM data here, or use Open file above.\n\n"
        )
        lay.addWidget(self.text_edit)

        footer = QLabel(
            "Scientific Biotech Specialties, Inc.  ·  ASTM Universal Parser v13.0")
        footer.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:10px;"
            f"background:transparent; border:none; padding:2px 0;")
        lay.addWidget(footer)


# ═══════════════════════════════════════════════════════════════════════════════
#  OUTPUT PANEL
# ═══════════════════════════════════════════════════════════════════════════════

class OutputPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setStyleSheet(f"QWidget {{ background:{C['surface_0']}; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 12, 12, 12)
        lay.setSpacing(8)

        lbl = QLabel("Parse Output")
        lbl.setStyleSheet(
            f"color:{C['text_tertiary']}; font-size:10px; font-weight:700;"
            f"letter-spacing:1px; background:transparent; border:none;")
        lay.addWidget(lbl)

        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Property", "Value"])
        self.tree.setAlternatingRowColors(True)
        self.tree.setIndentation(16)
        self.tabs.addTab(self.tree, "Tree view")

        self.json_edit = QTextEdit()
        self.json_edit.setReadOnly(True)
        self.json_edit.setFont(QFont("Cascadia Code", 11))
        self.tabs.addTab(self.json_edit, "JSON")

        self.summary_edit = QTextEdit()
        self.summary_edit.setReadOnly(True)
        self.tabs.addTab(self.summary_edit, "Summary")

        self.flat_edit = QTextEdit()
        self.flat_edit.setReadOnly(True)
        self.flat_edit.setFont(QFont("Cascadia Code", 10))
        self.tabs.addTab(self.flat_edit, "Flat results")

        # Clinical report — white bg for rendered HTML
        self.report_edit = QTextEdit()
        self.report_edit.setReadOnly(True)
        self.report_edit.setStyleSheet(
            "QTextEdit { background:#FFFFFF; border:1px solid #D0DCE9;"
            "border-radius:6px; padding:0; color:#0D1B2A; }")
        self.tabs.addTab(self.report_edit, "Clinical report")

    def clear_all(self):
        self.tree.clear()
        self.json_edit.clear()
        self.summary_edit.clear()
        self.flat_edit.clear()
        self.report_edit.clear()


# ═══════════════════════════════════════════════════════════════════════════════
#  CLINICAL REPORT BUILDER  — matches the mockup screenshot exactly
# ═══════════════════════════════════════════════════════════════════════════════

class ReportBuilder:

    FLAG_MAP = {
        "H":   ("High",          "warn"),
        "HH":  ("Critical high", "crit"),
        "L":   ("Low",           "warn"),
        "LL":  ("Critical low",  "crit"),
        "CC":  ("Critical",      "crit"),
        "AA":  ("Critical",      "crit"),
        "A":   ("Abnormal",      "warn"),
        "N":   ("Normal",        "ok"),
        "POS": ("Positive",      "crit"),
        "NEG": ("Negative",      "ok"),
        "DET": ("Detected",      "crit"),
        "ND":  ("Not detected",  "ok"),
    }
    STATUS_MAP = {
        "F": "Final", "P": "Preliminary", "C": "Corrected",
        "R": "Result entered", "S": "Partial", "X": "Cancelled",
        "I": "In progress", "A": "Aborted", "N": "Not performed",
        "D": "Deleted", "W": "Waived",
    }
    SEX_MAP = {"M": "Male", "F": "Female", "U": "Unknown", "O": "Other"}
    MANUF_MAP = {
        "sysmex": "Sysmex", "sysmex_ca": "Sysmex CA", "roche": "Roche",
        "abbott": "Abbott", "beckman": "Beckman Coulter", "mindray": "Mindray",
        "siemens": "Siemens", "ortho": "Ortho Clinical", "biorad": "Bio-Rad",
        "snibe": "Snibe", "tosoh": "Tosoh", "stago": "Stago",
        "diasorin": "DiaSorin", "quidel": "Quidel", "biomerieux": "bioMerieux",
        "werfen": "Werfen", "horiba": "Horiba",
        "nihon_kohden": "Nihon Kohden", "generic": "Generic Analyzer",
    }

    # ── CSS — reproduces the mockup design precisely ──────────────────────────
    CSS = """
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{
  font-family:'Segoe UI','SF Pro Text','Helvetica Neue',sans-serif;
  font-size:11.5pt;color:#0D1B2A;background:#FFFFFF;
}
.page{max-width:100%;background:#FFFFFF}

/* ─ Report header ─ */
.rpt-head{
  background:#042C53;
  padding:20px 28px 18px;
  display:flex;justify-content:space-between;
  align-items:flex-start;gap:20px;
}
.head-left{display:flex;align-items:center;gap:16px}
.logo-box{
  width:54px;height:54px;
  border:1.5px dashed #378ADD;border-radius:6px;
  flex-shrink:0;display:flex;flex-direction:column;
  align-items:center;justify-content:center;gap:3px;
}
.logo-box .lb1{font-size:10px;font-weight:700;color:#B5D4F4;letter-spacing:1px}
.logo-box .lb2{font-size:7px;color:#378ADD;letter-spacing:0.5px}
.org h1{font-size:15pt;font-weight:700;color:#FFFFFF;letter-spacing:0.2px}
.org p{font-size:9.5pt;color:#85B7EB;margin-top:4px;letter-spacing:0.2px}
.head-right{text-align:right;padding-top:2px}
.head-right .meta-row{
  display:flex;justify-content:flex-end;gap:6px;
  margin-bottom:3px;font-size:10pt;
}
.meta-key{color:#85B7EB;font-weight:400}
.meta-val{color:#E6F1FB;font-weight:500}

/* ─ Sub bar ─ */
.sub-bar{
  background:#0C447C;padding:9px 28px;
  display:flex;justify-content:space-between;align-items:center;
}
.sub-bar-left{
  font-size:9.5pt;font-weight:700;color:#FFFFFF;
  letter-spacing:1.2px;text-transform:uppercase;
  line-height:1.3;
}
.sub-bar-right{font-size:9.5pt;color:#B5D4F4}
.sub-bar-right strong{color:#E6F1FB;font-weight:600}

/* ─ Summary bar ─ */
.summary-bar{
  background:#F4F7FA;border-bottom:1px solid #D0DCE9;
  padding:10px 28px;
  display:flex;flex-wrap:wrap;gap:8px;align-items:center;
}
.sum-label{
  font-size:9.5pt;font-weight:600;color:#3D5470;
  margin-right:4px;letter-spacing:0.3px;
}
/* pill style matches mockup screenshot exactly */
.pill{
  display:inline-flex;align-items:center;gap:5px;
  padding:4px 12px;border-radius:20px;
  font-size:9.5pt;font-weight:500;border:1px solid;
  line-height:1;
}
.pill-dot{
  width:7px;height:7px;border-radius:50%;
  display:inline-block;flex-shrink:0;border:1px solid;
}
/* blue info */
.p-info{background:#E6F1FB;color:#0C447C;border-color:#85B7EB}
.p-info .pill-dot{background:#4A90D9;border-color:#2472C8}
/* red critical */
.p-crit{background:#FCEBEB;color:#791F1F;border-color:#F09595}
.p-crit .pill-dot{background:#E24B4A;border-color:#A32D2D}
/* amber warn */
.p-warn{background:#FAEEDA;color:#633806;border-color:#EF9F27}
.p-warn .pill-dot{background:#EF9F27;border-color:#854F0B}
/* green ok */
.p-ok{background:#EAF3DE;color:#27500A;border-color:#97C459}
.p-ok .pill-dot{background:#97C459;border-color:#3B6D11}

/* ─ Content ─ */
.content{padding:20px 28px 28px}

/* ─ Section label ─ */
.sec-lbl{
  font-size:8.5pt;font-weight:700;color:#3D5470;
  letter-spacing:1.2px;text-transform:uppercase;
  margin:16px 0 10px;
  display:flex;align-items:center;gap:10px;
}
.sec-lbl::after{content:'';flex:1;height:1px;background:#D0DCE9}

/* ─ Patient card ─ */
.pat-card{
  border:1px solid #D0DCE9;border-radius:8px;
  padding:14px 18px 13px;margin-bottom:16px;
  background:#FFFFFF;
}
.pat-name{
  font-size:14pt;font-weight:600;color:#042C53;
  margin-bottom:10px;letter-spacing:0.1px;
}
.chips{display:flex;flex-wrap:wrap;gap:6px}
.chip{
  background:#F4F7FA;border:1px solid #D0DCE9;
  border-radius:6px;padding:4px 11px;
  font-size:9.5pt;color:#3D5470;
}
.chip b{color:#0D1B2A;font-weight:500}

/* ─ Order block ─ */
.ord-block{
  border:1px solid #D0DCE9;border-radius:8px;
  margin-bottom:16px;overflow:hidden;background:#FFFFFF;
}
.ord-hdr{
  background:#F4F7FA;padding:9px 16px;
  border-bottom:1px solid #D0DCE9;
  display:flex;align-items:center;gap:10px;flex-wrap:wrap;
}
.ord-check{
  width:14px;height:14px;border:1px solid #A8BDD4;
  border-radius:3px;flex-shrink:0;background:#FFFFFF;
  display:inline-block;
}
.ord-title{font-size:11pt;font-weight:600;color:#0C447C}
.ord-chip{
  background:#FFFFFF;border:1px solid #D0DCE9;border-radius:5px;
  padding:3px 10px;font-size:9.5pt;color:#3D5470;
}
.ord-chip b{color:#0D1B2A;font-weight:500}
.ord-meta{
  padding:7px 16px;border-bottom:1px solid #EAF0F6;
  display:flex;flex-wrap:wrap;gap:24px;
}
.ord-meta span{font-size:9.5pt;color:#7A90A8}
.ord-meta b{color:#3D5470;font-weight:500}

/* ─ Results table ─ */
table.rt{
  width:100%;border-collapse:collapse;
  table-layout:fixed;font-size:10.5pt;
}
table.rt th{
  background:#0C447C;color:rgba(230,241,251,0.88);
  padding:8px 12px;text-align:left;
  font-size:8.5pt;font-weight:600;
  letter-spacing:0.9px;text-transform:uppercase;border:none;
}
table.rt td{
  padding:9px 12px;border-bottom:1px solid #EAF0F6;
  vertical-align:middle;color:#0D1B2A;
}
table.rt tr:last-child td{border-bottom:none}
table.rt tr:nth-child(even) td{background:#FAFBFD}
table.rt tr.crit-row td{
  background:#FCEBEB !important;
  border-left:3px solid #E24B4A;
}
table.rt tr.warn-row td{
  background:#FAEEDA !important;
  border-left:3px solid #BA7517;
}
table.rt tr.cmt-row td{
  background:#F4F7FA;font-size:9.5pt;
  color:#3D5470;font-style:italic;
  border-bottom:1px dashed #D0DCE9;
}

/* ─ Flag badges ─ */
.f-ok  {background:#EAF3DE;color:#27500A;border:1px solid #97C459;
        border-radius:20px;padding:2px 10px;font-size:9pt;
        font-weight:500;white-space:nowrap;display:inline-block}
.f-warn{background:#FAEEDA;color:#633806;border:1px solid #EF9F27;
        border-radius:20px;padding:2px 10px;font-size:9pt;
        font-weight:500;white-space:nowrap;display:inline-block}
.f-crit{background:#FCEBEB;color:#791F1F;border:1px solid #F09595;
        border-radius:20px;padding:2px 10px;font-size:9pt;
        font-weight:500;white-space:nowrap;display:inline-block}
.f-none{color:#7A90A8;font-size:9pt}

/* ─ Inline badges (critical tag on test name) ─ */
.b-crit{background:#FCEBEB;color:#791F1F;border:1px solid #F09595;
        border-radius:20px;padding:1px 8px;font-size:8.5pt;
        font-weight:500;margin-left:6px;display:inline-block}
.b-ghost{background:#FAEEDA;color:#633806;border:1px solid #EF9F27;
         border-radius:20px;padding:1px 8px;font-size:8.5pt;
         font-weight:500;margin-left:6px;display:inline-block}
.b-empty{background:#EAF0F6;color:#3D5470;border:1px solid #A8BDD4;
         border-radius:20px;padding:1px 8px;font-size:8.5pt;
         font-weight:500;margin-left:6px;display:inline-block}

/* ─ Status ─ */
.s-F{color:#3B6D11;font-weight:500;font-size:10pt}
.s-P{color:#854F0B;font-weight:500;font-size:10pt}
.s-C{color:#185FA5;font-weight:500;font-size:10pt}
.s-X{color:#888780;font-size:10pt}

/* ─ Value (monospace) ─ */
.val{font-family:'Cascadia Code','Consolas','Courier New',monospace;
     font-size:11pt;font-weight:600}
.v-crit{color:#A32D2D}
.v-warn{color:#854F0B}
.v-ok  {color:#0D1B2A}

/* ─ Notice ─ */
.notice{
  border:1px solid #D0DCE9;border-radius:6px;
  padding:8px 14px;margin:10px 0;background:#F4F7FA;
  display:flex;align-items:flex-start;gap:8px;
}
.notice-box{
  width:14px;height:14px;border:1px solid #A8BDD4;
  border-radius:3px;background:#FFFFFF;flex-shrink:0;
  margin-top:1px;
}
.notice p{font-size:9.5pt;color:#3D5470;line-height:1.5}

/* ─ Orphan / no data ─ */
.orphan{color:#A32D2D;font-weight:600;font-size:10pt;padding:6px 0}
.no-data{color:#7A90A8;font-style:italic;font-size:10pt;padding:6px 0}

/* ─ Footer ─ */
.rpt-footer{
  background:#F4F7FA;border-top:1px solid #D0DCE9;
  padding:11px 28px;
  display:flex;justify-content:space-between;align-items:center;
}
.rpt-footer p{font-size:9.5pt;color:#7A90A8;line-height:1.6}
.rpt-footer strong{color:#3D5470;font-weight:500}
</style>
"""

    @staticmethod
    def _he(t: Any) -> str:
        return (str(t)
                .replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace('"', "&quot;"))

    @staticmethod
    def _dt(s: Optional[str]) -> str:
        if not s:
            return "—"
        try:
            fmt = "%Y-%m-%dT%H:%M:%S" if "T" in s else "%Y-%m-%d"
            dt = datetime.strptime(s, fmt)
            return (dt.strftime("%d %b %Y  %I:%M %p")
                    if "T" in s else dt.strftime("%d %b %Y"))
        except ValueError:
            return s

    @staticmethod
    def _name(nd: Optional[dict]) -> str:
        if not nd:
            return "Unknown patient"
        r = " ".join(
            nd.get(k, "") for k in ("title", "first", "middle", "last", "suffix")
            if nd.get(k))
        return r or "Unknown patient"

    @staticmethod
    def _ref(res: dict) -> str:
        n = res.get("ref_range_normal")
        if n:
            c = res.get("ref_range_critical")
            return f"Normal: {n}  ·  Critical: {c}" if c else n
        raw = res.get("reference_range")
        lo = res.get("ref_lo")
        hi = res.get("ref_hi")
        if raw:
            return raw
        if lo is not None and hi is not None:
            return f"{lo} – {hi}"
        if lo is not None:
            return f">= {lo}"
        if hi is not None:
            return f"<= {hi}"
        return "—"

    def _pill(self, cls: str, dot_cls: str, text: str) -> str:
        return (f"<span class='pill {cls}'>"
                f"<span class='pill-dot {dot_cls}'></span>"
                f"{self._he(text)}</span>")

    def build(self, output: "ParseOutput") -> str:
        he = self._he
        manuf = self.MANUF_MAP.get(output.manufacturer, output.manufacturer.title())
        now = datetime.now().strftime("%d %b %Y  %I:%M %p")
        flat = output.all_results()
        n_tot = len(flat)
        n_crit = sum(1 for r in flat if r.get("critical_alert"))
        n_ghost = sum(1 for r in flat
                      if r.get("completeness_status") == "NO_IDENTIFIER")
        n_emp = sum(1 for r in flat
                    if r.get("completeness_status") == "EMPTY_RESULT")
        n_abn = sum(1 for r in flat
                    if r.get("abnormal_flag")
                    and not r.get("critical_alert")
                    and r.get("abnormal_flag", "").upper() not in ("N", "NEG", "ND"))

        b64_logo = _logo_b64()
        logo_html = f"<img src='data:image/png;base64,{b64_logo}' class='logo-img'>" if b64_logo else ""

        p: List[str] = [
            f"<html><head><meta charset='utf-8'>{self.CSS}</head>"
            f"<body><div class='page'>"
        ]

        # ── Report header ──────────────────────────────────────────────────
        rpt_id = datetime.now().strftime("RPT-%Y-%m-%d-%H%M")

        p.append(f"""
        <div class='rpt-head'>

          <!-- LEFT SIDE -->
          <div class='head-left'>
            <div class='org'>
              <h1>Scientific Biotech Specialties, Inc.</h1>
              <p>Clinical Laboratory Division &middot; ASTM Universal Parser v13.0</p>
            </div>
          </div>

          <!-- RIGHT SIDE -->
          <div class='head-right'>

            <div class='meta-row'>
              <span class='meta-key'>Report type</span>
              <span class='meta-val'>Clinical Results</span>
            </div>

            <div class='meta-row'>
              <span class='meta-key'>Generated</span>
              <span class='meta-val'>{now}</span>
            </div>

            <div class='meta-row'>
              <span class='meta-key'>Analyzer</span>
              <span class='meta-val'>{he(manuf)}</span>
            </div>

          </div>
        </div>

        <div class='sub-bar'>
          <div class='sub-bar-left'>
            Laboratory Results<br>Report
          </div>

          <div class='sub-bar-right'>
            <strong>Report ID</strong> &nbsp; {rpt_id}
          </div>
        </div>
        """)

        # ── Summary bar — pill design matching the mockup ──────────────────
        pills = [self._pill("p-info", "pill-dot", f"{n_tot} results")]
        if n_crit:
            pills.append(self._pill("p-crit", "pill-dot", f"{n_crit} critical alerts"))
        else:
            pills.append(self._pill("p-ok", "pill-dot", "No critical alerts"))
        if n_abn:
            pills.append(self._pill("p-warn", "pill-dot", f"{n_abn} abnormal"))
        if n_ghost:
            pills.append(self._pill("p-warn", "pill-dot", f"{n_ghost} ghost data"))
        else:
            pills.append(self._pill("p-ok", "pill-dot", "No ghost data"))
        if n_emp:
            pills.append(self._pill("p-warn", "pill-dot", f"{n_emp} empty results"))
        else:
            pills.append(self._pill("p-ok", "pill-dot", "No empty results"))

        p.append(
            f"<div class='summary-bar'>"
            f"<span class='sum-label'>Summary</span>"
            f"{''.join(pills)}"
            f"</div>"
        )

        p.append("<div class='content'>")

        if not output.messages:
            p.append("<p class='no-data'>No messages found in this ASTM stream.</p>")
        else:
            for mi, msg in enumerate(output.messages, 1):
                partial = msg.get("partial", False)
                p.append(
                    f"<div class='sec-lbl'>Patient record"
                    + ("  &ndash;  Partial" if partial else "")
                    + "</div>"
                )
                patients = msg.get("patients", [])
                if not patients:
                    p.append("<p class='no-data'>No patient records.</p>")
                    continue

                for pat in patients:
                    synthetic = pat.get("synthetic", False)
                    p.append("<div class='pat-card'>")
                    if synthetic:
                        p.append(
                            "<div class='orphan'>"
                            "No patient record — orphan results</div>")
                    else:
                        pname = self._name(pat.get("name"))
                        pid = pat.get("patient_id") or "—"
                        pdob = self._dt(pat.get("birthdate"))
                        psex = self.SEX_MAP.get(
                            (pat.get("sex") or "").upper(),
                            pat.get("sex") or "—")
                        loc = pat.get("location") or ""
                        ppid = pat.get("practice_pid") or ""
                        phys = pat.get("attending_physician") or ""

                        # Compute age if DOB available
                        age_str = ""
                        try:
                            dob_raw = pat.get("birthdate", "")
                            if dob_raw:
                                dfmt = "%Y-%m-%dT%H:%M:%S" if "T" in dob_raw else "%Y-%m-%d"
                                dob_dt = datetime.strptime(dob_raw, dfmt)
                                today = datetime.now()
                                age = (today - dob_dt).days // 365
                                age_str = str(age)
                        except Exception:
                            pass

                        p.append(
                            f"<div class='pat-name'>{he(pname)}</div>")
                        chips = [
                            f"<span class='chip'><b>Patient ID</b> &nbsp;{he(pid)}</span>",
                            f"<span class='chip'><b>DOB</b> &nbsp;{he(pdob)}</span>",
                        ]
                        if age_str:
                            chips.append(
                                f"<span class='chip'><b>Age</b> &nbsp;{he(age_str)}</span>")
                        chips.append(
                            f"<span class='chip'><b>Sex</b> &nbsp;{he(psex)}</span>")
                        if phys:
                            chips.append(
                                f"<span class='chip'><b>Physician</b> &nbsp;{he(phys)}</span>")
                        if ppid:
                            chips.append(
                                f"<span class='chip'><b>Practice ID</b> &nbsp;{he(ppid)}</span>")
                        if loc:
                            chips.append(
                                f"<span class='chip'><b>Location</b> &nbsp;{he(loc)}</span>")
                        p.append(f"<div class='chips'>{''.join(chips)}</div>")

                    for c in pat.get("comments", []):
                        t = c.get("text", "")
                        if t:
                            p.append(
                                f"<div class='notice'>"
                                f"<div class='notice-box'></div>"
                                f"<p>{he(t)}</p></div>")
                    p.append("</div>")  # pat-card

                    for oi, order in enumerate(pat.get("orders", []), 1):
                        syn = order.get("synthetic", False)
                        sid = order.get("sample_id") or "—"
                        pan = order.get("test_code") or "—"
                        cdt = self._dt(order.get("collection_dt"))
                        rdt = self._dt(order.get("specimen_received_dt"))
                        pdt = self._dt(order.get("results_reported_dt"))
                        pri = order.get("priority") or ""
                        rtyp = order.get("report_type") or ""
                        phys2 = order.get("ordering_physician") or ""

                        # Section label per order
                        p.append(
                            f"<div class='sec-lbl'>"
                            f"Order {oi}"
                            + (f" &nbsp;&mdash;&nbsp; {he(pan)}" if pan and pan != "—" else "")
                            + "</div>"
                        )

                        p.append("<div class='ord-block'>")
                        if syn:
                            p.append(
                                "<div class='ord-hdr'>"
                                "<span class='orphan'>"
                                "No order record — orphan results</span>"
                                "</div>")
                        else:
                            chips_o = (
                                f"<span class='ord-chip'>"
                                f"Specimen: <b>{he(sid)}</b></span>"
                                f"<span class='ord-chip'>"
                                f"Panel: <b>{he(pan)}</b></span>"
                                + (f"<span class='ord-chip'>"
                                   f"Priority: <b>{he(pri)}</b></span>"
                                   if pri else "")
                                + (f"<span class='ord-chip'>{he(rtyp)}</span>"
                                   if rtyp else "")
                            )
                            p.append(
                                f"<div class='ord-hdr'>"
                                f"<span class='ord-check'></span>"
                                f"<span class='ord-title'>Order {oi}</span>"
                                f"{chips_o}</div>"
                            )
                            meta = []
                            if cdt != "—":
                                meta.append(
                                    f"<span><b>Collected</b> &nbsp;{he(cdt)}</span>")
                            if rdt != "—":
                                meta.append(
                                    f"<span><b>Received</b> &nbsp;{he(rdt)}</span>")
                            if pdt != "—":
                                meta.append(
                                    f"<span><b>Reported</b> &nbsp;{he(pdt)}</span>")
                            if phys2:
                                meta.append(
                                    f"<span><b>Physician</b> &nbsp;{he(phys2)}</span>")
                            if meta:
                                p.append(
                                    f"<div class='ord-meta'>"
                                    f"{''.join(meta)}</div>")

                        for c in order.get("comments", []):
                            t = c.get("text", "")
                            if t:
                                p.append(
                                    f"<div class='notice' style='margin:4px 0'>"
                                    f"<div class='notice-box'></div>"
                                    f"<p>{he(t)}</p></div>")

                        results = order.get("results", [])
                        if not results:
                            p.append(
                                "<p class='no-data' "
                                "style='padding:10px 16px;'>No results.</p>")
                        else:
                            p.append("""
<table class='rt'>
<tr>
  <th style='width:22%'>Test</th>
  <th style='width:12%'>Value</th>
  <th style='width:9%'>Unit</th>
  <th style='width:19%'>Reference<br>range</th>
  <th style='width:15%'>Flag</th>
  <th style='width:12%'>Status</th>
  <th style='width:11%'>Completed</th>
</tr>
""")
                            for res in results:
                                tname = res.get("test_code") or "—"
                                value = res.get("value")
                                unit = res.get("unit") or ""
                                ref = self._ref(res)
                                flag = res.get("abnormal_flag")
                                stc = res.get("status")
                                done = self._dt(res.get("test_completed_dt"))
                                crit = res.get("critical_alert", False)
                                comp = res.get("completeness_status", "VALID")
                                ghost = comp == "NO_IDENTIFIER"
                                empty = comp == "EMPTY_RESULT"

                                fi = self.FLAG_MAP.get((flag or "").upper())
                                tier = fi[1] if fi else "none"
                                flbl = fi[0] if fi else ""

                                row_c = (
                                    " class='crit-row'" if crit else
                                    " class='warn-row'" if tier == "warn" else "")
                                v_c = (
                                    "v-crit" if tier == "crit" else
                                    "v-warn" if tier == "warn" else "v-ok")
                                f_c = f"f-{tier}" if tier != "none" else "f-none"
                                s_c = (f"s-{stc}"
                                       if stc in ("F", "P", "C", "X") else "")
                                s_lbl = self.STATUS_MAP.get(
                                    (stc or "").upper(), stc or "—")

                                tc = f"<b>{he(tname)}</b>"
                                if crit:
                                    tc += f"<span class='b-crit'>Critical</span>"
                                if ghost:
                                    tc += f"<span class='b-ghost'>Ghost</span>"
                                if empty:
                                    tc += f"<span class='b-empty'>Empty</span>"

                                vd = (he(str(value)) if value is not None
                                      else "<span style='color:#7A90A8'>—</span>")
                                ds = (he(done)
                                      if done and done != "—" else "&nbsp;")

                                p.append(
                                    f"<tr{row_c}>"
                                    f"<td>{tc}</td>"
                                    f"<td class='val {v_c}'>{vd}</td>"
                                    f"<td style='font-size:9.5pt;color:#7A90A8'>"
                                    f"{he(unit)}</td>"
                                    f"<td style='font-size:9.5pt;color:#3D5470'>"
                                    f"{he(ref)}</td>"
                                    f"<td><span class='{f_c}'>"
                                    f"{he(flbl) if flbl else '—'}</span></td>"
                                    f"<td><span class='{s_c}'>{he(s_lbl)}</span></td>"
                                    f"<td style='font-size:9pt;color:#7A90A8'>"
                                    f"{ds}</td>"
                                    f"</tr>"
                                )
                                for c in res.get("comments", []):
                                    t = c.get("text", "")
                                    if t:
                                        p.append(
                                            f"<tr class='cmt-row'><td></td>"
                                            f"<td colspan='6'>{he(t)}</td></tr>")
                            p.append("</table>")
                        p.append("</div>")  # ord-block

                # Parse notices
                errs = msg.get("errors", [])
                imp = [e for e in errs
                       if e.get("rule") not in
                       ("orphan_order", "orphan_result", "missing_terminator")]
                if imp:
                    for e in imp:
                        p.append(
                            f"<div class='notice'>"
                            f"<div class='notice-box'></div>"
                            f"<p>Line {e.get('line_no', '?')} &mdash; "
                            f"{he(e.get('detail', ''))}</p></div>")

        p.append("</div>")  # content

        # ── Footer ────────────────────────────────────────────────────────
        p.append(f"""
<div class='rpt-footer'>
  <p>
    <strong>Scientific Biotech Specialties, Inc.</strong>
    &nbsp;&middot;&nbsp; ASTM Universal Parser v13.0
    &nbsp;&middot;&nbsp; Clinical Laboratory Division
  </p>
  <p>
    {len(output.messages)} message(s)
    &nbsp;&middot;&nbsp; {n_tot} results
    &nbsp;&middot;&nbsp; {now}
  </p>
</div>
""")
        p.append("</div></body></html>")
        return "".join(p)


# ═══════════════════════════════════════════════════════════════════════════════
#  MAIN WINDOW
# ═══════════════════════════════════════════════════════════════════════════════

class ASTMGui(QMainWindow):

    def __init__(self):
        super().__init__()
        self.parser         = UniversalASTMParser(strict=False, emit_partial=True)
        self.current_output: Optional[ParseOutput]     = None
        self.worker:         Optional[ParseWorker]     = None
        self.hb_worker:      Optional[HeartbeatWorker] = None
        self.db_config       = load_settings()
        self.report_builder  = ReportBuilder()

        self.hb_timer = QTimer()
        self.hb_timer.timeout.connect(self._heartbeat)
        self.hb_timer.start(30_000)

        self._build_ui()
        QTimer.singleShot(500, self._heartbeat)

    # ── UI construction ────────────────────────────────────────────────────

    def _build_ui(self):
        self.setWindowTitle(
            "ASTM Universal Parser v13.0  —  "
            "Scientific Biotech Specialties, Inc.")
        self.setGeometry(60, 60, 1400, 900)
        self.setMinimumSize(1080, 680)

        central = QWidget()
        central.setStyleSheet(
            f"QWidget {{ background:{C['surface_1']}; }}")
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header = HeaderBar()
        self.header.settings_requested.connect(self._show_settings)
        root.addWidget(self.header)

        self.toolbar = ToolBar()
        self.toolbar.open_file_clicked.connect(self._open_file)
        self.toolbar.parse_clicked.connect(self._parse_current)
        self.toolbar.clear_clicked.connect(self._clear_all)
        self.toolbar.export_json_clicked.connect(self._export_json)
        self.toolbar.export_csv_clicked.connect(self._export_csv)
        self.toolbar.strict_changed.connect(
            lambda v: setattr(self.parser, "strict", v))
        self.toolbar.partial_changed.connect(
            lambda v: setattr(self.parser, "emit_partial", v))
        root.addWidget(self.toolbar)

        self.progress = QProgressBar()
        self.progress.setFixedHeight(3)
        self.progress.setTextVisible(False)
        self.progress.setVisible(False)
        root.addWidget(self.progress)

        self.stats = StatsBar()
        root.addWidget(self.stats)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        splitter.setChildrenCollapsible(False)
        splitter.setHandleWidth(1)

        self.input_panel  = InputPanel()
        self.output_panel = OutputPanel()
        splitter.addWidget(self.input_panel)
        splitter.addWidget(self.output_panel)
        splitter.setSizes([400, 1000])

        root.addWidget(splitter, stretch=1)

        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("  Ready")

        self.header.set_instrument(
            self.db_config.get("machine_name", ""),
            self.db_config.get("machine_serial", ""),
        )

    # ── Heartbeat ──────────────────────────────────────────────────────────

    def _heartbeat(self):
        if self.hb_worker and self.hb_worker.isRunning():
            return
        self.header.db_pill.set_checking()
        self.hb_worker = HeartbeatWorker(self.db_config)
        self.hb_worker.status.connect(self.header.db_pill.set_alive)
        self.hb_worker.start()

    # ── Settings ───────────────────────────────────────────────────────────

    def _show_settings(self):
        dlg = SettingsDialog(self.db_config, self)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.result_config:
            self.db_config = dlg.result_config
            self.header.set_instrument(
                self.db_config.get("machine_name",""),
                self.db_config.get("machine_serial",""),
            )
            self._heartbeat()

    # ── Parse ──────────────────────────────────────────────────────────────

    def _open_file(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Open ASTM File", "",
            "ASTM files (*.astm *.txt);;All files (*)")
        if path:
            try:
                data = Path(path).read_bytes()
                self.input_panel.text_edit.setText(
                    data[:5000].decode("latin-1", errors="replace"))
                self._start_parse("bytes", data)
            except Exception as e:
                QMessageBox.critical(self, "File error", str(e))

    def _parse_current(self):
        text = self.input_panel.text_edit.toPlainText()
        if not text.strip():
            self.stats.status_lbl.setText("No input data to parse.")
            return
        self._start_parse("text", text)

    def _start_parse(self, source_type: str, source: Any):
        if self.worker and self.worker.isRunning():
            self.worker.terminate()
            self.worker.wait()
        self.progress.setVisible(True)
        self.progress.setValue(0)
        self.stats.status_lbl.setText("Parsing…")
        self.stats.status_lbl.setStyleSheet(
            f"color:{C['navy_700']}; font-size:11px; font-style:italic;"
            f"background:transparent; border:none;")
        self.status_bar.showMessage("  Parsing…")

        self.worker = ParseWorker(
            self.parser, source_type, source, db_config=self.db_config)
        self.worker.finished.connect(self._on_finished)
        self.worker.db_done.connect(self._on_db_done)
        self.worker.db_error.connect(self._on_db_error)
        self.worker.error.connect(self._on_parse_error)
        self.worker.progress.connect(self.progress.setValue)
        self.worker.start()

    def _on_finished(self, output: "ParseOutput"):
        self.current_output = output
        self.progress.setVisible(False)

        flat   = output.all_results()
        n_msgs = len(output.messages)
        n_rec  = output.stats.get("raw_records", 0)
        n_res  = len(flat)
        n_crit = sum(1 for r in flat if r.get("critical_alert"))

        self.stats.update_parse(n_msgs, n_rec, n_res, n_crit)
        suf = f"  ·  {n_crit} critical" if n_crit else ""
        self.status_bar.showMessage(
            f"  Parsed {n_msgs} message(s), {n_rec} records{suf}")

        self._populate_tree(output)
        self.output_panel.json_edit.setText(output.to_json(indent=2))
        self.output_panel.summary_edit.setText(intelligence_report(output))

        if flat:
            buf = StringIO()
            w = csv.DictWriter(buf, fieldnames=flat[0].keys())
            w.writeheader(); w.writerows(flat)
            self.output_panel.flat_edit.setText(buf.getvalue())

        self.output_panel.report_edit.setHtml(
            self.report_builder.build(output))
        self.output_panel.tabs.setCurrentIndex(4)

    def _on_parse_error(self, msg: str):
        self.progress.setVisible(False)
        self.stats.status_lbl.setText(f"Parse error — {msg[:90]}")
        self.stats.status_lbl.setStyleSheet(
            f"color:{C['red_600']}; font-size:11px; font-weight:500;"
            f"background:transparent; border:none;")
        QMessageBox.critical(self, "Parse error", msg)

    def _on_db_done(self, report):
        n_skip = len(report.skipped_results)
        n_dup  = len(report.duplicate_orders)
        n_ord  = len(report.order_rows)
        n_res  = len(report.result_rows)
        self.stats.update_skipped(n_skip)
        if report.errors:
            QMessageBox.critical(
                self, "Database insert error",
                "Errors during insert:\n\n" + "\n".join(report.errors))
        elif n_skip > 0:
            detail = "\n".join(
                f"  sample={s.sample_id}  channel={s.channel}"
                f"  test={s.test_code}"
                for s in report.skipped_results)
            QMessageBox.warning(
                self, "Database insert — skipped results",
                f"{n_skip} result(s) skipped — channel not found "
                f"in specimen table.\n\n{detail}")
        note = (
            f"  ·  DB: +{n_ord} orders, +{n_res} results"
            + (f", {n_skip} skipped" if n_skip else "")
            + (f", {n_dup} duplicates" if n_dup else ""))
        self.status_bar.showMessage(
            self.status_bar.currentMessage() + note)

    def _on_db_error(self, msg: str):
        QMessageBox.critical(
            self, "Database connection error",
            f"Could not connect or commit failed:\n\n{msg}\n\n"
            f"Verify your database settings and ensure the server is running.")

    # ── Tree view ──────────────────────────────────────────────────────────

    def _populate_tree(self, output: "ParseOutput"):
        tree = self.output_panel.tree
        tree.clear()

        root_item = QTreeWidgetItem(tree, ["ASTM parse result", ""])
        root_item.setExpanded(True)
        root_item.setForeground(0, QBrush(QColor(C["navy_700"])))
        root_item.setFont(0, QFont("Segoe UI", 12, QFont.Weight.Bold))

        QTreeWidgetItem(root_item, ["Manufacturer", output.manufacturer])
        msgs_node = QTreeWidgetItem(
            root_item, ["Messages", str(len(output.messages))])
        msgs_node.setExpanded(True)

        for mi, msg in enumerate(output.messages):
            m_node = QTreeWidgetItem(msgs_node, [f"Message {mi+1}", ""])
            m_node.setExpanded(True)
            m_node.setForeground(0, QBrush(QColor(C["teal_600"])))

            h_node = QTreeWidgetItem(m_node, ["Header", ""])
            for k, v in msg.get("header", {}).items():
                if v:
                    QTreeWidgetItem(h_node, [k, str(v)[:80]])

            p_root = QTreeWidgetItem(
                m_node, ["Patients",
                         str(len(msg.get("patients", [])))])
            p_root.setExpanded(True)

            for pi, pat in enumerate(msg.get("patients", [])):
                pid    = pat.get("patient_id") or "No ID"
                p_node = QTreeWidgetItem(
                    p_root, [f"Patient {pi+1}", pid])
                p_node.setForeground(
                    1, QBrush(QColor(C["text_tertiary"])))

                o_root = QTreeWidgetItem(
                    p_node, ["Orders",
                             str(len(pat.get("orders", [])))])
                for oi, ord_rec in enumerate(pat.get("orders", [])):
                    o_node = QTreeWidgetItem(
                        o_root, [f"Order {oi+1}",
                                 ord_rec.get("sample_id") or "N/A"])
                    r_root = QTreeWidgetItem(
                        o_node, ["Results",
                                 str(len(ord_rec.get("results", [])))])
                    for ri, res in enumerate(ord_rec.get("results", [])):
                        label = (
                            f"{res.get('test_code', '?')}:  "
                            f"{res.get('value', '—')}  "
                            f"{res.get('unit', '')}").strip()
                        r_node = QTreeWidgetItem(
                            r_root, [f"Result {ri+1}", label])
                        if res.get("critical_alert"):
                            for col in range(2):
                                r_node.setForeground(
                                    col, QBrush(QColor(C["red_600"])))
                            r_node.setFont(
                                0, QFont("Segoe UI", 11,
                                         QFont.Weight.Bold))

        for col in range(2):
            tree.resizeColumnToContents(col)

    # ── Clear / Export ─────────────────────────────────────────────────────

    def _clear_all(self):
        self.input_panel.text_edit.clear()
        self.output_panel.clear_all()
        self.current_output = None
        self.stats.reset()
        self.status_bar.showMessage("  Cleared")

    def _export_json(self):
        if not self.current_output: return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export JSON", "astm_output.json", "JSON (*.json)")
        if path:
            Path(path).write_text(
                self.current_output.to_json(), encoding="utf-8")

    def _export_csv(self):
        if not self.current_output: return
        path, _ = QFileDialog.getSaveFileName(
            self, "Export CSV", "astm_output.csv", "CSV (*.csv)")
        if path:
            flat = self.current_output.all_results()
            if flat:
                with open(path, "w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, fieldnames=flat[0].keys())
                    w.writeheader(); w.writerows(flat)


# ═══════════════════════════════════════════════════════════════════════════════
#  ENTRY POINT
# ═══════════════════════════════════════════════════════════════════════════════

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")

    # Palette — light surfaces, dark text everywhere
    pal = QPalette()
    pal.setColor(QPalette.ColorRole.Window,          QColor(C["surface_1"]))
    pal.setColor(QPalette.ColorRole.WindowText,      QColor(C["text_primary"]))
    pal.setColor(QPalette.ColorRole.Base,            QColor(C["surface_0"]))
    pal.setColor(QPalette.ColorRole.AlternateBase,   QColor(C["surface_1"]))
    pal.setColor(QPalette.ColorRole.ToolTipBase,     QColor(C["surface_0"]))
    pal.setColor(QPalette.ColorRole.ToolTipText,     QColor(C["text_primary"]))
    pal.setColor(QPalette.ColorRole.Text,            QColor(C["text_primary"]))
    pal.setColor(QPalette.ColorRole.Button,          QColor(C["surface_0"]))
    pal.setColor(QPalette.ColorRole.ButtonText,      QColor(C["text_primary"]))
    pal.setColor(QPalette.ColorRole.BrightText,      QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Link,            QColor(C["navy_600"]))
    pal.setColor(QPalette.ColorRole.Highlight,       QColor(C["navy_700"]))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#FFFFFF"))
    pal.setColor(QPalette.ColorRole.Mid,             QColor(C["border_subtle"]))
    pal.setColor(QPalette.ColorRole.Shadow,          QColor(C["border_mid"]))
    app.setPalette(pal)
    app.setStyleSheet(STYLESHEET)

    window = ASTMGui()
    window.show()
    sys.exit(app.exec())
