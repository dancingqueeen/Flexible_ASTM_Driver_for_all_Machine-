"""
ASTM Database Integration — v3.0
=================================
Maps ParseOutput from astm_parser_v13 into machine_data tables:

    `order`    — one row per sample_id (patient/order header)
    `result`   — one row per test result
    `specimen` — lookup: channel AND instrument MUST both exist
                 (instrument sourced from software settings configured by the user)

Table columns strictly matched:

    order:   sample_id, patient_id, patient_name, date, time, instrument
    result:  universal_id, measurement, units (← specimen.si_unit),
             test_code, order_no, sample_id, test_group, date,
             patient_id, instrument, section, sub_section

    specimen lookup key: channel + instrument
        → Both must exist in specimen table or result is REJECTED
        → Rejection raises SpecimenLookupError which the GUI catches
          and shows as a dialog box

    specimen → result mapping:
        specimen.specimen  → result.universal_id
        specimen.si_unit   → result.units
        specimen.test_code → result.test_code
        specimen.order_no  → result.order_no
        specimen.test_group→ result.test_group
        specimen.section   → result.section
        specimen.test_name → result.sub_section

Flow per parsed message:
    1. For each patient → each order → look up sample_id
    2. INSERT into `order` (skip if sample_id already exists)
    3. For each result:
         a. Look up specimen WHERE channel = <channel> AND instrument = <instrument>
         b. If channel not found   → SpecimenLookupError (channel missing in DB)
         c. If instrument not found → SpecimenLookupError (instrument mismatch)
         d. Derive section, sub_section, test_group, universal_id,
            units, test_code, order_no from specimen row
         e. INSERT into `result`

Ghost data (no patient_id): insert with NULL patient fields —
    sample_id still inserted if present.

GUI Dialog Contract:
    Catch SpecimenLookupError in your UI layer:
        try:
            report = integrator.commit(parse_output)
        except SpecimenLookupError as e:
            show_dialog(e.title, e.message, detail=e.detail)

    Or use build_preview() first — errors land in report.errors
    and report.lookup_errors (List[SpecimenLookupError]) for
    structured handling without raising.

Usage:
    conn = get_connection(host, user, password, database)
    integrator = ASTMDBIntegrator(conn, instrument="XN-1000")
    preview = integrator.build_preview(parse_output)   # dry run
    report  = integrator.commit(parse_output)           # real INSERT
"""

from __future__ import annotations

import datetime
import logging
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

LOG = logging.getLogger(__name__)


# ============================================================================
#  CUSTOM EXCEPTION  — GUI catches this and shows a dialog box
# ============================================================================

class SpecimenLookupError(Exception):
    """
    Raised when a result cannot be mapped because the channel + instrument
    pair does not exist in the specimen table.

    Attributes
    ----------
    title       Short one-line summary (dialog box title).
    message     Human-readable explanation (dialog box body).
    detail      Technical detail for logs / expandable dialog section.
    channel     The channel value that failed lookup.
    instrument  The instrument value that failed lookup.
    missing     What was not found: 'channel', 'instrument', or 'both'.
    """

    def __init__(
        self,
        channel:    Optional[str],
        instrument: Optional[str],
        missing:    str,          # 'channel' | 'instrument' | 'both'
        sample_id:  Optional[str] = None,
    ):
        self.channel    = channel
        self.instrument = instrument
        self.missing    = missing
        self.sample_id  = sample_id

        # --- human-readable strings for the dialog box ---
        if missing == "both":
            self.title   = "Channel and Instrument Not Found"
            self.message = (
                f"No specimen entry exists for:\n"
                f"  • Channel:    {channel!r}\n"
                f"  • Instrument: {instrument!r}\n\n"
                f"Add both to the specimen table, or check your software settings."
            )
        elif missing == "channel":
            self.title   = "Channel Not Found in Database"
            self.message = (
                f"Channel {channel!r} does not exist in the specimen table.\n\n"
                f"Add the channel first, or verify the ASTM message channel mapping."
            )
        elif missing == "instrument":
            self.title   = "Instrument Not Configured for This Channel"
            self.message = (
                f"Channel {channel!r} exists in the specimen table, but no entry "
                f"matches instrument {instrument!r}.\n\n"
                f"Check the instrument name in Settings → Machine Configuration, "
                f"or add a specimen row for this channel + instrument pair."
            )
        else:
            self.title   = "Specimen Lookup Failed"
            self.message = (
                f"Could not find specimen row for "
                f"channel={channel!r}, instrument={instrument!r}."
            )

        sid_hint = f" (sample_id={sample_id!r})" if sample_id else ""
        self.detail = (
            f"SpecimenLookupError: missing={missing!r}, "
            f"channel={channel!r}, instrument={instrument!r}{sid_hint}"
        )
        super().__init__(self.detail)


