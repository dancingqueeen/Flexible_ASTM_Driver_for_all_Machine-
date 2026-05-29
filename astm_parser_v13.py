#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ASTM Universal Parser - v13.0  (Three-Bug Fix Release)
==========================================================================================

A production-grade, universal ASTM E1381/E1394 parser with enhanced cleaning pipeline.
NO network connections. NO serial ports. NO database insertion.
PURE parsing + sanitization logic — universal across all laboratory analyzers.

GUI is in astm_parser_v13.py (separate file).

WHAT'S NEW IN v13.0 (vs v12.0) — "Three-Bug Fix Release"
--------------------------------------------------------------
    [BUG-1] sanitize_test_code() — Method-Suffix Skip
    [BUG-2] location field — Residual &S& escape not stripped
    [BUG-3] &F& inside a component → sender name corruption

PIPELINE
--------
    raw text / bytes
        |
        v
    [1] Frame Assembler (E1381)
    [2] Record Splitter
    [3] Manufacturer Identifier
    [4] Vendor Pre-Processor
    [5] Deterministic State Machine
    [6] Post-Processor
    [7] Sanitization Layer  (v9+)
    [8] Intelligence Layer  (v10)
    [9] DB Hardening Layer  (v11)
   [10] Output Model

USAGE
-----
    # Command line (headless)
    python3 astm_parser_v13.py myfile.astm

    python3 astm_parser_v13.py --selftest
