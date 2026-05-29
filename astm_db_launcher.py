"""
ASTM DB Launcher — v2.0
========================
Wraps astm_parser_gui with a DB connection dialog and
preview → confirm → insert workflow.

Run:
    python astm_db_launcher.py

Requires:
    astm_parser_gui.py         (in same folder)
    astm_db_integration.py     (in same folder)
    PyQt6
    mysql-connector-python
"""

import sys
import os

_here = os.path.dirname(os.path.abspath(__file__)) if '__file__' in dir() else os.getcwd()
for _p in [_here, os.getcwd()]:
    if _p not in sys.path:
        sys.path.insert(0, _p)

import traceback
import json
from pathlib import Path
from typing import Optional

# Local settings file — saved once per PC/machine
SETTINGS_FILE = Path(__file__).parent / "astm_settings.json"

def load_settings() -> dict:
    """Load locally saved settings (machine name, serial, DB config)."""
    if SETTINGS_FILE.exists():
        try:
            return json.loads(SETTINGS_FILE.read_text(encoding='utf-8'))
        except Exception:
            pass
    return {}

def save_settings(data: dict):
    """Save settings locally to JSON file."""
    try:
        SETTINGS_FILE.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding='utf-8'
        )
    except Exception as e:
        print(f"Warning: could not save settings: {e}")

try:
    from PyQt6.QtWidgets import (
        QApplication, QDialog, QVBoxLayout, QHBoxLayout, QFormLayout,
        QLineEdit, QPushButton, QLabel, QMessageBox,
        QWidget, QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView,
        QTextEdit, QSplitter, QGroupBox,
    )
    from PyQt6.QtCore import Qt, QThread, pyqtSignal
    from PyQt6.QtGui import QFont, QColor
except ImportError:
    print("PyQt6 not installed. Run:  pip install PyQt6")
    sys.exit(1)

try:
    # gui.py imports UniversalASTMParser from astm_parser_v13,
    # and defines ASTMGui — import both from gui module.
    from gui import UniversalASTMParser, ASTMGui
except ImportError as e:
    print(f"Cannot import gui: {e}")
    print(f"cwd = {os.getcwd()}")
    sys.exit(1)

try:
    from astm_db_integration import ASTMDBIntegrator, get_connection, PreviewReport
except ImportError:
    print("astm_db_integration.py not found in the same folder.")
    sys.exit(1)


# ============================================================================
#  STYLE
# ============================================================================

STYLE = """
QWidget { background: #0f1117; color: #e8eaf0; font-family: 'Segoe UI', sans-serif; font-size: 13px; }
QDialog { background: #0f1117; }
QLineEdit {
    background: #1a1d27; border: 1px solid #2e3247; border-radius: 6px;
    padding: 8px 12px; color: #e8eaf0; font-size: 13px;
}
QLineEdit:focus { border-color: #4f8ef7; }
QLabel { color: #9aa0b8; }
QLabel.title { color: #e8eaf0; font-size: 18px; font-weight: bold; }
QPushButton {
    background: #1e2235; border: 1px solid #2e3247; border-radius: 6px;
    padding: 8px 20px; color: #e8eaf0; font-size: 13px;
}
QPushButton:hover { background: #2a2f47; border-color: #4f8ef7; }
QPushButton#primary {
    background: #4f8ef7; border: none; color: white; font-weight: bold;
}
QPushButton#primary:hover { background: #6aa0ff; }
QPushButton#danger {
    background: #c0392b; border: none; color: white; font-weight: bold;
}
QPushButton#danger:hover { background: #e74c3c; }
QPushButton#success {
    background: #27ae60; border: none; color: white; font-weight: bold;
}
QPushButton#success:hover { background: #2ecc71; }
QTableWidget {
    background: #1a1d27; border: 1px solid #2e3247; border-radius: 6px;
    gridline-color: #2e3247; color: #e8eaf0;
}
QTableWidget::item:selected { background: #2a3a5c; }
QHeaderView::section {
    background: #141724; color: #9aa0b8; padding: 6px;
    border: none; border-bottom: 1px solid #2e3247; font-size: 12px;
}
QTabWidget::pane { border: 1px solid #2e3247; border-radius: 6px; }
QTabBar::tab {
    background: #1a1d27; color: #9aa0b8; padding: 8px 16px;
    border-radius: 4px 4px 0 0; margin-right: 2px;
}
QTabBar::tab:selected { background: #2a2f47; color: #e8eaf0; }
QGroupBox {
    border: 1px solid #2e3247; border-radius: 8px; margin-top: 12px;
    padding-top: 8px; color: #9aa0b8; font-size: 12px;
}
QGroupBox::title { subcontrol-origin: margin; left: 10px; padding: 0 4px; }
QTextEdit { background: #1a1d27; border: 1px solid #2e3247; border-radius: 6px; color: #e8eaf0; }
QScrollBar:vertical { background: #1a1d27; width: 8px; }
QScrollBar::handle:vertical { background: #2e3247; border-radius: 4px; }
"""