# ============================================================================
#  CONNECTION HELPER
# ============================================================================

def get_connection(
    host:     str,
    user:     str,
    password: str,
    database: str = "machine_data",
    port:     int = 3306,
):
    """Return a mysql.connector connection. Raises ImportError if not installed."""
    try:
        import mysql.connector
    except ImportError:
        raise ImportError(
            "mysql-connector-python is not installed.\n"
            "Install with:  pip install mysql-connector-python"
        )
    return mysql.connector.connect(
        host=host, port=port, user=user, password=password,
        database=database, autocommit=False,
        connection_timeout=10,
    )


# ============================================================================
#  DATA CLASSES  — strictly match only the columns that exist in each table
# ============================================================================

@dataclass
class OrderRow:
    """Matches `order` table columns exactly."""
    sample_id:    Optional[str]
    patient_id:   Optional[str]
    patient_name: Optional[str]
    date:         Optional[str]   # DATE       YYYY-MM-DD
    time:         Optional[str]   # TIME       HH:MM:SS
    instrument:   Optional[str]

    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class ResultRow:
    """Matches `result` table columns exactly."""
    sample_id:    Optional[str]
    patient_id:   Optional[str]
    universal_id: Optional[str]   # ← specimen.specimen
    measurement:  Optional[str]
    units:        Optional[str]   # ← specimen.si_unit  (NOT from ASTM message)
    test_code:    Optional[str]   # ← specimen.test_code
    order_no:     Optional[int]   # ← specimen.order_no
    test_group:   Optional[str]   # ← specimen.test_group
    date:         Optional[str]   # DATETIME   YYYY-MM-DD HH:MM:SS
    instrument:   Optional[str]
    section:      Optional[str]   # ← specimen.section
    sub_section:  Optional[str]   # ← specimen.test_name

    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in self.__dict__.items()}


@dataclass
class SkippedResult:
    sample_id:  Optional[str]
    test_code:  Optional[str]   # raw test_code from ASTM message
    channel:    Optional[str]
    instrument: Optional[str]
    reason:     str
    missing:    str             # 'channel' | 'instrument' | 'both'


@dataclass
class PreviewReport:
    order_rows:       List[OrderRow]          = field(default_factory=list)
    result_rows:      List[ResultRow]         = field(default_factory=list)
    skipped_results:  List[SkippedResult]     = field(default_factory=list)
    lookup_errors:    List[SpecimenLookupError] = field(default_factory=list)
    duplicate_orders: List[str]               = field(default_factory=list)
    errors:           List[str]               = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        """
        Convert the entire report to plain dicts/lists so GUI frameworks
        (Tkinter, PyQt, web, etc.) can display it without type errors.
        lookup_errors are serialised with their dialog-ready fields.
        """
        return {
            "order_rows":   [r.to_dict() for r in self.order_rows],
            "result_rows":  [r.to_dict() for r in self.result_rows],
            "skipped_results": [
                {
                    "sample_id":  s.sample_id,
                    "test_code":  s.test_code,
                    "channel":    s.channel,
                    "instrument": s.instrument,
                    "reason":     s.reason,
                    "missing":    s.missing,
                }
                for s in self.skipped_results
            ],
            "lookup_errors": [
                {
                    "title":      e.title,
                    "message":    e.message,
                    "detail":     e.detail,
                    "channel":    e.channel,
                    "instrument": e.instrument,
                    "missing":    e.missing,
                    "sample_id":  e.sample_id,
                }
                for e in self.lookup_errors
            ],
            "duplicate_orders": list(self.duplicate_orders),
            "errors":           list(self.errors),
            "summary": {
                "orders_to_insert":  len(self.order_rows),
                "results_to_insert": len(self.result_rows),
                "skipped":           len(self.skipped_results),
                "lookup_errors":     len(self.lookup_errors),
                "duplicates":        len(self.duplicate_orders),
                "errors":            len(self.errors),
            },
        }