"""

from __future__ import annotations

import re
import json
import sys
import logging
import argparse
import hashlib
from pathlib import Path
import yaml
from datetime import datetime
from typing import (
    Dict, List, Any, Optional, Tuple, Callable, Union
)
from dataclasses import dataclass, field, asdict
from enum import Enum
from copy import deepcopy


# ============================================================================
#  LOGGING
# ============================================================================

LOG = logging.getLogger("astm.parser")


def _load_numeric_test_map() -> dict:
    try:
        path = Path(__file__).parent / "adapters" / "test_code_map.yaml"
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
            return {str(k): v for k, v in (data or {}).items()}
    except Exception:
        return {}

_NUMERIC_TEST_CODE_MAP = _load_numeric_test_map()




def configure_logging(level: int = logging.WARNING) -> None:
    if not LOG.handlers:
        h = logging.StreamHandler()
        h.setFormatter(logging.Formatter(
            "%(asctime)s [%(levelname)s] astm.parser: %(message)s",
            datefmt="%H:%M:%S"
        ))
        LOG.addHandler(h)
    LOG.setLevel(level)


# ============================================================================
#  ASTM CONTROL CHARACTERS  (ASTM E1381 §7)
# ============================================================================

STX = 0x02
ETX = 0x03
EOT = 0x04
ENQ = 0x05
ACK = 0x06
NAK = 0x15
ETB = 0x17
CR  = 0x0D
LF  = 0x0A

CTRL_BYTES = frozenset([STX, ETX, EOT, ENQ, ACK, NAK, ETB, CR, LF])


# ============================================================================
#  PART 1 — FRAME ASSEMBLER  (E1381 transport layer)
# ============================================================================

@dataclass
class FrameStats:
    frames_received: int = 0
    frames_lrc_ok:   int = 0
    frames_lrc_bad:  int = 0
    frames_seq_bad:  int = 0
    messages_assembled: int = 0


class FrameAssembler:
    def __init__(self, strict_lrc: bool = False, strict_seq: bool = False):
        self._buf = bytearray()
        self._frames: List[str] = []
        self._expected_seq: Optional[int] = None
        self.strict_lrc = strict_lrc
        self.strict_seq = strict_seq
        self.stats = FrameStats()

    def feed_bytes(self, data: bytes) -> List[str]:
        out: List[str] = []
        self._buf.extend(data)
        while True:
            n, msg = self._try_extract_one()
            if n == 0:
                break
            del self._buf[:n]
            if msg is not None:
                out.append(msg)
        return out

    def flush(self) -> Optional[str]:
        if self._frames:
            msg = "\r".join(self._frames)
            self._reset_message()
            self.stats.messages_assembled += 1
            return msg
        return None

    def _try_extract_one(self) -> Tuple[int, Optional[str]]:
        if not self._buf:
            return 0, None

        b0 = self._buf[0]

        if b0 == ENQ:
            return 1, None
        if b0 in (ACK, NAK):
            return 1, None
        if b0 == EOT:
            self.stats.messages_assembled += 1
            msg = "\r".join(self._frames) if self._frames else None
            self._reset_message()
            return 1, msg
        if b0 != STX:
            LOG.debug("FrameAssembler: skipping noise byte 0x%02X", b0)
            return 1, None

        end_idx = -1
        for i in range(1, len(self._buf)):
            if self._buf[i] in (ETB, ETX):
                end_idx = i
                break

        if end_idx < 0:
            return 0, None

        if len(self._buf) < end_idx + 3:
            return 0, None

        lrc_byte_a = self._buf[end_idx + 1]
        lrc_byte_b = self._buf[end_idx + 2]

        lrc_given: Optional[int] = None
        consumed_extra = 3

        if 0x30 <= lrc_byte_a <= 0x39 or 0x41 <= lrc_byte_a <= 0x46 or 0x61 <= lrc_byte_a <= 0x66:
            try:
                lrc_given = int(bytes([lrc_byte_a, lrc_byte_b]).decode("ascii"), 16)
            except (ValueError, UnicodeDecodeError):
                lrc_given = None

        tail_start = end_idx + 1 + 2
        if tail_start < len(self._buf) and self._buf[tail_start] == CR:
            consumed_extra += 1
            tail_start += 1
        if tail_start < len(self._buf) and self._buf[tail_start] == LF:
            consumed_extra += 1

        total_consumed = end_idx + consumed_extra

        body = bytes(self._buf[1:end_idx + 1])
        lrc_calc = self._compute_lrc(body)

        self.stats.frames_received += 1

        if lrc_given is not None and lrc_given != lrc_calc:
            self.stats.frames_lrc_bad += 1
            LOG.warning(
                "FrameAssembler: LRC mismatch — given=0x%02X calc=0x%02X body=%r",
                lrc_given, lrc_calc, body[:40]
            )
            if self.strict_lrc:
                LOG.warning("FrameAssembler: strict_lrc — discarding frame")
                return total_consumed, None
        else:
            self.stats.frames_lrc_ok += 1

        seq_byte = self._buf[1]
        if 0x30 <= seq_byte <= 0x37:
            seq = seq_byte - 0x30
            if self._expected_seq is None:
                self._expected_seq = seq
            elif seq != self._expected_seq:
                self.stats.frames_seq_bad += 1
                LOG.warning(
                    "FrameAssembler: seq mismatch — got %d expected %d",
                    seq, self._expected_seq
                )
                if self.strict_seq:
                    return total_consumed, None
            self._expected_seq = (seq + 1) % 8

        record_bytes = bytes(self._buf[2:end_idx])
        record_text = record_bytes.decode("latin-1", "replace").rstrip("\r")
        self._frames.append(record_text)

        return total_consumed, None

    @staticmethod
    def _compute_lrc(body: bytes) -> int:
        return (256 - (sum(body) & 0xFF)) & 0xFF

    def _reset_message(self):
        self._frames = []
        self._expected_seq = None


# ============================================================================
#  PART 2 — DELIMITER DETECTION + RECORD SPLITTING
# ============================================================================

@dataclass
class Delimiters:
    field:     str = "|"
    repeat:    str = "\\"
    component: str = "^"
    escape:    str = "&"

    @classmethod
    def from_h_record(cls, h_line: str) -> "Delimiters":
        if not h_line:
            return cls()
        line = h_line.strip()
        if not line or line[0].upper() != "H":
            return cls()

        if len(line) < 2:
            return cls()
        fs = line[1]

        d = cls(field=fs)

        spec_start = 2
        spec_end = line.find(fs, spec_start)
        if spec_end < 0:
            spec_end = len(line)
        spec = line[spec_start:spec_end]

        # v13 [BUG-4 FIX]: collapse double-backslash from GUI paste
        if spec.startswith("\\\\") and len(spec) == 4:
            spec = spec[1:]

        if len(spec) >= 1:
            d.repeat    = spec[0]
        if len(spec) >= 2:
            d.component = spec[1]
        if len(spec) >= 3:
            d.escape    = spec[2]

        return d

    def to_dict(self) -> Dict[str, str]:
        return {
            "field":     self.field,
            "repeat":    self.repeat,
            "component": self.component,
            "escape":    self.escape,
        }


def detect_delimiters(text: str) -> Delimiters:
    for line in re.split(r"[\r\n]+", text):
        line = line.strip()
        if line and line[0].upper() == "H":
            return Delimiters.from_h_record(line)

    candidates = "|^\\&~!#@"
    counts = {c: text.count(c) for c in candidates}
    best = max(counts, key=counts.get) if any(counts.values()) else "|"
    LOG.info("detect_delimiters: no H record found; guessed field sep=%r", best)
    return Delimiters(field=best)


# ============================================================================
#  ESCAPE NORMALIZATION
# ============================================================================

def normalize_escape_sequences(value: str, d: Delimiters, inside_component: bool = False) -> str:
    if not value or d.escape not in value:
        return value

    e = re.escape(d.escape)

    f_expansion = "" if inside_component else d.field
    standard = {
        f"{d.escape}F{d.escape}": f_expansion,
        f"{d.escape}S{d.escape}": d.component,
        f"{d.escape}R{d.escape}": d.repeat,
        f"{d.escape}E{d.escape}": d.escape,
        f"{d.escape}H{d.escape}": "",
        f"{d.escape}N{d.escape}": "",
    }
    for k, v in standard.items():
        value = value.replace(k, v)

    def _hex_sub(m: re.Match) -> str:
        try:
            return chr(int(m.group(1), 16))
        except ValueError:
            return m.group(0)

    value = re.sub(e + r"X([0-9A-Fa-f]{2})" + e, _hex_sub, value)
    value = re.sub(e + r"Z[^" + e + r"]*" + e, "", value)
    value = re.sub(e + r"[A-Za-z][^" + e + r"]*" + e, "", value)

    return value


# ============================================================================
#  FIELD CLEANING + COMPONENT PARSING
# ============================================================================

def _clean_scalar(raw: str, d: Delimiters, inside_component: bool = False) -> Optional[str]:
    if raw is None:
        return None
    v = normalize_escape_sequences(raw, d, inside_component=inside_component).strip()
    return v if v else None


def _parse_field(raw: str, d: Delimiters) -> Any:
    if raw is None:
        return None
    raw = raw.strip()
    if not raw:
        return None

    if d.repeat in raw:
        parts = raw.split(d.repeat)
        result = [_parse_field(p, d) for p in parts]
        return result

    if d.component in raw:
        comps = [_clean_scalar(c, d, inside_component=True) for c in raw.split(d.component)]
        while comps and comps[-1] is None:
            comps.pop()
        if not comps:
            return None
        if len(comps) == 1:
            return comps[0]
        return comps

    return _clean_scalar(raw, d)


def split_record(line: str, d: Delimiters) -> Tuple[str, List[Any]]:
    if not line:
        return "", []

    raw_parts = line.split(d.field)
    rec_type = raw_parts[0].strip().upper()[:1] if raw_parts else ""
    fields: List[Any] = [rec_type]

    for raw in raw_parts[1:]:
        fields.append(_parse_field(raw, d))

    return rec_type, fields


# ============================================================================
#  DATE/TIME NORMALIZATION  (ISO-8601)
# ============================================================================

_DT_PATTERNS: List[Tuple[str, str]] = [
    (r"^\d{14}$",     "%Y%m%d%H%M%S"),
    (r"^\d{12}$",     "%Y%m%d%H%M"),
    (r"^\d{8}$",      "%Y%m%d"),
    (r"^\d{6}$",      "%y%m%d"),
    (r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$", "%Y-%m-%dT%H:%M:%S"),
    (r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$", "%Y-%m-%d %H:%M:%S"),
    (r"^\d{4}-\d{2}-\d{2}$",              "%Y-%m-%d"),
    (r"^\d{2}/\d{2}/\d{4}$",             "%m/%d/%Y"),
    (r"^\d{2}/\d{2}/\d{4} \d{2}:\d{2}$", "%m/%d/%Y %H:%M"),
    (r"^\d{2}\.\d{2}\.\d{4}$",           "%d.%m.%Y"),
]


def normalize_datetime(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    raw = raw.strip()
    if not raw:
        return None

    for pattern, fmt in _DT_PATTERNS:
        if re.match(pattern, raw):
            try:
                dt = datetime.strptime(raw, fmt)
                if "%H" in fmt:
                    return dt.strftime("%Y-%m-%dT%H:%M:%S")
                else:
                    return dt.strftime("%Y-%m-%d")
            except ValueError:
                continue

    LOG.debug("normalize_datetime: could not parse %r", raw)
    return raw


# ============================================================================
#  FIELD EXTRACTION HELPERS
# ============================================================================

def _first(v: Any) -> Optional[str]:
    if v is None:
        return None
    if isinstance(v, list):
        for item in v:
            r = _first(item)
            if r is not None:
                return r
        return None
    s = str(v).strip()
    return s or None


def _components(v: Any) -> List[Optional[str]]:
    if v is None:
        return []
    if isinstance(v, list):
        result: List[Optional[str]] = []
        for item in v:
            if isinstance(item, list):
                result.extend(_components(item))
            elif item is None:
                result.append(None)
            else:
                s = str(item).strip()
                result.append(s if s else None)
        return result
    s = str(v).strip()
    return [s if s else None]


def _comp(v: Any, index: int) -> Optional[str]:
    cs = _components(v)
    if index < len(cs):
        x = cs[index]
        return x if x not in (None, "") else None
    return None


def _get(fields: List[Any], idx: int) -> Any:
    return fields[idx] if idx < len(fields) else None


def _get_str(fields: List[Any], idx: int) -> Optional[str]:
    return _first(_get(fields, idx))


def _get_dt(fields: List[Any], idx: int) -> Optional[str]:
    return normalize_datetime(_get_str(fields, idx))


def _all_flat_strings(v: Any) -> List[str]:
    out: List[str] = []
    if v is None:
        return out
    if isinstance(v, list):
        for item in v:
            out.extend(_all_flat_strings(item))
    else:
        s = str(v).strip()
        if s:
            out.append(s)
    return out


# ============================================================================
#  PART 3 — MANUFACTURER IDENTIFICATION
# ============================================================================

_MANUFACTURER_FINGERPRINTS: List[Tuple[str, str]] = [
    ("sysmex",      "sysmex"),
    ("xn-",         "sysmex"), ("xn ",         "sysmex"),
    ("xs-",         "sysmex"), ("xt-",         "sysmex"),
    ("xp-",         "sysmex"), ("xe-",         "sysmex"),
    ("xr-",         "sysmex"), ("xr ",         "sysmex"),
    ("sf-",         "sysmex"),
    ("ca-",         "sysmex_ca"),
    ("ca500",       "sysmex_ca"), ("ca600",       "sysmex_ca"),
    ("ca1500",      "sysmex_ca"),
    ("roche",       "roche"),
    ("cobas",       "roche"),
    ("elecsys",     "roche"),
    ("hitachi",     "roche"),
    ("modular",     "roche"),
    ("integra",     "roche"),
    ("omni s",      "roche"), ("omni c",      "roche"),
    ("abbott",      "abbott"),
    ("architect",   "abbott"),
    ("alinity",     "abbott"),
    ("cell-dyn",    "abbott"), ("celldyn",     "abbott"),
    ("sapphire",    "abbott"),
    ("aeroset",     "abbott"),
    ("beckman",     "beckman"),
    ("coulter",     "beckman"),
    ("dxi",         "beckman"),
    ("dxh",         "beckman"),
    ("dxc",         "beckman"),
    ("unicel",      "beckman"),
    ("au480",       "beckman"), ("au680",       "beckman"),
    ("au5800",      "beckman"), ("au5421",      "beckman"),
    ("lh 750",      "beckman"), ("lh750",       "beckman"),
    ("lh 780",      "beckman"),
    ("mindray",     "mindray"),
    ("bc-",         "mindray"), ("bs-",         "mindray"),
    ("bf-",         "mindray"), ("cl-",         "mindray"),
    ("cad-",        "mindray"),
    ("siemens",     "siemens"),
    ("advia",       "siemens"),
    ("dimension",   "siemens"),
    ("atellica",    "siemens"),
    ("centaur",     "siemens"),
    ("vista",       "siemens"),
    ("immulite",    "siemens"),
    ("ortho",       "ortho"),
    ("vitros",      "ortho"),
    ("orthoclinical","ortho"),
    ("bio-rad",     "biorad"),
    ("biorad",      "biorad"),
    ("d-100",       "biorad"), ("d100",        "biorad"),
    ("variant",     "biorad"),
    ("d-10",        "biorad"),
    ("ih-500",      "biorad"),
    ("snibe",       "snibe"),
    ("maglumi",     "snibe"),
    ("tosoh",       "tosoh"),
    ("g8 ",         "tosoh"), ("g11 ",        "tosoh"),
    ("stago",       "stago"),
    ("sta-",        "stago"),
    ("diasorin",    "diasorin"),
    ("liaison",     "diasorin"),
    ("quidel",      "quidel"),
    ("sofia",       "quidel"),
    ("biomerieux",  "biomerieux"),
    ("biomérieux",  "biomerieux"),
    ("vidas",       "biomerieux"),
    ("vitek",       "biomerieux"),
    ("werfen",      "werfen"),
    ("acl ",        "werfen"),
    ("horiba",      "horiba"),
    ("yumizen",     "horiba"),
    ("pentra",      "horiba"),
    ("nihon kohden","nihon_kohden"),
    ("nihon-kohden","nihon_kohden"),
]


def identify_manufacturer(header_fields: List[Any]) -> str:
    blob = " ".join(_all_flat_strings(header_fields)).lower()
    for needle, key in _MANUFACTURER_FINGERPRINTS:
        if needle in blob:
            LOG.debug("identify_manufacturer: matched %r -> %s", needle, key)
            return key
    LOG.debug("identify_manufacturer: no match in %r...", blob[:80])
    return "generic"


# ============================================================================
#  PART 4 — VENDOR PRE-PROCESSORS
# ============================================================================

RecordTuple = Tuple[str, List[Any]]


def preprocess_records(
    records: List[RecordTuple],
    manufacturer: str,
) -> List[RecordTuple]:
    fixer = _FIXERS.get(manufacturer) or _FIXERS.get("generic")
    if fixer is None:
        return records
    return [fixer(rt, list(f)) for (rt, f) in records]


def _fix_generic(rt: str, f: List[Any]) -> RecordTuple:
    return rt, f

def _fix_sysmex(rt: str, f: List[Any]) -> RecordTuple:
    return rt, f


def _fix_roche(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        flag_idx = 6
        if len(f) > flag_idx:
            flag_raw = _first(f[flag_idx])
            if flag_raw == ">>":
                f[flag_idx] = "HH"
            elif flag_raw == "<<":
                f[flag_idx] = "LL"
            elif flag_raw == ">":
                f[flag_idx] = "H"
            elif flag_raw == "<":
                f[flag_idx] = "L"

        unit_idx = 4
        if len(f) > unit_idx and isinstance(f[unit_idx], list):
            f[unit_idx] = f[unit_idx][0] if f[unit_idx] else None

    return rt, f


def _fix_abbott(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        flag_idx = 6
        if len(f) > val_idx:
            val_raw = _first(f[val_idx])
            if val_raw and len(val_raw) >= 2 and val_raw[0] in ("<", ">"):
                prefix = val_raw[0]
                f[val_idx] = val_raw[1:].lstrip()
                if len(f) <= flag_idx:
                    f.extend([None] * (flag_idx + 1 - len(f)))
                if not _first(f[flag_idx]):
                    f[flag_idx] = "L" if prefix == "<" else "H"

        nature_idx = 7
        if len(f) > nature_idx:
            nature = _first(f[nature_idx])
            if nature and "critical" in nature.lower():
                f[nature_idx] = "CC"

    return rt, f


def _fix_beckman(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        if len(f) > val_idx:
            val = _first(f[val_idx])
            if val:
                val = re.sub(r"\s*\(.*?\)\s*$", "", val).strip()
                f[val_idx] = val or None

        unit_idx = 4
        if len(f) > unit_idx:
            unit = _first(f[unit_idx])
            if unit:
                unit = re.sub(r"\s*\(.*?\)\s*$", "", unit).strip()
                f[unit_idx] = unit or None

    return rt, f


def _fix_mindray(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "O":
        test_idx = 4
        if len(f) > test_idx and isinstance(f[test_idx], list):
            first = f[test_idx][0] if f[test_idx] else None
            if isinstance(first, list):
                f[test_idx] = first
            else:
                f[test_idx] = first

    if rt == "R":
        flag_idx = 6
        if len(f) > flag_idx and isinstance(f[flag_idx], list):
            f[flag_idx] = f[flag_idx][0]

    return rt, f


def _fix_siemens(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        flag_idx = 6
        if len(f) > flag_idx:
            flag = _first(f[flag_idx])
            if flag:
                normalized = {
                    "ABOVE":    "H",
                    "BELOW":    "L",
                    "CRITICAL": "CC",
                    "CR":       "CC",
                    "HIGH":     "H",
                    "LOW":      "L",
                    "NORMAL":   "N",
                }.get(flag.upper(), flag)
                f[flag_idx] = normalized

        val_idx = 3
        if len(f) > val_idx:
            val = _first(f[val_idx])
            if val:
                val = re.sub(r"\s*\(prelim\w*\)\s*$", "", val, flags=re.IGNORECASE).strip()
                f[val_idx] = val or None

        status_idx = 8
        if len(f) > status_idx:
            status = _first(f[status_idx])
            if status and status.upper() == "FI":
                f[status_idx] = "F"

    return rt, f


def _fix_ortho(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        flag_idx = 6
        if len(f) > val_idx:
            val = _first(f[val_idx])
            if val:
                if val.upper() in ("<LLD", "< LLD", "BELOW LLD"):
                    f[val_idx] = None
                    if len(f) <= flag_idx:
                        f.extend([None] * (flag_idx + 1 - len(f)))
                    if not _first(f[flag_idx]):
                        f[flag_idx] = "L"
                elif val.upper() in (">ULD", "> ULD", "ABOVE ULD"):
                    f[val_idx] = None
                    if len(f) <= flag_idx:
                        f.extend([None] * (flag_idx + 1 - len(f)))
                    if not _first(f[flag_idx]):
                        f[flag_idx] = "H"

    return rt, f


def _fix_biorad(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        if len(f) > val_idx and isinstance(f[val_idx], list):
            f[val_idx] = f[val_idx][0] if f[val_idx] else None

        test_idx = 2
        if len(f) > test_idx and isinstance(f[test_idx], list):
            cs = f[test_idx]
            while len(cs) < 4:
                cs.append(None)
            if not cs[3] and cs[1]:
                cs[3] = cs[1]
            f[test_idx] = cs

    return rt, f


def _fix_snibe(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        if len(f) > val_idx:
            val = _first(f[val_idx])
            if val and re.match(r"^[<>]\s+\d", val):
                val = val[0] + val[1:].lstrip()
                f[val_idx] = val

        flag_idx = 6
        if len(f) > flag_idx:
            flag = _first(f[flag_idx])
            if flag:
                if flag.upper() in ("H*", "HH", "CH"):
                    f[flag_idx] = "HH"
                elif flag.upper() in ("L*", "LL", "CL"):
                    f[flag_idx] = "LL"

    return rt, f


def _fix_tosoh(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "R":
        val_idx = 3
        if len(f) > val_idx and isinstance(f[val_idx], list):
            f[val_idx] = f[val_idx][0] if f[val_idx] else None

        unit_idx = 4
        if len(f) > unit_idx and isinstance(f[unit_idx], list):
            f[unit_idx] = f[unit_idx][0] if f[unit_idx] else None

    return rt, f


def _fix_stago(rt: str, f: List[Any]) -> RecordTuple:
    if rt == "O":
        test_idx = 4
        if len(f) > test_idx and isinstance(f[test_idx], list):
            cs = f[test_idx]
            while len(cs) < 4:
                cs.append(None)
            if not cs[3] and cs[0]:
                cs[3] = cs[0]
            f[test_idx] = cs

    if rt == "R":
        val_idx = 3
        if len(f) > val_idx:
            val = _first(f[val_idx])
            if val and val.startswith(">"):
                flag_idx = 6
                if len(f) <= flag_idx:
                    f.extend([None] * (flag_idx + 1 - len(f)))
                if not _first(f[flag_idx]):
                    f[flag_idx] = "H"
                f[val_idx] = val[1:].lstrip()

    return rt, f


_FIXERS: Dict[str, Callable[[str, List[Any]], RecordTuple]] = {
    "generic":      _fix_generic,
    "sysmex":       _fix_sysmex,
    "sysmex_ca":    _fix_sysmex,
    "roche":        _fix_roche,
    "abbott":       _fix_abbott,
    "beckman":      _fix_beckman,
    "mindray":      _fix_mindray,
    "siemens":      _fix_siemens,
    "ortho":        _fix_ortho,
    "biorad":       _fix_biorad,
    "snibe":        _fix_snibe,
    "tosoh":        _fix_tosoh,
    "stago":        _fix_stago,
    "diasorin":     _fix_generic,
    "quidel":       _fix_generic,
    "biomerieux":   _fix_generic,
    "werfen":       _fix_generic,
    "horiba":       _fix_generic,
    "nihon_kohden": _fix_generic,
}


# ============================================================================
#  PART 5 — STRICT FIELD MAPS  (E1394 1-based field indices)
# ============================================================================

def _test_code_extractor(v: Any) -> Optional[str]:
    cs = _components(v)
    for idx in (3, 2, 1, 0):
        if idx < len(cs) and cs[idx]:
            return cs[idx]
    return None


def _full_test_id_extractor(v: Any) -> Optional[Dict]:
    cs = _components(v)
    if not cs:
        return None
    result = {
        "local_code":  cs[0] if len(cs) > 0 else None,
        "manufacturer_code": cs[1] if len(cs) > 1 else None,
        "long_name":   cs[2] if len(cs) > 2 else None,
        "short_name":  cs[3] if len(cs) > 3 else None,
        "loinc":       cs[4] if len(cs) > 4 else None,
    }
    if all(v is None for v in result.values()):
        return None
    return result


_H_MAP: Dict[str, int] = {
    "delimiter_definition":  1,
    "message_control_id":    2,
    "access_password":       3,
    "sender_name":           4,
    "sender_address":        5,
    "reserved":              6,
    "sender_phone":          7,
    "characteristics":       8,
    "receiver_id":           9,
    "comments":              10,
    "processing_id":         11,
    "version":               12,
    "datetime":              13,
}

_P_MAP: Dict[str, int] = {
    "seq":               1,
    "practice_pid":      2,
    "lab_pid":           3,
    "patient_id":        4,
    "name_raw":          5,
    "mother_maiden":     6,
    "birthdate":         7,
    "sex":               8,
    "race":              9,
    "address":           10,
    "reserved":          11,
    "phone":             12,
    "physician":         13,
    "special_1":         14,
    "special_2":         15,
    "height":            16,
    "weight":            17,
    "diagnosis":         18,
    "medications":       19,
    "diet":              20,
    "practice_field_1":  21,
    "practice_field_2":  22,
    "admission_date":    23,
    "admission_status":  24,
    "location":          25,
}

_O_MAP: Dict[str, int] = {
    "seq":                  1,
    "sample_id":            2,
    "instrument_specimen":  3,
    "test_id_raw":          4,
    "priority":             5,
    "requested_dt":         6,
    "collection_dt":        7,
    "collection_end_dt":    8,
    "collection_volume":    9,
    "collector_id":         10,
    "action_code":          11,
    "danger_code":          12,
    "clinical_info":        13,
    "specimen_received_dt": 14,
    "specimen_descriptor":  15,
    "ordering_physician":   16,
    "physician_phone":      17,
    "user_field_1":         18,
    "user_field_2":         19,
    "lab_field_1":          20,
    "lab_field_2":          21,
    "results_reported_dt":  22,
    "instrument_charge":    23,
    "instrument_section":   24,
    "report_type":          25,
}

_R_MAP: Dict[str, int] = {
    "seq":                1,
    "test_id_raw":        2,
    "value":              3,
    "unit":               4,
    "reference_range":    5,
    "abnormal_flag":      6,
    "abnormality_nature": 7,
    "status":             8,
    "norms_change_dt":    9,
    "operator_id":        10,
    "test_started_dt":    11,
    "test_completed_dt":  12,
    "instrument_id":      13,
}

_C_MAP: Dict[str, int] = {
    "seq":    1,
    "source": 2,
    "text":   3,
    "ctype":  4,
}

_Q_MAP: Dict[str, int] = {
    "seq":               1,
    "starting_range_id": 2,
    "ending_range_id":   3,
    "universal_test_id": 4,
    "nature_of_request": 5,
    "begin_request_dt":  6,
    "end_request_dt":    7,
    "physician":         8,
    "physician_phone":   9,
    "user_field_1":      10,
    "user_field_2":      11,
    "status_codes":      12,
}

_L_MAP: Dict[str, int] = {
    "seq":              1,
    "termination_code": 2,
}


def _extract_h(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _H_MAP.items():
        raw = _get(fields, idx)
        if key == "datetime":
            d[key] = _get_dt(fields, idx)
        else:
            d[key] = _first(raw)
    sender_raw = _get(fields, 4)
    d["sender_components"] = [s for s in _all_flat_strings(sender_raw)]
    return d


def _extract_p(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _P_MAP.items():
        raw = _get(fields, idx)
        if key in ("birthdate", "admission_date"):
            d[key] = _get_dt(fields, idx)
        elif key == "name_raw":
            continue
        else:
            d[key] = _first(raw)
    name_raw = _get(fields, 5)
    d["name"] = _parse_name(name_raw)
    sex = d.get("sex")
    if sex:
        d["sex"] = _normalize_sex(sex)
    # v13 [BUG-2 FIX]: strip residual ASTM escape tokens from location field
    loc = d.get("location")
    if loc:
        if "&" in loc:
            loc = re.sub(r"&[A-Za-z][^&]*&", "", loc).strip()
        if loc and all(c in "^\\|" for c in loc):
            loc = None
        d["location"] = loc if loc else None
    return d


def _extract_o(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _O_MAP.items():
        raw = _get(fields, idx)
        if key in ("requested_dt", "collection_dt", "collection_end_dt",
                   "specimen_received_dt", "results_reported_dt"):
            d[key] = _get_dt(fields, idx)
        elif key == "test_id_raw":
            continue
        else:
            d[key] = _first(raw)
    test_raw = _get(fields, 4)
    d["test_code"] = _test_code_extractor(test_raw)
    d["test_id"]   = _full_test_id_extractor(test_raw)
    return d


def _extract_r(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _R_MAP.items():
        raw = _get(fields, idx)
        if key in ("norms_change_dt", "test_started_dt", "test_completed_dt"):
            d[key] = _get_dt(fields, idx)
        elif key == "test_id_raw":
            continue
        elif key == "value":
            raw_val = _first(raw)
            d[key] = sanitize_value(raw_val)
        elif key == "unit":
            d[key] = _normalize_unit(_first(raw))
        elif key == "abnormal_flag":
            d[key] = _normalize_flag(_first(raw))
        elif key == "status":
            d[key] = _normalize_status(_first(raw))
        else:
            d[key] = _first(raw)
    test_raw = _get(fields, 2)
    raw_test_code = _test_code_extractor(test_raw)
    d["test_code"] = sanitize_test_code(raw_test_code)
    d["test_id"]   = _full_test_id_extractor(test_raw)
    ref_field_raw = _get(fields, 5)
    if isinstance(ref_field_raw, list):
        ref_parts = []
        for part in ref_field_raw:
            if isinstance(part, list):
                ref_parts.append("^".join(str(c) for c in part if c is not None))
            elif part is not None:
                ref_parts.append(str(part))
        ref_raw_for_enhanced = "\\".join(ref_parts)
        ref_raw = _first(ref_field_raw)
    else:
        ref_raw_for_enhanced = ref_field_raw
        ref_raw = _first(ref_field_raw)
    d["reference_range"] = ref_raw
    ref_result = _parse_reference_range_enhanced(ref_raw_for_enhanced)
    d["ref_lo"]           = ref_result["normal_low"]
    d["ref_hi"]           = ref_result["normal_high"]
    d["ref_range_normal"] = ref_result["normal_range_str"]
    d["ref_range_critical"] = ref_result["critical_range_str"]
    d["ref_range_type"]   = ref_result["range_type"]
    flag = d.get("abnormal_flag")
    d["severity"]       = get_severity(flag)
    d["critical_alert"] = d["severity"] == "CRITICAL"
    return d


def _extract_c(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _C_MAP.items():
        d[key] = _first(_get(fields, idx))
    return d


def _extract_q(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _Q_MAP.items():
        raw = _get(fields, idx)
        if key in ("begin_request_dt", "end_request_dt"):
            d[key] = _get_dt(fields, idx)
        else:
            d[key] = _first(raw)
    return d


def _extract_l(fields: List[Any]) -> Dict[str, Any]:
    d: Dict[str, Any] = {}
    for key, idx in _L_MAP.items():
        d[key] = _first(_get(fields, idx))
    return d


# ============================================================================
#  PART 5b — POST-PROCESSING HELPERS
# ============================================================================

def _parse_name(v: Any) -> Dict[str, Optional[str]]:
    cs = _components(v)
    return {
        "last":   cs[0] if len(cs) > 0 and cs[0] else None,
        "first":  cs[1] if len(cs) > 1 and cs[1] else None,
        "middle": cs[2] if len(cs) > 2 and cs[2] else None,
        "suffix": cs[3] if len(cs) > 3 and cs[3] else None,
        "title":  cs[4] if len(cs) > 4 and cs[4] else None,
    }


_SEX_MAP = {
    "m":      "M",  "male":   "M",  "1": "M",
    "f":      "F",  "female": "F",  "2": "F",
    "u":      "U",  "unknown":"U",  "0": "U",
    "o":      "O",  "other":  "O",
    "a":      "A",  "ambiguous": "A",
}


def _normalize_sex(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return _SEX_MAP.get(raw.lower(), raw.upper()[:1])


_FLAG_MAP = {
    "h":    "H",   "high":     "H",   "above":  "H",
    "l":    "L",   "low":      "L",   "below":  "L",
    "hh":   "HH",  "critical high": "HH",
    "ll":   "LL",  "critical low":  "LL",
    "cc":   "CC",  "critical": "CC",
    "a":    "A",   "abnormal": "A",
    "n":    "N",   "normal":   "N",
    "c":    "C",
    "d":    "D",
    "u":    "U",
    "w":    "W",
    "b":    "B",
    "vs":   "VS",  "very susceptible": "VS",
    "s":    "S",   "susceptible": "S",
    "r":    "R",   "resistant": "R",
    "i":    "I",   "intermediate": "I",
    "ms":   "MS",  "moderately susceptible": "MS",
    "pos":  "POS", "positive": "POS",
    "neg":  "NEG", "negative": "NEG",
    "nd":   "ND",  "not detected": "ND",
    "det":  "DET", "detected": "DET",
}


def _normalize_flag(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return _FLAG_MAP.get(raw.lower(), raw)


_STATUS_MAP = {
    "f":  "F",   "final":          "F",
    "p":  "P",   "preliminary":    "P",
    "c":  "C",   "corrected":      "C",
    "r":  "R",   "result entered": "R",
    "s":  "S",   "partial":        "S",
    "x":  "X",   "cancelled":      "X",
    "i":  "I",   "in progress":    "I",
    "a":  "A",
    "n":  "N",
    "d":  "D",   "deleted":        "D",
    "w":  "W",   "waved":          "W",
}


def _normalize_status(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    return _STATUS_MAP.get(raw.lower(), raw.upper())


_UNIT_ALIASES: Dict[str, str] = {
    "g/dl":      "g/dL",
    "g/l":       "g/L",
    "mg/dl":     "mg/dL",
    "mg/l":      "mg/L",
    "ug/dl":     "ug/dL",
    "ug/l":      "ug/L",
    "ng/dl":     "ng/dL",
    "ng/ml":     "ng/mL",
    "pg/ml":     "pg/mL",
    "u/l":       "U/L",
    "u/ml":      "U/mL",
    "iu/l":      "IU/L",
    "mu/ml":     "mIU/mL",
    "miu/ml":    "mIU/mL",
    "mmol/l":    "mmol/L",
    "umol/l":    "umol/L",
    "nmol/l":    "nmol/L",
    "pmol/l":    "pmol/L",
    "meq/l":     "mEq/L",
    "10^3/ul":   "10³/uL",
    "10*3/ul":   "10³/uL",
    "10e3/ul":   "10³/uL",
    "x10^3/ul":  "10³/uL",
    "x10*3/ul":  "10³/uL",
    "10^6/ul":   "10⁶/uL",
    "10*6/ul":   "10⁶/uL",
    "10e6/ul":   "10⁶/uL",
    "x10^6/ul":  "10⁶/uL",
    "x10*6/ul":  "10⁶/uL",
    "10^9/l":    "10⁹/L",
    "10*9/l":    "10⁹/L",
    "/ul":       "/uL",
    "/mm3":      "/uL",
    "%":         "%",
    "sec":       "s",
    "seconds":   "s",
    "msec":      "ms",
    "fl":        "fL",
    "mmhg":      "mmHg",
    "ratio":     "ratio",
    "inr":       "INR",
}


def _normalize_unit(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    raw = raw.strip()
    return _UNIT_ALIASES.get(raw.lower(), raw)


def _parse_reference_range(raw: Optional[str]) -> Tuple[Optional[float], Optional[float]]:
    if not raw:
        return None, None

    raw = raw.strip()

    m = re.match(
        r"^([<>]=?)?([+-]?\d+(?:\.\d+)?)\s*(?:-|to|–|—)\s*([<>]=?)?([+-]?\d+(?:\.\d+)?)$",
        raw, re.IGNORECASE
    )
    if m:
        try:
            lo = float(m.group(2))
            hi = float(m.group(4))
            return lo, hi
        except ValueError:
            pass

    m2 = re.match(r"^([<>]=?)\s*([+-]?\d+(?:\.\d+)?)$", raw)
    if m2:
        try:
            val = float(m2.group(2))
            op = m2.group(1)
            if op in ("<", "<="):
                return None, val
            else:
                return val, None
        except ValueError:
            pass

    m3 = re.match(r"^([+-]?\d+(?:\.\d+)?)$", raw)
    if m3:
        try:
            return None, float(m3.group(1))
        except ValueError:
            pass

    return None, None


# ============================================================================
#  PART 5c — v9 SANITIZATION LAYER
# ============================================================================

_NUMERIC_TEST_CODE_MAP: Dict[str, str] = {
    "4":   "ALT",
    "5":   "AST",
    "37":  "UA",
    "77":  "BUN",
    "227": "CREA",
    "1":   "Na",
    "2":   "K",
    "3":   "Cl",
    "6":   "AMY",
    "CO2": "CO2",
    "7":   "GLU",
    "8":   "Ca",
    "9":   "Mg",
    "10":  "Phos",
    "11":  "TP",
    "12":  "Alb",
    "13":  "Bili",
    "14":  "ALP",
    "15":  "GGT",
    "16":  "LDH",
    "17":  "CK",
    "18":  "Trig",
    "19":  "Chol",
    "20":  "HDL",
    "21":  "LDL",
    "22":  "Uric",
    "23":  "Iron",
    "24":  "TIBC",
    "25":  "Ferritin",
    "26":  "TSH",
    "27":  "FT4",
    "28":  "FT3",
    "29":  "T4",
    "30":  "T3",
    "31":  "PSA",
    "32":  "CEA",
    "33":  "AFP",
    "34":  "CA125",
    "35":  "CA199",
    "36":  "HbA1c",
    "38":  "CRP",
    "39":  "PCT",
    "40":  "IL6",
    "100": "WBC",
    "101": "RBC",
    "102": "HGB",
    "103": "HCT",
    "104": "MCV",
    "105": "MCH",
    "106": "MCHC",
    "107": "PLT",
    "108": "NEUT",
    "109": "LYMPH",
    "110": "MONO",
    "111": "EOS",
    "112": "BASO",
    "200": "PT",
    "201": "APTT",
    "202": "TT",
    "203": "Fibrinogen",
    "204": "INR",
    "205": "DD",
    "41":  "Lactate",
    "42":  "Ammonia",
    "43":  "B12",
    "44":  "Folate",
    "45":  "DHEA-S",
    "46":  "Cortisol",
    "47":  "LH",
    "48":  "FSH",
    "49":  "Estradiol",
    "50":  "Progesterone",
    "51":  "Testosterone",
    "52":  "Prolactin",
    "53":  "hCG",
    "54":  "Insulin",
    "55":  "C-Peptide",
    "56":  "Anti-TPO",
    "57":  "Anti-TG",
    "58":  "Anti-dsDNA",
    "59":  "ANA",
    "60":  "RF",
    "61":  "CCP",
    "62":  "ESR",
    "63":  "Prealbumin",
    "64":  "Transferrin",
    "65":  "Haptoglobin",
    "66":  "Ceruloplasmin",
    "67":  "Complement-C3",
    "68":  "Complement-C4",
    "69":  "IgA",
    "70":  "IgG",
    "71":  "IgM",
    "72":  "IgE",
    "73":  "Beta2-MG",
    "74":  "Myoglobin",
    "75":  "Troponin-I",
    "76":  "Troponin-T",
    "78":  "NT-proBNP",
    "79":  "BNP",
    "80":  "D-Dimer",
    "81":  "FDP",
    "82":  "Fibrinogen",
    "83":  "Anti-Xa",
    "84":  "Protein-C",
    "85":  "Protein-S",
    "86":  "ATIII",
    "87":  "vWF",
    "88":  "Lupus-AC",
    "89":  "ACA-IgG",
    "90":  "ACA-IgM",
    "91":  "Anti-B2GP1",
    "92":  "Reticulocytes",
    "93":  "NRBC",
    "94":  "Schistocytes",
    "95":  "Immature-Gran",
    "96":  "Immature-PLT",
    "97":  "MPV",
    "98":  "PDW",
    "99":  "RDW",
    "113": "BASO%",
    "114": "EOS%",
    "115": "MONO%",
    "116": "LYMPH%",
    "117": "NEUT%",
    "118": "IG%",
    "119": "Retic%",
    "120": "HGB-A1c",
    "206": "Fibrinogen-Act",
    "207": "vWF-Act",
    "208": "PLT-Aggreg",
    "209": "Thrombin-Time",
    "210": "Ecarin-CT",
}


def sanitize_test_code(raw: Optional[str]) -> Optional[str]:
    """
    v13 [BUG-1 FIX]: Clean a raw test code string.
    Skips method-suffix tokens (M/C) when a better candidate exists earlier.
    """
    if not raw:
        return None

    parts = [p.strip() for p in raw.split("^")]
    non_empty = [p for p in parts if p]
    if not non_empty:
        return None

    _METHOD_SUFFIXES = frozenset({"M", "C"})
    _VERSION_PATTERN = re.compile(r"^0+(\.0+)?$")

    candidate_idx = len(non_empty) - 1
    while candidate_idx > 0:
        tok = non_empty[candidate_idx]
        if _VERSION_PATTERN.match(tok):
            candidate_idx -= 1
            continue
        if tok in _METHOD_SUFFIXES:
            earlier = [p for p in non_empty[:candidate_idx]
                       if p and not _VERSION_PATTERN.match(p) and p not in _METHOD_SUFFIXES]
            if earlier:
                candidate_idx -= 1
                continue
        break

    code = non_empty[candidate_idx]

    stripped = re.sub(r"\.0+$", "", code).strip()

    if stripped in ("0", ""):
        earlier = [p for p in non_empty[:candidate_idx]
                   if p and not _VERSION_PATTERN.match(p) and p not in _METHOD_SUFFIXES]
        if earlier:
            code = re.sub(r"\.0+$", "", earlier[-1]).strip()
        else:
            return None
    else:
        code = stripped

    if re.match(r"^\d+$", code):
        code = _NUMERIC_TEST_CODE_MAP.get(code, code)

    return code if code else None


def sanitize_value(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    if raw.strip() in ("—", "-", ""):
        return None

    if "^" in raw:
        parts = [p.strip() for p in raw.split("^")]
        non_empty = [p for p in parts if p]
        return non_empty[0] if non_empty else None

    return raw.strip() or None


def _parse_reference_range_enhanced(raw: Optional[str]) -> Dict[str, Any]:
    result: Dict[str, Any] = {
        "normal_low":         None,
        "normal_high":        None,
        "normal_range_str":   None,
        "critical_low":       None,
        "critical_high":      None,
        "critical_range_str": None,
        "range_type":         "normal",
    }

    if not raw:
        return result

    raw = raw.strip()

    if "\\" in raw and "^" in raw:
        result["range_type"] = "complex"
        sub_ranges = raw.split("\\")

        def _parse_caret_range(s: str) -> Tuple[Optional[float], Optional[float], Optional[str]]:
            parts = [p.strip() for p in s.split("^")]
            lo: Optional[float] = None
            hi: Optional[float] = None
            try:
                if len(parts) >= 1 and parts[0]:
                    lo = float(parts[0])
            except ValueError:
                pass
            try:
                if len(parts) >= 2 and parts[1]:
                    hi = float(parts[1])
            except ValueError:
                pass
            range_str = None
            if lo is not None and hi is not None:
                range_str = f"{lo} – {hi}"
            elif lo is not None:
                range_str = f"≥ {lo}"
            elif hi is not None:
                range_str = f"≤ {hi}"
            return lo, hi, range_str

        if len(sub_ranges) >= 1:
            lo, hi, rs = _parse_caret_range(sub_ranges[0])
            result["normal_low"]       = lo
            result["normal_high"]      = hi
            result["normal_range_str"] = rs

        if len(sub_ranges) >= 2:
            lo, hi, rs = _parse_caret_range(sub_ranges[1])
            result["critical_low"]        = lo
            result["critical_high"]       = hi
            result["critical_range_str"]  = rs
            result["range_type"]          = "critical"

        return result

    if "^" in raw and "\\" not in raw:
        parts = [p.strip() for p in raw.split("^")]
        lo: Optional[float] = None
        hi: Optional[float] = None
        try:
            if len(parts) >= 1 and parts[0]:
                lo = float(parts[0])
        except ValueError:
            pass
        try:
            if len(parts) >= 2 and parts[1]:
                hi = float(parts[1])
        except ValueError:
            pass
        if lo is not None or hi is not None:
            result["normal_low"]  = lo
            result["normal_high"] = hi
            if lo is not None and hi is not None:
                result["normal_range_str"] = f"{lo} – {hi}"
            elif lo is not None:
                result["normal_range_str"] = f"≥ {lo}"
            elif hi is not None:
                result["normal_range_str"] = f"≤ {hi}"
            return result

    lo_f, hi_f = _parse_reference_range(raw)
    result["normal_low"]  = lo_f
    result["normal_high"] = hi_f
    if lo_f is not None and hi_f is not None:
        result["normal_range_str"] = f"{lo_f} – {hi_f}"
    elif lo_f is not None:
        result["normal_range_str"] = f"≥ {lo_f}"
    elif hi_f is not None:
        result["normal_range_str"] = f"≤ {hi_f}"
    elif raw:
        result["normal_range_str"] = raw

    return result


def get_severity(flag: Optional[str]) -> str:
    if not flag:
        return "NORMAL"
    f = flag.upper()
    if f in ("HH", "LL", "CC", "AA"):
        return "CRITICAL"
    if f in ("H", "L", "A", "C", "D", "U", "W", "B", "POS", "DET"):
        return "ABNORMAL"
    if f in ("VS", "S", "R", "I", "MS"):
        return "ABNORMAL"
    return "NORMAL"


def validate_record_completeness(record: Dict[str, Any]) -> Tuple[bool, str]:
    has_patient  = bool(record.get("patient_id"))
    has_sample   = bool(record.get("sample_id"))
    has_value    = bool(record.get("clean_value") or record.get("value"))

    if not has_patient and not has_sample:
        return False, "NO_IDENTIFIER"

    if not has_value:
        return False, "EMPTY_RESULT"

    return True, "VALID"


# ============================================================================
#  PART 5d — v10 INTELLIGENCE LAYER
# ============================================================================

def check_critical_alerts(results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in results if r.get("critical_alert") is True]


def filter_ghost_data(results: List[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    valid  = [r for r in results if r.get("completeness_status") == "VALID"]
    ghosts = [r for r in results if r.get("completeness_status") != "VALID"]
    return valid, ghosts


def intelligence_report(output: "ParseOutput") -> str:
    all_r   = output.all_results()
    n_total = len(all_r)
    n_crit  = sum(1 for r in all_r if r.get("critical_alert"))
    n_ghost = sum(1 for r in all_r if r.get("completeness_status") == "NO_IDENTIFIER")
    n_empty = sum(1 for r in all_r if r.get("completeness_status") == "EMPTY_RESULT")
    n_valid = sum(1 for r in all_r if r.get("completeness_status") == "VALID")

    crit_line  = f"  Critical alerts  : {n_crit}"
    if n_crit:
        crit_line += " → *** REQUIRES IMMEDIATE ACTION ***"
    ghost_line = f"  Ghost data       : {n_ghost}"
    if n_ghost:
        ghost_line += " → CANNOT BE REPORTED (no patient/sample ID)"

    return "\n".join([
        "=== ASTM Intelligence Layer v13.0 ===",
        f"  Results parsed   : {n_total}",
        crit_line,
        ghost_line,
        f"  Empty results    : {n_empty}",
        f"  Valid for report : {n_valid}",
        "=" * 38,
    ])


# ============================================================================
#  PART 5e — v11 DATABASE HARDENING LAYER
# ============================================================================

_METHOD_SUFFIX_SPACE_RE = re.compile(r'\s+[MC]\s*$')
_METHOD_SUFFIX_ATTACHED_RE = re.compile(r'(?<=[a-z])[MC]$', re.IGNORECASE)
_SYMBOL_RE = re.compile(
    r'[\u2000-\u27FF\u2600-\uFFFD\U0001F000-\U0010FFFF]'
)


def finalize_test_id(raw_test_code: Optional[str]) -> Optional[str]:
    if not raw_test_code:
        return None

    cleaned = _SYMBOL_RE.sub("", raw_test_code)
    cleaned = cleaned.strip()
    cleaned = _METHOD_SUFFIX_SPACE_RE.sub("", cleaned).strip()

    parts = cleaned.split()
    if len(parts) >= 2 and parts[0].upper() in ("M", "C"):
        cleaned = " ".join(parts[1:])

    return cleaned if cleaned else None


_LIMIT_PREFIX_RE = re.compile(r'^[<>]=?\s*')


def clean_value_for_db(sanitized_value: Optional[str]) -> Optional[float]:
    if not sanitized_value:
        return None

    raw = sanitized_value.strip()

    if "^" in raw:
        parts = [p.strip() for p in raw.split("^")]
        raw = next((p for p in parts if p), "")

    if not raw:
        return None

    if _LIMIT_PREFIX_RE.match(raw):
        return None

    try:
        return float(raw)
    except (ValueError, TypeError):
        return None


def normalize_datetime_for_db(iso_or_astm: Optional[str]) -> Optional[str]:
    if not iso_or_astm:
        return None

    iso = normalize_datetime(iso_or_astm)
    if not iso:
        return None

    return iso.replace("T", " ")


_DB_SEVERITY_MAP: Dict[str, str] = {
    "HH":       "CRITICAL",
    "LL":       "CRITICAL",
    "CC":       "CRITICAL",
    "AA":       "CRITICAL",
    "CRITICAL": "CRITICAL",
    "H":        "ABNORMAL",
    "L":        "ABNORMAL",
    "A":        "ABNORMAL",
    "*":        "ABNORMAL",
    "ABNORMAL": "ABNORMAL",
    "HIGH":     "ABNORMAL",
    "LOW":      "ABNORMAL",
    "ABOVE":    "ABNORMAL",
    "BELOW":    "ABNORMAL",
    "N":        "NORMAL",
    "NORMAL":   "NORMAL",
    "NEG":      "NORMAL",
    "NEGATIVE": "NORMAL",
    "ND":       "NORMAL",
    "":         "NORMAL",
}


def normalize_severity_for_db(raw_flag: Optional[str]) -> str:
    if not raw_flag:
        return "NORMAL"
    return _DB_SEVERITY_MAP.get(raw_flag.strip().upper(), "ABNORMAL")


def make_composite_key(
    patient_id: Optional[str],
    sample_id:  Optional[str],
    test_code:  Optional[str],
    datetime_str: Optional[str],
) -> str:
    def _norm(v: Optional[str]) -> str:
        return (v or "NULL").strip()

    raw = "|".join([
        _norm(patient_id),
        _norm(sample_id),
        _norm(test_code),
        _norm(datetime_str),
    ])
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def get_db_status(completeness_status: str) -> str:
    if completeness_status == "VALID":
        return "VALID"
    return "REVIEW_REQUIRED"


def apply_db_hardening(row: Dict[str, Any]) -> Dict[str, Any]:
    row["db_test_code"] = finalize_test_id(row.get("clean_test_code") or row.get("test_code"))
    row["db_value"] = clean_value_for_db(row.get("clean_value") or row.get("value"))
    row["db_collection_dt"]     = normalize_datetime_for_db(row.get("collection_dt"))
    row["db_test_started_dt"]   = normalize_datetime_for_db(row.get("test_started_dt"))
    row["db_test_completed_dt"] = normalize_datetime_for_db(row.get("test_completed_dt"))
    row["db_severity"] = normalize_severity_for_db(
        row.get("severity") or row.get("abnormal_flag")
    )
    row["composite_key"] = make_composite_key(
        patient_id   = row.get("patient_id"),
        sample_id    = row.get("sample_id"),
        test_code    = row.get("db_test_code"),
        datetime_str = row.get("db_test_completed_dt") or row.get("db_collection_dt"),
    )
    row["db_status"] = get_db_status(row.get("completeness_status", "REVIEW_REQUIRED"))
    return row


# ============================================================================
#  PART 6 — DETERMINISTIC STATE MACHINE
# ============================================================================

class State(Enum):
    INIT    = "INIT"
    HEADER  = "HEADER"
    PATIENT = "PATIENT"
    ORDER   = "ORDER"
    RESULT  = "RESULT"
    QUERY   = "QUERY"
    END     = "END"


_ALLOWED: Dict[State, frozenset] = {
    State.INIT:    frozenset({"H"}),
    State.HEADER:  frozenset({"P", "O", "R", "Q", "L", "M", "C"}),
    State.PATIENT: frozenset({"O", "C", "P", "L", "M"}),
    State.ORDER:   frozenset({"R", "C", "O", "P", "L", "M"}),
    State.RESULT:  frozenset({"R", "C", "O", "P", "L", "M"}),
    State.QUERY:   frozenset({"Q", "L", "M"}),
    State.END:     frozenset({"H"}),
}


@dataclass
class ParseError:
    line_no: int
    record_type: str
    rule: str
    detail: str
    raw_line: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "line_no":     self.line_no,
            "record_type": self.record_type,
            "rule":        self.rule,
            "detail":      self.detail,
            "raw_line":    self.raw_line,
        }

    def __str__(self) -> str:
        return f"[line {self.line_no}] {self.record_type}/{self.rule}: {self.detail}"


@dataclass
class ParseStats:
    records_total:  int = 0
    records_ok:     int = 0
    records_skipped:int = 0
    messages:       int = 0
    patients:       int = 0
    orders:         int = 0
    results:        int = 0
    comments:       int = 0
    queries:        int = 0
    errors:         int = 0

    def to_dict(self) -> Dict[str, int]:
        return {k: v for k, v in self.__dict__.items()}


_SYNTHETIC_PATIENT_TEMPLATE: Dict[str, Any] = {
    "synthetic":    True,
    "seq":          None,
    "practice_pid": None,
    "lab_pid":      None,
    "patient_id":   None,
    "name":         {"last": None, "first": None, "middle": None, "suffix": None, "title": None},
    "birthdate":    None,
    "sex":          None,
    "orders":       [],
    "comments":     [],
}

_SYNTHETIC_ORDER_TEMPLATE: Dict[str, Any] = {
    "synthetic":   True,
    "seq":         None,
    "sample_id":   None,
    "test_code":   None,
    "test_id":     None,
    "results":     [],
    "comments":    [],
}


class ASTMStateMachine:
    def __init__(self, manufacturer: str = "generic", strict: bool = False):
        self.manufacturer = manufacturer
        self.strict = strict
        self._reset_all()

    def _reset_all(self):
        self.state = State.INIT
        self._msg: Optional[Dict[str, Any]] = None
        self._cur_patient: Optional[Dict[str, Any]] = None
        self._cur_order: Optional[Dict[str, Any]] = None
        self._last_entity: Optional[Dict[str, Any]] = None
        self._errors: List[ParseError] = []
        self.stats = ParseStats()

    def feed(
        self,
        records: List[Tuple[int, str, str, List[Any]]],
    ) -> List[Dict[str, Any]]:
        completed: List[Dict[str, Any]] = []

        for line_no, raw_line, rt, fields in records:
            self.stats.records_total += 1

            result = self._step(line_no, raw_line, rt, fields)

            if result == "COMPLETED":
                completed.append(self._finalize_message(partial=False))
            elif result == "AUTO_FINALIZED":
                completed.append(self._auto_finalized_msg)  # type: ignore[attr-defined]
                del self._auto_finalized_msg

        if self._msg is not None:
            self._record_error(ParseError(
                line_no=-1, record_type="L", rule="missing_terminator",
                detail="Stream ended without L terminator record",
                raw_line=""
            ))
            completed.append(self._finalize_message(partial=True))

        return completed

    def _step(
        self,
        line_no: int,
        raw: str,
        rt: str,
        fields: List[Any],
    ) -> Optional[str]:
        allowed = _ALLOWED.get(self.state, frozenset())

        if rt not in allowed:
            if rt == "H" and self._msg is not None:
                self._record_error(ParseError(
                    line_no, "H", "auto_finalize",
                    f"New H record in state {self.state.value}; auto-finalizing prior message",
                    raw
                ))
                self._auto_finalized_msg = self._finalize_message(partial=True)
                self.state = State.INIT
            else:
                self._record_error(ParseError(
                    line_no, rt, "bad_transition",
                    f"Record '{rt}' not allowed in state {self.state.value}",
                    raw
                ))
                self.stats.records_skipped += 1
                if rt == "H" and self._msg is None:
                    pass
                else:
                    return None

        dispatch = {
            "H": self._on_h,
            "P": self._on_p,
            "O": self._on_o,
            "R": self._on_r,
            "C": self._on_c,
            "Q": self._on_q,
            "M": self._on_m,
            "L": self._on_l,
        }

        handler = dispatch.get(rt)
        if handler:
            handler(line_no, raw, fields)
            self.stats.records_ok += 1

        if self.state is State.END:
            return "COMPLETED"

        if hasattr(self, "_auto_finalized_msg"):
            return "AUTO_FINALIZED"

        return None

    def _on_h(self, line_no: int, raw: str, fields: List[Any]):
        h = _extract_h(fields)
        self._msg = {
            "header":               h,
            "manufacturer":         self.manufacturer,
            "patients":             [],
            "queries":              [],
            "manufacturer_records": [],
            "terminator":           None,
            "partial":              False,
            "parsed_at":            datetime.now().strftime("%Y-%m-%dT%H:%M:%SZ"),
            "_errors":              [],
        }
        self.state = State.HEADER
        self._cur_patient = None
        self._cur_order = None
        self._last_entity = None
        self.stats.messages += 1

    def _on_p(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            self._record_error(ParseError(line_no, "P", "no_header",
                "P record before H record", raw))
            return
        p = _extract_p(fields)
        p["orders"]   = []
        p["comments"] = []
        p["synthetic"] = False
        self._msg["patients"].append(p)
        self._cur_patient = p
        self._cur_order   = None
        self._last_entity = p
        self.state = State.PATIENT
        self.stats.patients += 1

    def _on_o(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            self._record_error(ParseError(line_no, "O", "no_header",
                "O record before H record", raw))
            return

        if self._cur_patient is None:
            if self.strict:
                self._record_error(ParseError(line_no, "O", "orphan_order",
                    "O record without preceding P (strict mode: skipping)", raw))
                self.stats.records_skipped += 1
                return
            else:
                self._record_error(ParseError(line_no, "O", "orphan_order",
                    "O record without preceding P; synthetic patient created", raw))
                sp = deepcopy(_SYNTHETIC_PATIENT_TEMPLATE)
                self._msg["patients"].append(sp)
                self._cur_patient = sp
                self.state = State.PATIENT
                self.stats.patients += 1

        o = _extract_o(fields)
        if not o.get("sample_id"):
            self._record_error(ParseError(line_no, "O", "missing_sample_id",
                "O record has no sample_id (field 2); record kept", raw))

        o["results"]  = []
        o["comments"] = []
        o["synthetic"] = False
        self._cur_patient["orders"].append(o)  # type: ignore[index]
        self._cur_order   = o
        self._last_entity = o
        self.state = State.ORDER
        self.stats.orders += 1

    def _on_r(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            self._record_error(ParseError(line_no, "R", "no_header",
                "R record before H record", raw))
            return

        if self._cur_patient is None:
            if self.strict:
                self._record_error(ParseError(line_no, "R", "orphan_result",
                    "R record without P/O (strict mode: skipping)", raw))
                self.stats.records_skipped += 1
                return
            sp = deepcopy(_SYNTHETIC_PATIENT_TEMPLATE)
            self._msg["patients"].append(sp)
            self._cur_patient = sp
            self.state = State.PATIENT
            self.stats.patients += 1
            self._record_error(ParseError(line_no, "R", "orphan_result",
                "R without P/O; synthetic patient created", raw))

        if self._cur_order is None:
            if self.strict:
                self._record_error(ParseError(line_no, "R", "orphan_result",
                    "R record without preceding O (strict mode: skipping)", raw))
                self.stats.records_skipped += 1
                return
            so = deepcopy(_SYNTHETIC_ORDER_TEMPLATE)
            self._cur_patient["orders"].append(so)  # type: ignore[index]
            self._cur_order = so
            self.state = State.ORDER
            self.stats.orders += 1
            self._record_error(ParseError(line_no, "R", "orphan_result",
                "R without preceding O; synthetic order created", raw))

        r = _extract_r(fields)
        if not r.get("test_code"):
            self._record_error(ParseError(line_no, "R", "missing_test_code",
                "R record has no test_code (field 2 component 4); record kept", raw))

        r["comments"] = []
        self._cur_order["results"].append(r)
        self._last_entity = r
        self.state = State.RESULT
        self.stats.results += 1

    def _on_c(self, line_no: int, raw: str, fields: List[Any]):
        if self._last_entity is None:
            self._record_error(ParseError(line_no, "C", "orphan_comment",
                "C record without target entity", raw))
            return
        c = _extract_c(fields)
        self._last_entity["comments"].append(c)
        self.stats.comments += 1

    def _on_q(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            return
        q = _extract_q(fields)
        self._msg["queries"].append(q)
        self.state = State.QUERY
        self.stats.queries += 1

    def _on_m(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            return
        self._msg["manufacturer_records"].append({
            "raw_fields": [_first(f) for f in fields[1:]],
        })

    def _on_l(self, line_no: int, raw: str, fields: List[Any]):
        if self._msg is None:
            return
        self._msg["terminator"] = _extract_l(fields)
        self.state = State.END

    def _finalize_message(self, partial: bool = False) -> Dict[str, Any]:
        msg = self._msg or {}
        msg["partial"] = partial
        msg["errors"]  = [e.to_dict() for e in self._errors]
        msg["stats"]   = self.stats.to_dict()
        msg.pop("_errors", None)
        self._msg          = None
        self._cur_patient  = None
        self._cur_order    = None
        self._last_entity  = None
        self._errors       = []
        self.stats         = ParseStats()
        self.state         = State.INIT
        return msg

    def _record_error(self, pe: ParseError):
        LOG.warning("%s", pe)
        self._errors.append(pe)
        self.stats.errors += 1


# ============================================================================
#  PART 7 — OUTPUT MODEL
# ============================================================================

@dataclass
class ParseOutput:
    raw_records:  List[str]
    delimiters:   Dict[str, str]
    manufacturer: str
    messages:     List[Dict[str, Any]]
    errors:       List[Dict[str, Any]]
    stats:        Dict[str, Any]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "raw":          self.raw_records,
            "delimiters":   self.delimiters,
            "manufacturer": self.manufacturer,
            "parsed": {
                "messages": self.messages,
            },
            "errors": self.errors,
            "stats":  self.stats,
        }

    def to_json(self, indent: int = 2, ensure_ascii: bool = False) -> str:
        return json.dumps(
            self.to_dict(),
            indent=indent,
            ensure_ascii=ensure_ascii,
            default=str,
        )

    def summary(self) -> str:
        n_msg = len(self.messages)
        n_pat = sum(len(m.get("patients", [])) for m in self.messages)
        n_ord = sum(
            len(p.get("orders", []))
            for m in self.messages
            for p in m.get("patients", [])
        )
        n_res = sum(
            len(o.get("results", []))
            for m in self.messages
            for p in m.get("patients", [])
            for o in p.get("orders", [])
        )
        n_crit = sum(
            1
            for m in self.messages
            for p in m.get("patients", [])
            for o in p.get("orders", [])
            for r in o.get("results", [])
            if r.get("critical_alert")
        )
        n_err = sum(len(m.get("errors", [])) for m in self.messages) + len(self.errors)
        partial = sum(1 for m in self.messages if m.get("partial"))
        all_flat = self.all_results()
        n_ghost = sum(1 for r in all_flat if r.get("completeness_status") == "NO_IDENTIFIER")
        n_empty = sum(1 for r in all_flat if r.get("completeness_status") == "EMPTY_RESULT")

        lines = [
            f"ASTM Parse Summary  (v13.0 — Production-Ready Edition)",
            f"  Manufacturer    : {self.manufacturer}",
            f"  Messages        : {n_msg} ({partial} partial)",
            f"  Patients        : {n_pat}",
            f"  Orders          : {n_ord}",
            f"  Results         : {n_res}",
            f"  Critical Alerts : {n_crit}" + (" ← REQUIRES IMMEDIATE ACTION" if n_crit else ""),
            f"  Ghost Data      : {n_ghost}" + (" ← NO PATIENT/SAMPLE ID" if n_ghost else ""),
            f"  Empty Results   : {n_empty}",
            f"  Errors          : {n_err}",
            f"  Raw records     : {len(self.raw_records)}",
        ]
        return "\n".join(lines)

    def all_results(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        for msg_idx, msg in enumerate(self.messages):
            h = msg.get("header", {})
            for pat in msg.get("patients", []):
                for order in pat.get("orders", []):
                    for result in order.get("results", []):
                        clean_tc  = result.get("test_code")
                        clean_val = result.get("value")
                        severity  = result.get("severity", get_severity(result.get("abnormal_flag")))
                        crit      = result.get("critical_alert", severity == "CRITICAL")

                        row = {
                            "message_index":      msg_idx,
                            "sender_name":        _first(h.get("sender_name")),
                            "message_datetime":   h.get("datetime"),
                            "manufacturer":       msg.get("manufacturer"),
                            "patient_id":         pat.get("patient_id"),
                            "patient_name":       pat.get("name"),
                            "birthdate":          pat.get("birthdate"),
                            "sex":                pat.get("sex"),
                            "sample_id":          order.get("sample_id"),
                            "order_test_code":    order.get("test_code"),
                            "collection_dt":      order.get("collection_dt"),
                            "report_type":        order.get("report_type"),
                            "test_code":          result.get("test_code"),
                            "test_id":            result.get("test_id"),
                            "value":              result.get("value"),
                            "unit":               result.get("unit"),
                            "reference_range":    result.get("reference_range"),
                            "ref_lo":             result.get("ref_lo"),
                            "ref_hi":             result.get("ref_hi"),
                            "abnormal_flag":      result.get("abnormal_flag"),
                            "status":             result.get("status"),
                            "instrument_id":      result.get("instrument_id"),
                            "test_started_dt":    result.get("test_started_dt"),
                            "test_completed_dt":  result.get("test_completed_dt"),
                            "clean_test_code":    clean_tc,
                            "clean_value":        clean_val,
                            "severity":           severity,
                            "critical_alert":     crit,
                            "ref_range_normal":   result.get("ref_range_normal"),
                            "ref_range_critical": result.get("ref_range_critical"),
                            "ref_range_type":     result.get("ref_range_type", "normal"),
                        }

                        is_valid, status_code = validate_record_completeness(row)
                        row["completeness_status"] = status_code
                        row["completeness_ok"] = is_valid
                        if not is_valid:
                            if status_code == "NO_IDENTIFIER":
                                row["completeness_warning"] = (
                                    "GHOST DATA WARNING: Record has neither Patient_ID nor "
                                    "Sample_ID. This result cannot be reliably attributed to "
                                    "a patient and should not be reported."
                                )
                            elif status_code == "EMPTY_RESULT":
                                row["completeness_warning"] = (
                                    "EMPTY RESULT: No result value present. "
                                    "Record kept but should not be reported."
                                )
                            else:
                                row["completeness_warning"] = f"Incomplete record: {status_code}"
                        else:
                            row["completeness_warning"] = None

                        apply_db_hardening(row)
                        out.append(row)
        return out


# ============================================================================
#  PART 8 — TOP-LEVEL UNIVERSAL PARSER
# ============================================================================

class UniversalASTMParser:
    def __init__(
        self,
        strict: bool = False,
        emit_partial: bool = True,
        strict_lrc: bool = False,
    ):
        self.strict       = strict
        self.emit_partial = emit_partial
        self.strict_lrc   = strict_lrc

    def parse_text(self, text: str) -> ParseOutput:
        return self._run(text)

    def parse_bytes(self, data: bytes) -> ParseOutput:
        if self._looks_framed(data):
            text = self._unframe_bytes(data)
        else:
            text = data.decode("utf-8", "replace")
        return self._run(text)

    def parse_file(self, path: Union[str, Path]) -> ParseOutput:
        data = Path(path).read_bytes()
        return self.parse_bytes(data)

    def parse_lines(self, lines: List[str]) -> ParseOutput:
        text = "\r".join(lines)
        return self._run(text)

    def _run(self, text: str) -> ParseOutput:
        raw_lines = [
            ln for ln in re.split(r"[\r\n]+", text)
            if ln.strip()
        ]

        delims = detect_delimiters(text)

        tokenized: List[Tuple[int, str, str, List[Any]]] = []
        for i, line in enumerate(raw_lines, start=1):
            rt, fields = split_record(line, delims)
            if not rt:
                continue
            tokenized.append((i, line, rt, fields))

        manufacturer = "generic"
        for _, _, rt, fields in tokenized:
            if rt == "H":
                manufacturer = identify_manufacturer(fields)
                break

        pre = preprocess_records(
            [(rt, list(f)) for (_, _, rt, f) in tokenized],
            manufacturer
        )
        fixed: List[Tuple[int, str, str, List[Any]]] = [
            (line_no, raw, rt1, f1)
            for (line_no, raw, _rt0, _f0), (rt1, f1)
            in zip(tokenized, pre)
        ]

        sm = ASTMStateMachine(
            manufacturer=manufacturer,
            strict=self.strict,
        )
        messages = sm.feed(fixed)

        if not self.emit_partial:
            messages = [m for m in messages if not m.get("partial")]

        total_stats = {
            "raw_records":  len(raw_lines),
            "tokenized":    len(tokenized),
            "manufacturer": manufacturer,
        }

        return ParseOutput(
            raw_records=raw_lines,
            delimiters=delims.to_dict(),
            manufacturer=manufacturer,
            messages=messages,
            errors=[],
            stats=total_stats,
        )

    def _looks_framed(self, data: bytes) -> bool:
        return STX in data or EOT in data or ENQ in data

    def _unframe_bytes(self, data: bytes) -> str:
        fa = FrameAssembler(strict_lrc=self.strict_lrc, strict_seq=False)
        messages = fa.feed_bytes(data)
        last = fa.flush()
        if last:
            messages.append(last)
        return "\r".join(messages)


# ============================================================================
#  PART 9 — CLI ENTRY POINT
# ============================================================================

def _cli_main() -> int:
    ap = argparse.ArgumentParser(
        description="ASTM Universal Parser v13.0 — Production-Ready Edition",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python3 astm_parser_v13.py sample.astm
  python3 astm_parser_v13.py sample.astm --pretty
  python3 astm_parser_v13.py sample.astm --strict
  python3 astm_parser_v13.py sample.astm --flat
  python3 astm_parser_v13.py sample.astm --summary
        """
    )
    ap.add_argument("file",      nargs="?",          help="ASTM file to parse")
    ap.add_argument("--strict",  action="store_true", help="Strict orphan handling")
    ap.add_argument("--pretty",  action="store_true", help="Pretty-print JSON output")
    ap.add_argument("--flat",    action="store_true", help="Output flat results table")
    ap.add_argument("--summary", action="store_true", help="Print summary only")
    ap.add_argument("--no-raw",  action="store_true", help="Omit raw_records from output")
    ap.add_argument("-v", "--verbose", action="store_true", help="Verbose logging")
    args = ap.parse_args()

    configure_logging(logging.DEBUG if args.verbose else logging.WARNING)

    if not args.file:
        ap.print_help()
        return 2

    parser = UniversalASTMParser(strict=args.strict, emit_partial=True)

    try:
        out = parser.parse_file(args.file)
    except FileNotFoundError:
        print(f"Error: file not found: {args.file}", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1

    if args.summary:
        print(out.summary())
        print()
        print(intelligence_report(out))
        return 0

    if args.flat:
        flat = out.all_results()
        print(json.dumps(flat, indent=2, ensure_ascii=False, default=str))
        return 0

    d = out.to_dict()
    if args.no_raw:
        d.pop("raw", None)

    indent = 2 if args.pretty else None
    print(json.dumps(d, indent=indent, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    sys.exit(_cli_main())