# ============================================================================
#  DB CONNECTION DIALOG
# ============================================================================

class DBConnectionDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Database Connection")
        self.setMinimumWidth(420)
        self.conn           = None
        self.machine        = None  # machine_name used for specimen cross-match
        self.machine_name   = None
        self.machine_serial = None
        self._build()

    def _build(self):
        # Load previously saved settings
        s = load_settings()

        layout = QVBoxLayout(self)
        layout.setSpacing(16)
        layout.setContentsMargins(24, 24, 24, 24)

        title = QLabel("🗄️  Database & Machine Settings")
        title.setStyleSheet("font-size: 18px; font-weight: bold; color: #e8eaf0;")
        layout.addWidget(title)

        sub = QLabel("Settings are saved locally on this PC — set once, reused every time.")
        sub.setStyleSheet("color: #4f8ef7; font-size: 11px; margin-bottom: 8px;")
        layout.addWidget(sub)

        # ---- Machine settings group (set once per PC) ----
        machine_group = QGroupBox("Machine Settings  (set once per PC)")
        machine_form  = QFormLayout(machine_group)
        machine_form.setSpacing(10)

        self.machine_name_edit   = QLineEdit(s.get("machine_name", ""))
        self.machine_serial_edit = QLineEdit(s.get("machine_serial", ""))
        self.machine_name_edit.setPlaceholderText("e.g. Pentra C400")
        self.machine_serial_edit.setPlaceholderText("e.g. SN-12345")

        for label, widget in [
            ("Machine Name",   self.machine_name_edit),
            ("Serial Number",  self.machine_serial_edit),
        ]:
            lbl = QLabel(label)
            lbl.setStyleSheet("color: #9aa0b8;")
            machine_form.addRow(lbl, widget)

        layout.addWidget(machine_group)

        # ---- DB connection group ----
        db_group = QGroupBox("Database Connection")
        db_form  = QFormLayout(db_group)
        db_form.setSpacing(10)

        self.host_edit = QLineEdit(s.get("host", "localhost"))
        self.port_edit = QLineEdit(str(s.get("port", "3306")))
        self.user_edit = QLineEdit(s.get("user", "root"))
        self.pass_edit = QLineEdit(s.get("password", ""))
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.db_edit   = QLineEdit(s.get("database", "machine_data"))

        for label, widget in [
            ("Host",     self.host_edit),
            ("Port",     self.port_edit),
            ("User",     self.user_edit),
            ("Password", self.pass_edit),
            ("Database", self.db_edit),
        ]:
            lbl = QLabel(label)
            lbl.setStyleSheet("color: #9aa0b8;")
            db_form.addRow(lbl, widget)

        layout.addWidget(db_group)

        self.status_lbl = QLabel("")
        self.status_lbl.setWordWrap(True)
        layout.addWidget(self.status_lbl)

        btn_row = QHBoxLayout()
        skip_btn = QPushButton("Skip (no DB)")
        skip_btn.clicked.connect(self.reject)
        btn_row.addWidget(skip_btn)
        btn_row.addStretch()
        conn_btn = QPushButton("Connect & Save Settings")
        conn_btn.setObjectName("primary")
        conn_btn.clicked.connect(self._try_connect)
        btn_row.addWidget(conn_btn)
        layout.addLayout(btn_row)

    def _try_connect(self):
        self.status_lbl.setText("Connecting…")
        self.status_lbl.setStyleSheet("color: #4f8ef7;")
        QApplication.processEvents()
        try:
            host     = self.host_edit.text().strip()
            port     = int(self.port_edit.text().strip() or "3306")
            user     = self.user_edit.text().strip()
            password = self.pass_edit.text()
            database = self.db_edit.text().strip()

            self.conn = get_connection(
                host=host, user=user, password=password,
                database=database, port=port,
            )

            # Machine identifier: name + serial combined — set ONCE, saved locally
            self.machine_name = self.machine_name_edit.text().strip() or None
            self.machine_serial = self.machine_serial_edit.text().strip() or None

            # Combine name + serial to match DB instrument format e.g. "PentraC400_603CAC200"
            if self.machine_name and self.machine_serial:
                combined = f"{self.machine_name}_{self.machine_serial}"
            elif self.machine_name:
                combined = self.machine_name
            elif self.machine_serial:
                combined = self.machine_serial
            else:
                combined = None

            # The value used for specimen cross-match must match specimen.instrument exactly in DB
            self.machine = combined

            # Save all settings locally so they pre-fill next time
            save_settings({
                "host": host,
                "port": port,
                "user": user,
                "password": password,
                "database": database,
                "machine_name": combined or "",
                "machine_serial": self.machine_serial or "",
            })

            self.status_lbl.setText("✅ Connected & settings saved!")
            self.status_lbl.setStyleSheet("color: #27ae60;")
            QApplication.processEvents()
            self.accept()
        except Exception as e:
            self.status_lbl.setText(f"❌ {e}")
            self.status_lbl.setStyleSheet("color: #e74c3c;")
            self.conn = None