# ============================================================================
#  INTEGRATOR
# ============================================================================

class ASTMDBIntegrator:
    """
    Converts ParseOutput → SQL rows, strictly following table definitions.

    PRODUCTION MODE (v3.0):
        Specimen lookup uses BOTH channel AND instrument.
        If either is not found, a SpecimenLookupError is raised (commit)
        or recorded in report.lookup_errors (build_preview).

    Instrument value comes from the software settings configured by the user
    (Settings → Machine Configuration → Instrument Name/Serial).
    It must exactly match the `instrument` column in the specimen table.

    Usage:
        integrator = ASTMDBIntegrator(conn, instrument="XN-1000")
        preview = integrator.build_preview(output)   # no writes; errors in report
        report  = integrator.commit(output)          # writes; raises on lookup error
    """

    def __init__(self, conn, instrument: str = None):
        """
        conn       — MySQL connection
        instrument — machine name/serial from Settings → Machine Configuration.
                     Must match specimen.instrument exactly.
                     If None or empty, lookup will always fail (instrument required).
        """
        if not instrument:
            LOG.warning(
                "ASTMDBIntegrator: instrument is not set. "
                "All specimen lookups will fail. "
                "Set instrument in Settings → Machine Configuration."
            )
        self.conn       = conn
        self.instrument = instrument or None

    # ------------------------------------------------------------------
    #  PUBLIC API
    # ------------------------------------------------------------------

    def build_preview(self, parse_output) -> PreviewReport:
        """
        Dry-run: build all rows that WOULD be inserted and check for
        duplicates and missing specimen lookups. Does NOT write anything.

        SpecimenLookupErrors are collected in report.lookup_errors and
        report.skipped_results (not raised) so the GUI can show ALL
        problematic channels/instruments in one pass.
        """
        report = PreviewReport()
        if parse_output is None:
            report.errors.append("parse_output is None — nothing to preview.")
            return report
        try:
            cur = self.conn.cursor(dictionary=True)
            try:
                self._process(parse_output, report, cur, dry_run=True)
            finally:
                cur.close()
        except Exception as exc:
            report.errors.append(f"Preview failed: {exc}")
            LOG.exception("build_preview failed")
        return report

    def commit(self, parse_output) -> PreviewReport:
        """
        Real INSERT. Wraps everything in a transaction; rolls back on error.

        Raises SpecimenLookupError immediately on the first result whose
        channel + instrument pair is not in the specimen table, so the GUI
        can show the dialog box before any data is written.

        Returns PreviewReport (with lookup_errors list) if caller prefers
        not to use exceptions — but the exception is always raised first
        so the GUI must catch it.
        """
        report = PreviewReport()
        cur = self.conn.cursor(dictionary=True)
        try:
            self._process(parse_output, report, cur, dry_run=False)
            self.conn.commit()
            LOG.info(
                "DB commit: %d orders, %d results, %d skipped",
                len(report.order_rows), len(report.result_rows),
                len(report.skipped_results),
            )
        except SpecimenLookupError:
            self.conn.rollback()
            raise                           # re-raise so GUI shows dialog
        except Exception as exc:
            self.conn.rollback()
            report.errors.append(f"Transaction rolled back: {exc}")
            LOG.exception("DB commit failed, rolled back")
        finally:
            cur.close()
        return report

    # ------------------------------------------------------------------
    #  INTERNAL
    # ------------------------------------------------------------------

    def _process(self, parse_output, report: PreviewReport,
                 cur, dry_run: bool):
        for msg in parse_output.messages:
            hdr    = msg.get("header", {})
            msg_dt = hdr.get("datetime")

            for patient in msg.get("patients", []):
                for order in patient.get("orders", []):
                    sample_id    = order.get("sample_id") or None
                    patient_id   = patient.get("patient_id") or None
                    patient_name = self._fmt_name(patient.get("name"))

                    date_str, time_str, dt_str = self._split_dt(
                        order.get("collection_dt") or msg_dt
                    )

                    orow = OrderRow(
                        sample_id    = sample_id,
                        patient_id   = patient_id,
                        patient_name = patient_name,
                        date         = date_str,
                        time         = time_str,
                        instrument   = self.instrument,
                    )

                    if sample_id and self._order_exists(cur, sample_id):
                        report.duplicate_orders.append(sample_id)
                    else:
                        report.order_rows.append(orow)
                        if not dry_run:
                            self._insert_order(cur, orow)

                    for result in order.get("results", []):
                        test_id       = result.get("test_id") or {}
                        channel       = test_id.get("short_name") or None
                        raw_test_code = result.get("test_code") or None

                        # ---- specimen lookup: channel + instrument (production) ----
                        try:
                            spec = self._lookup_specimen(cur, channel, sample_id)
                        except SpecimenLookupError as lookup_err:
                            # Always record in skipped_results for the report
                            report.skipped_results.append(SkippedResult(
                                sample_id  = sample_id,
                                test_code  = raw_test_code,
                                channel    = channel,
                                instrument = self.instrument,
                                reason     = lookup_err.message,
                                missing    = lookup_err.missing,
                            ))
                            report.lookup_errors.append(lookup_err)
                            LOG.warning(lookup_err.detail)

                            if not dry_run:
                                # In commit mode: stop immediately and let
                                # commit() roll back + re-raise for GUI dialog
                                raise

                            # In dry_run / preview mode: collect all errors,
                            # then continue so caller sees ALL problems at once
                            continue

                        # ALL mapped values come from specimen — not from ASTM message
                        rrow = ResultRow(
                            sample_id    = sample_id,
                            patient_id   = patient_id,
                            universal_id = spec.get("specimen"),
                            measurement  = result.get("value") or None,
                            units        = spec.get("si_unit") or None,
                            test_code    = spec.get("test_code") or None,
                            order_no     = spec.get("order_no") or None,
                            test_group   = spec.get("test_group") or None,
                            date         = dt_str,
                            instrument   = spec.get("instrument") or None,
                            section      = spec.get("section") or None,
                            sub_section  = spec.get("test_name") or None,
                        )
                        report.result_rows.append(rrow)
                        if not dry_run:
                            self._insert_result(cur, rrow)

    # ------------------------------------------------------------------
    #  DB HELPERS
    # ------------------------------------------------------------------

    def _order_exists(self, cur, sample_id: str) -> bool:
        cur.execute(
            "SELECT id FROM `order` WHERE sample_id = %s LIMIT 1",
            (sample_id,)
        )
        return cur.fetchone() is not None

    def _lookup_specimen(
        self,
        cur,
        channel:   Optional[str],
        sample_id: Optional[str] = None,
    ) -> Dict:
        """
        PRODUCTION MODE: channel AND instrument must both match.

        Lookup strategy (two-step for a precise error message):
          1. Does any row with this channel exist?          → if not: missing='channel'
          2. Does any row with channel + instrument exist?  → if not: missing='instrument'
          3. Both found → return the row.

        Raises SpecimenLookupError with the correct `missing` field so the
        GUI dialog can tell the user exactly what to fix.

        If instrument is not configured, step 2 always fails with missing='instrument'.
        """
        if not channel:
            raise SpecimenLookupError(
                channel=channel,
                instrument=self.instrument,
                missing="both",
                sample_id=sample_id,
            )

        # Step 1 — does the channel exist at all?
        cur.execute(
            "SELECT 1 FROM specimen WHERE channel = %s LIMIT 1",
            (channel,)
        )
        channel_exists = cur.fetchone() is not None

        if not channel_exists:
            raise SpecimenLookupError(
                channel=channel,
                instrument=self.instrument,
                missing="channel",
                sample_id=sample_id,
            )

        # Step 2 — does channel + instrument exist?
        cur.execute(
            "SELECT * FROM specimen WHERE channel = %s AND instrument = %s LIMIT 1",
            (channel, self.instrument)
        )
        row = cur.fetchone()

        if row is None:
            raise SpecimenLookupError(
                channel=channel,
                instrument=self.instrument,
                missing="instrument",
                sample_id=sample_id,
            )

        return row

    def _insert_order(self, cur, row: OrderRow):
        sql = """
            INSERT INTO `order`
                (sample_id, patient_id, patient_name, date, time, instrument)
            VALUES
                (%(sample_id)s, %(patient_id)s, %(patient_name)s,
                 %(date)s, %(time)s, %(instrument)s)
        """
        cur.execute(sql, row.to_dict())

    def _insert_result(self, cur, row: ResultRow):
        sql = """
            INSERT INTO result
                (sample_id, patient_id, universal_id, measurement, units,
                 test_code, order_no, test_group, date, instrument,
                 section, sub_section)
            VALUES
                (%(sample_id)s, %(patient_id)s, %(universal_id)s, %(measurement)s, %(units)s,
                 %(test_code)s, %(order_no)s, %(test_group)s, %(date)s, %(instrument)s,
                 %(section)s, %(sub_section)s)
        """
        cur.execute(sql, row.to_dict())

    # ------------------------------------------------------------------
    #  FORMATTING HELPERS
    # ------------------------------------------------------------------

    @staticmethod
    def _fmt_name(name_dict: Optional[Dict]) -> Optional[str]:
        if not name_dict:
            return None
        parts = [name_dict.get("last"), name_dict.get("first"), name_dict.get("middle")]
        parts = [p for p in parts if p]
        return " ".join(parts) if parts else None

    @staticmethod
    def _split_dt(iso: Optional[str]) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        """
        Split ISO datetime string into (date_str, time_str, datetime_str).
        Accepts 'YYYY-MM-DDTHH:MM:SS' or 'YYYYMMDDHHMMSS'.
        """
        if not iso:
            return None, None, None
        try:
            s = iso.replace("T", "").replace("-", "").replace(":", "").replace(" ", "")
            if len(s) >= 14:
                dt = datetime.datetime(
                    int(s[0:4]), int(s[4:6]), int(s[6:8]),
                    int(s[8:10]), int(s[10:12]), int(s[12:14])
                )
            elif len(s) >= 8:
                dt = datetime.datetime(int(s[0:4]), int(s[4:6]), int(s[6:8]))
            else:
                return None, None, None
            return (
                dt.strftime("%Y-%m-%d"),
                dt.strftime("%H:%M:%S"),
                dt.strftime("%Y-%m-%d %H:%M:%S"),
            )
        except (ValueError, IndexError):
            return None, None, None


# ============================================================================
#  GUI INTEGRATION EXAMPLES
# ============================================================================
#
# ── Tkinter ──────────────────────────────────────────────────────────────────
#
#   from tkinter import messagebox
#
#   try:
#       report = integrator.commit(parse_output)
#   except SpecimenLookupError as e:
#       messagebox.showerror(e.title, e.message)
#
# ── PyQt5/PyQt6 ──────────────────────────────────────────────────────────────
#
#   from PyQt5.QtWidgets import QMessageBox
#
#   try:
#       report = integrator.commit(parse_output)
#   except SpecimenLookupError as e:
#       box = QMessageBox()
#       box.setIcon(QMessageBox.Critical)
#       box.setWindowTitle(e.title)
#       box.setText(e.message)
#       box.setDetailedText(e.detail)
#       box.exec_()
#
# ── Preview mode (show ALL problems before committing) ────────────────────────
#
#   report = integrator.build_preview(parse_output)
#   if report.lookup_errors:
#       for err in report.lookup_errors:
#           show_dialog(err.title, err.message)   # your dialog helper
#   elif report.errors:
#       show_dialog("Error", "\n".join(report.errors))
#   else:
#       # safe to commit
#       integrator.commit(parse_output)
#
# ── What each missing value means for the user ───────────────────────────────
#
#   missing='channel'     → channel not in specimen table at all
#                           Fix: add the channel row in the specimen table
#
#   missing='instrument'  → channel exists but not for this instrument
#                           Fix: check Settings → Machine Configuration,
#                                or add a specimen row for this instrument
#
#   missing='both'        → channel is None/empty (ASTM parse issue)
#                           Fix: check ASTM message test_id.short_name mapping
#
# =============================================================================