# ============================================================================
#  PREVIEW DIALOG
# ============================================================================

class PreviewDialog(QDialog):
    confirmed = pyqtSignal()

    def __init__(self, report: PreviewReport, parse_output, integrator: ASTMDBIntegrator, parent=None):
        super().__init__(parent)
        self.report       = report
        self.parse_output = parse_output
        self.integrator   = integrator
        self.setWindowTitle("Preview — DB Insert")
        self.setMinimumSize(900, 620)
        self._build()

    def _build(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(20, 20, 20, 20)

        # ---- error banner (shown if build_preview caught an exception) ----
        if self.report.errors:
            err_lbl = QLabel("⚠️  " + " | ".join(self.report.errors))
            err_lbl.setWordWrap(True)
            err_lbl.setStyleSheet(
                "background:#3a1a1a; border:1px solid #c0392b; border-radius:6px;"
                "padding:8px 12px; color:#e74c3c;"
            )
            layout.addWidget(err_lbl)

        # ---- summary banner ----
        n_ord  = len(self.report.order_rows)
        n_res  = len(self.report.result_rows)
        n_skip = len(self.report.skipped_results)
        n_dup  = len(self.report.duplicate_orders)

        banner = QLabel(
            f"📋  <b>{n_ord}</b> order rows &nbsp;|&nbsp; "
            f"🧪  <b>{n_res}</b> result rows &nbsp;|&nbsp; "
            f"⏭  <b>{n_skip}</b> skipped (no specimen) &nbsp;|&nbsp; "
            f"♻️  <b>{n_dup}</b> duplicate sample_ids"
        )
        banner.setStyleSheet(
            "background: #1a1d27; border: 1px solid #2e3247; border-radius: 6px;"
            "padding: 10px 14px; color: #e8eaf0; font-size: 13px;"
        )
        banner.setTextFormat(Qt.TextFormat.RichText)
        layout.addWidget(banner)

        # ---- tabs ----
        tabs = QTabWidget()
        tabs.addTab(self._order_tab(),  f"Orders ({n_ord})")
        tabs.addTab(self._result_tab(), f"Results ({n_res})")
        if n_skip:
            tabs.addTab(self._skip_tab(), f"⚠ Skipped ({n_skip})")
        if n_dup:
            tabs.addTab(self._dup_tab(), f"♻ Duplicates ({n_dup})")
        layout.addWidget(tabs)

        # ---- buttons ----
        btn_row = QHBoxLayout()
        cancel_btn = QPushButton("Cancel")
        cancel_btn.clicked.connect(self.reject)
        btn_row.addWidget(cancel_btn)
        btn_row.addStretch()

        if n_res == 0 and n_ord == 0:
            info = QLabel("Nothing to insert.")
            info.setStyleSheet("color: #9aa0b8;")
            btn_row.addWidget(info)
        else:
            confirm_btn = QPushButton(
                f"✅  Confirm & Insert  ({n_ord} orders + {n_res} results)"
            )
            confirm_btn.setObjectName("success")
            confirm_btn.clicked.connect(self._confirm)
            btn_row.addWidget(confirm_btn)

        layout.addLayout(btn_row)

    def _order_tab(self) -> QWidget:
        # Matches OrderRow exactly: sample_id, patient_id, patient_name, date, time, instrument
        cols = ["sample_id", "patient_id", "patient_name", "date", "time", "instrument"]
        rows = [
            [str(getattr(r, c) or "") for c in cols]
            for r in self.report.order_rows
        ]
        return self._make_table(cols, rows)

    def _result_tab(self) -> QWidget:
        # Matches ResultRow exactly: only columns that exist in the result table
        cols = [
            "sample_id", "patient_id", "universal_id",
            "measurement", "units", "test_code", "order_no",
            "test_group", "date", "instrument", "section", "sub_section",
        ]
        rows = []
        for r in self.report.result_rows:
            rows.append([str(getattr(r, c) or "") for c in cols])

        tbl_widget = self._make_table(cols, rows)

        # Colour rows where measurement looks high (simple heuristic — no flag column)
        # Nothing to colour without a flag — left clean for now.
        return tbl_widget

    def _skip_tab(self) -> QWidget:
        # SkippedResult has: sample_id, test_code, channel, reason
        cols = ["sample_id", "test_code", "channel", "reason"]
        rows = [
            [
                str(r.sample_id  or ""),
                str(r.test_code  or ""),
                str(r.channel    or ""),
                str(r.reason     or ""),
            ]
            for r in self.report.skipped_results
        ]
        return self._make_table(cols, rows)

    def _dup_tab(self) -> QWidget:
        cols = ["sample_id", "note"]
        rows = [
            [sid, "Already exists in `order` table — skipped"]
            for sid in self.report.duplicate_orders
        ]
        return self._make_table(cols, rows)

    @staticmethod
    def _make_table(cols: list, rows: list) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 8, 0, 0)
        tbl = QTableWidget(len(rows), len(cols))
        tbl.setHorizontalHeaderLabels(cols)
        tbl.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        tbl.horizontalHeader().setStretchLastSection(True)
        tbl.verticalHeader().setVisible(False)
        tbl.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        tbl.setAlternatingRowColors(True)
        for ri, row in enumerate(rows):
            for ci, val in enumerate(row):
                tbl.setItem(ri, ci, QTableWidgetItem(str(val)))
        lay.addWidget(tbl)
        return w

    def _confirm(self):
        try:
            report = self.integrator.commit(self.parse_output)
            n_ord = len(report.order_rows)
            n_res = len(report.result_rows)
            errs  = report.errors
            if errs:
                QMessageBox.critical(self, "DB Error", "\n".join(errs))
            else:
                QMessageBox.information(
                    self, "Done",
                    f"✅ Inserted {n_ord} order rows and {n_res} result rows."
                )
                self.confirmed.emit()
                self.accept()
        except Exception as e:
            QMessageBox.critical(self, "Error", traceback.format_exc())


# ============================================================================
#  MAIN WINDOW — extends the parser GUI with a DB toolbar
# ============================================================================

class ASTMDBWindow(ASTMGui):
    """
    Subclasses the v13 GUI and adds:
      - DB connection button in toolbar
      - "Preview & Insert" button that appears after parsing
    """

    def __init__(self):
        super().__init__()
        self.db_conn      = None
        self.integrator   = None
        self.machine      = None  # machine name/serial from user settings
        self._current_out = None
        self._inject_db_toolbar()
        self.setWindowTitle("ASTM Parser v13 + DB Integration")

    def _inject_db_toolbar(self):
        cw = self.centralWidget()
        main_lay = cw.layout()

        db_bar = QHBoxLayout()
        db_bar.setContentsMargins(0, 0, 0, 4)

        self.db_status_lbl = QLabel("🔴  Not connected to DB")
        self.db_status_lbl.setStyleSheet("color: #e74c3c; font-size: 12px;")
        db_bar.addWidget(self.db_status_lbl)
        db_bar.addStretch()

        conn_btn = QPushButton("🗄️  Connect DB")
        conn_btn.setObjectName("primary")
        conn_btn.clicked.connect(self._open_db_dialog)
        db_bar.addWidget(conn_btn)

        self.insert_btn = QPushButton("📥  Preview & Insert into DB")
        self.insert_btn.setObjectName("success")
        self.insert_btn.setEnabled(False)
        self.insert_btn.clicked.connect(self._open_preview)
        db_bar.addWidget(self.insert_btn)

        main_lay.insertLayout(0, db_bar)

    def _open_db_dialog(self):
        dlg = DBConnectionDialog(self)
        dlg.setStyleSheet(STYLE)
        if dlg.exec() == QDialog.DialogCode.Accepted and dlg.conn:
            self.db_conn    = dlg.conn
            self.machine    = dlg.machine
            self.integrator = ASTMDBIntegrator(dlg.conn, instrument=dlg.machine)
            machine_display = dlg.machine or "No machine set"
            self.db_status_lbl.setText(f"🟢  Connected — Machine: {machine_display}")
            self.db_status_lbl.setStyleSheet("color: #27ae60; font-size: 12px;")
            self._update_insert_btn()

    def _update_insert_btn(self):
        self.insert_btn.setEnabled(
            self.db_conn is not None and self._current_out is not None
        )

    def _on_finished(self, output):
        # call parent's handler (if any)
        try:
            super()._on_finished(output)
        except AttributeError:
            try:
                super().on_parse_finished(output)
            except Exception:
                pass
        self._current_out = output
        self._update_insert_btn()

    def _open_preview(self):
        if not self.integrator or not self._current_out:
            return

        # build_preview never raises — errors go into report.errors
        report = self.integrator.build_preview(self._current_out)

        # If there were errors show them but still open the dialog
        # so the user can see what happened
        dlg = PreviewDialog(report, self._current_out, self.integrator, self)
        dlg.setStyleSheet(STYLE)
        dlg.exec()


# ============================================================================
#  ENTRY POINT
# ============================================================================

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)

    conn_dlg = DBConnectionDialog()
    conn_dlg.setStyleSheet(STYLE)
    conn_dlg.exec()

    win = ASTMDBWindow()
    win.setStyleSheet(STYLE)

    if conn_dlg.conn:
        win.db_conn    = conn_dlg.conn
        win.machine    = conn_dlg.machine
        win.integrator = ASTMDBIntegrator(conn_dlg.conn, instrument=conn_dlg.machine)
        machine_display = conn_dlg.machine or "No machine set"
        win.db_status_lbl.setText(f"🟢  Connected — Machine: {machine_display}")
        win.db_status_lbl.setStyleSheet("color: #27ae60; font-size: 12px;")
        win._update_insert_btn()

    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()