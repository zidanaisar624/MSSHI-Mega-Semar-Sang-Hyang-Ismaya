#!/usr/bin/env python3
"""MSSHI Pre-Flight Token & Cost Estimator, Atomic Shared-Balance Ledger, and Active-Turn Classifier (`msshi estimate`).

Zero paid LLM calls, zero provider/model/SOUL mutations, zero background daemons.
Implements KEPUTUSAN_ARSITEKTUR_MSSHI_v3_3_0_DAN_PATH_TO_ORIGIN.md Sections 2 & 3:
- Active-turn deterministic scoring (0-2 light, 3-5 standard, 6+ heavy) with Indonesian venting/negation guard.
- Hard execution invariant: Yukino/Shizuka and Light 4 GB mode NEVER invoke Council (0 Council calls).
- 4-layer pricing resolution that strictly separates UNKNOWN_RATE ('Biaya belum diketahui') from ALLOW_FREE_LOCAL ($0).
- Remaining balance AFTER task displayed on line 1; non-sending single-bot recalculation.
- Cross-process atomic shared-balance ledger enforcing $1.00 minimum TokenShield reserve and unreconciled cancel holds.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import sys
import tempfile
import time
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import msshi_hermes_profiles as hp

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PRICING_PATH = ROOT / "configs" / "model_pricing.json"
DEFAULT_BENCHMARK_PATH = ROOT / "configs" / "benchmarks" / "id_turn_calibration_60.json"
TYPE1_ROLES = frozenset({"yukino", "shizuka"})
TYPE2_ROLES = frozenset({"val", "kiki-chii", "shikaku"})

_EXPLICIT_SINGLE_BOT_RE = re.compile(
    r"\b(?:jawab\s+singkat|jawab\s+cepat|jangan\s+pakai\s+dewan|cukup\s+satu\s+bot|"
    r"pakai\s+satu\s+bot|cuma\s+mau\s+tanya|cuma\s+perlu|sapaan\s+singkat)\b",
    re.I,
)
_EMOTIONAL_VENTING_RE = re.compile(
    r"\b(?:capek|lelah|(?<!uji\s)(?:stres|stress)(?!\s+test)|galau|sedih|cemas|penuh\s+banget|"
    r"curhat|ngobrol\s+santai|apa\s+kabar|terima\s+kasih|makasih|lanjut\s+besok|kehabisan\s+semangat)\b",
    re.I,
)
_QUOTED_TITLE_RE = re.compile(r"['\"“][^'\"”]{3,120}['\"”]")
_SYNTHESIS_ACTION_RE = re.compile(
    r"\b(?:bandingkan|sintesis|(?<!tambahkan\s)validasi|audit|verifikasi|evaluasi|matriks|rebuttal|"
    r"threat\s+model|prisma|benchmark|dekonstruksi|root-cause|tinjauan\s+sistematis|periksa\s+bukti|"
    r"cek\s+keselarasan)\b",
    re.I,
)


def _dec(val: str | int | float | Decimal) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def _fmt_idr(amount_idr: int) -> str:
    return "Rp" + f"{int(amount_idr):,}".replace(",", ".")


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _atomic_write_json(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    raw = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    with tempfile.NamedTemporaryFile(dir=str(path.parent), prefix=".msshi-est-", delete=False) as tf:
        tf.write(raw)
        tmp = Path(tf.name)
    try:
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# 1. Deterministic Active-Turn Complexity Classifier
# ---------------------------------------------------------------------------
def classify_active_turn(
    turn_text: str,
    *,
    bot_role: str = "yukino",
    post_trim_tokens: int | None = None,
    tools_needed: int = 0,
    attachments: int = 0,
    dependent_stages: int = 1,
    carryover_revision: bool = False,
    resource_profile: str = "normal",
) -> dict[str, Any]:
    """Score ONLY the active user turn after trim; separate difficulty from delegation permission."""
    text = str(turn_text or "").strip()
    role = str(bot_role or "yukino").strip().lower()
    if post_trim_tokens is None:
        post_trim_tokens = max(1, math.ceil(len(text.encode("utf-8")) / 3.6))

    # Strip quoted document titles before inspecting active intent verbs
    intent_text = _QUOTED_TITLE_RE.sub(" ", text)
    is_explicit_single = bool(_EXPLICIT_SINGLE_BOT_RE.search(intent_text))
    is_emotional_venting = (
        bool(_EMOTIONAL_VENTING_RE.search(intent_text))
        and int(dependent_stages) < 2
        and int(tools_needed) == 0
    )
    is_casual_or_single = is_explicit_single or is_emotional_venting

    points = 0
    breakdown: dict[str, int] = {}

    tok_pts = 0 if post_trim_tokens < 1000 else (1 if post_trim_tokens < 4000 else 2)
    if is_casual_or_single:
        tok_pts = min(tok_pts, 1)
    breakdown["post_trim_tokens"] = tok_pts
    points += tok_pts

    if is_casual_or_single:
        breakdown["casual_or_explicit_single_bot_guard"] = 0
        breakdown["tools"] = 0
        breakdown["attachments"] = 0
        breakdown["dependent_stages"] = 0
        breakdown["synthesis_or_validation"] = 0
        breakdown["carryover_revision"] = 0
    else:
        tool_pts = 1 if int(tools_needed) >= 2 else 0
        att_pts = 1 if int(attachments) >= 2 else 0
        stage_pts = 2 if int(dependent_stages) >= 2 else 0
        synth_pts = 2 if _SYNTHESIS_ACTION_RE.search(intent_text) else 0
        carry_pts = 1 if carryover_revision else 0

        breakdown["tools"] = tool_pts
        breakdown["attachments"] = att_pts
        breakdown["dependent_stages"] = stage_pts
        breakdown["synthesis_or_validation"] = synth_pts
        breakdown["carryover_revision"] = carry_pts
        points += tool_pts + att_pts + stage_pts + synth_pts + carry_pts

    if points <= 2:
        tier = "light"
    elif points <= 5:
        tier = "standard"
    else:
        tier = "heavy"

    # Hard execution boundaries (independent from classification score!)
    light_device = str(resource_profile or "normal").strip().lower() == "light"
    if role in TYPE1_ROLES or light_device:
        council_allowed = False
    elif role in TYPE2_ROLES and tier == "heavy":
        council_allowed = True
    else:
        council_allowed = False

    if tier == "light":
        recommended_mode = "fast_main_only"
        planned_calls = 1
        council_calls = 0
    elif role in TYPE1_ROLES:
        recommended_mode = "type_1_advisor"
        planned_calls = 2
        council_calls = 0
    elif council_allowed:
        recommended_mode = "type_2_council_2_rounds"
        planned_calls = 7  # 1 Main + 2 rounds * (2 reference + 1 aggregator)
        council_calls = 6
    else:
        recommended_mode = "single_bot_standard"
        planned_calls = 1
        council_calls = 0

    return {
        "bot_role": role,
        "score": points,
        "tier": tier,
        "breakdown": breakdown,
        "casual_or_single_guard_triggered": is_casual_or_single,
        "council_allowed": council_allowed,
        "council_calls": council_calls,
        "planned_calls": planned_calls,
        "recommended_mode": recommended_mode,
        "resource_profile": "light" if light_device else "normal",
        "model_calls": 0,
    }


def run_calibration_benchmark(benchmark_path: Path = DEFAULT_BENCHMARK_PATH) -> dict[str, Any]:
    """Run the 60-example labeled Indonesian active-turn calibration benchmark."""
    data = _read_json(benchmark_path)
    cases = data.get("cases", [])
    labels = ("light", "standard", "heavy")
    confusion = {exp: {pred: 0 for pred in labels} for exp in labels}
    correct = 0
    false_council_offers = 0
    yukino_shizuka_council_violations = 0
    mismatches: list[dict[str, Any]] = []

    for row in cases:
        res = classify_active_turn(
            row["turn"],
            bot_role=row["bot"],
            post_trim_tokens=row.get("post_trim_tokens"),
            tools_needed=row.get("tools_needed", 0),
            attachments=row.get("attachments", 0),
            dependent_stages=row.get("dependent_stages", 1),
            carryover_revision=bool(row.get("carryover_revision", False)),
        )
        exp = row["expected"]
        pred = res["tier"]
        confusion[exp][pred] += 1
        if exp == pred:
            correct += 1
        else:
            mismatches.append({"id": row["id"], "expected": exp, "predicted": pred, "score": res["score"]})
        if exp != "heavy" and res["council_allowed"]:
            false_council_offers += 1
        if row["bot"] in TYPE1_ROLES and (res["council_allowed"] or res["council_calls"] > 0):
            yukino_shizuka_council_violations += 1

    total = len(cases)
    return {
        "benchmark": str(benchmark_path.name),
        "total_cases": total,
        "correct": correct,
        "accuracy_pct": round((correct / total) * 100.0, 2) if total else 0.0,
        "confusion_matrix": confusion,
        "false_council_offers": false_council_offers,
        "yukino_shizuka_council_violations": yukino_shizuka_council_violations,
        "mismatches": mismatches,
        "model_calls": 0,
    }


# ---------------------------------------------------------------------------
# 2. 4-Layer Pricing Resolver (Null-Safe: UNKNOWN_RATE != $0 Free)
# ---------------------------------------------------------------------------
def resolve_model_pricing(
    model_id: str | None,
    *,
    provider: str = "",
    pricing_config: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cfg = pricing_config or _read_json(DEFAULT_PRICING_PATH)
    m = str(model_id or "").strip()
    p = str(provider or "").strip().lower()
    if not m:
        return {"status": "UNKNOWN_RATE", "verified_free": False, "rates": None}

    # Layer 1: Provider-specific exact pricing
    prov_table = cfg.get("provider_pricing_per_1m_usd", {}).get(p, {})
    if isinstance(prov_table, dict) and m in prov_table and isinstance(prov_table[m], dict):
        entry = prov_table[m]
        if entry.get("input") is not None and entry.get("output") is not None:
            return {
                "status": "VERIFIED_FREE" if entry.get("verified_free") else "KNOWN_RATE",
                "verified_free": bool(entry.get("verified_free")),
                "rates": entry,
                "layer": "provider_exact",
            }

    # Layer 2: Verified free local namespaces (MUST run before stripping prefixes!)
    free_ns = cfg.get("verified_free_namespaces", [])
    if any(m.lower().startswith(str(ns).lower()) for ns in free_ns):
        return {
            "status": "VERIFIED_FREE",
            "verified_free": True,
            "rates": {"input": 0.0, "output": 0.0, "cached": 0.0},
            "layer": "verified_free_namespace",
        }

    # Layer 3: Exact model pricing
    model_table = cfg.get("model_pricing_per_1m_usd", {})
    if isinstance(model_table, dict) and m in model_table and isinstance(model_table[m], dict):
        entry = model_table[m]
        if entry.get("input") is not None and entry.get("output") is not None:
            return {
                "status": "VERIFIED_FREE" if entry.get("verified_free") else "KNOWN_RATE",
                "verified_free": bool(entry.get("verified_free")),
                "rates": entry,
                "layer": "model_exact",
            }

    # Layer 4: Pattern glob pricing
    pat_table = cfg.get("pattern_pricing_per_1m_usd", {})
    if isinstance(pat_table, dict):
        for pat, entry in pat_table.items():
            if fnmatch.fnmatch(m.lower(), str(pat).lower()) and isinstance(entry, dict):
                if entry.get("input") is not None and entry.get("output") is not None:
                    return {
                        "status": "VERIFIED_FREE" if entry.get("verified_free") else "KNOWN_RATE",
                        "verified_free": bool(entry.get("verified_free")),
                        "rates": entry,
                        "layer": "pattern_glob",
                    }

    return {"status": "UNKNOWN_RATE", "verified_free": False, "rates": None, "layer": "none"}


# ---------------------------------------------------------------------------
# 3. Pre-Flight Cost Estimator (First-Line Remaining Balance + Non-Sending Recalc)
# ---------------------------------------------------------------------------
def estimate_task(
    *,
    bot: str = "val",
    mode: str = "type_2_council_2_rounds",
    balance_usd: str | float | None = "1.10",
    min_cost_usd: str | float | None = None,
    max_cost_usd: str | float | None = None,
    reserve_usd: str | float = "1.00",
    fx_idr: int = 16000,
    active_reservations_usd: str | float = "0.00",
    unknown_rate: bool = False,
    verified_free: bool = False,
    recalc_single_bot: bool = False,
    single_bot_max_cost_usd: str | float = "0.03",
    input_tokens_post_trim: int = 1200,
    max_output_tokens: int = 2048,
    model_id: str | None = None,
    include_fallback_attempt: bool = False,
) -> dict[str, Any]:
    """Compute deterministic pre-flight cost preview with remaining balance on line 1."""
    role = str(bot or "val").strip().lower()
    effective_mode = "single_bot" if recalc_single_bot else str(mode or "single_bot")
    if role in TYPE1_ROLES and "council" in effective_mode:
        effective_mode = "type_1_advisor"

    if effective_mode == "type_2_council_2_rounds":
        council_calls = 6
        calls_planned = 7
    elif effective_mode == "type_1_advisor":
        council_calls = 0
        calls_planned = 2
    else:
        council_calls = 0
        calls_planned = 1

    if include_fallback_attempt:
        calls_planned += 1

    pricing_cfg = _read_json(DEFAULT_PRICING_PATH)
    fx = int(fx_idr or pricing_cfg.get("usd_to_idr_rate", 16000))
    reserve = _dec(reserve_usd)
    locked = _dec(active_reservations_usd)

    if verified_free:
        bal = _dec(balance_usd) if balance_usd is not None else Decimal("0.0000")
        rem = bal - locked
        rem_idr = int((rem * fx).to_integral_value(rounding=ROUND_HALF_UP))
        return {
            "decision": "ALLOW_FREE_LOCAL",
            "allow_billable_call": False,
            "allow_offline_work": True,
            "send_executed": False,
            "bot": role,
            "mode": effective_mode,
            "calls_planned": calls_planned,
            "council_calls": 0,
            "min_cost_usd": "0.00",
            "max_cost_usd": "0.00",
            "lowest_remaining_usd": f"{rem:.2f}",
            "lowest_remaining_idr": rem_idr,
            "reserve_usd": f"{reserve:.2f}",
            "reserve_idr": int(reserve * fx),
            "fx_idr_per_usd": fx,
            "first_line_summary": f"Gratis lokal terverifikasi · sisa saldo tetap {_fmt_idr(rem_idr)} (USD {rem:.2f})",
            "actions": ["Jalankan langkah lokal gratis"],
            "model_calls": 0,
        }

    # Resolve model rate if explicit cost bounds were not provided
    if unknown_rate or balance_usd is None:
        return {
            "decision": "HOLD_UNKNOWN_COST",
            "ui_label": "Biaya belum diketahui",
            "allow_offline_work": True,
            "allow_billable_call": False,
            "send_executed": False,
            "bot": role,
            "mode": effective_mode,
            "calls_planned": calls_planned,
            "council_calls": council_calls,
            "first_line_summary": "Ditahan · Biaya belum diketahui (pekerjaan luring tetap diizinkan, panggilan berbayar ditahan)",
            "actions": ["Kerjakan bagian luring dulu", "Isi tarif & saldo lokal", "Batal"],
            "model_calls": 0,
        }

    if max_cost_usd is None and not recalc_single_bot:
        if model_id:
            pr = resolve_model_pricing(model_id, pricing_config=pricing_cfg)
            if pr["status"] == "UNKNOWN_RATE":
                return {
                    "decision": "HOLD_UNKNOWN_COST",
                    "ui_label": "Biaya belum diketahui",
                    "allow_offline_work": True,
                    "allow_billable_call": False,
                    "send_executed": False,
                    "bot": role,
                    "mode": effective_mode,
                    "calls_planned": calls_planned,
                    "council_calls": council_calls,
                    "first_line_summary": "Ditahan · Biaya belum diketahui (tarif model belum tercatat; tidak diasumsikan Rp0)",
                    "actions": ["Kerjakan bagian luring dulu", "Pilih rute dengan tarif jelas", "Batal"],
                    "model_calls": 0,
                }
            if pr["status"] == "VERIFIED_FREE":
                return estimate_task(
                    bot=role,
                    mode=effective_mode,
                    balance_usd=balance_usd,
                    reserve_usd=reserve_usd,
                    fx_idr=fx,
                    active_reservations_usd=active_reservations_usd,
                    verified_free=True,
                )
            rates = pr["rates"]
            in_cost = (Decimal(input_tokens_post_trim * calls_planned) / Decimal(1_000_000)) * _dec(rates["input"])
            out_cost = (Decimal(max(128, min(int(max_output_tokens),8192)) * calls_planned) / Decimal(1_000_000)) * _dec(rates["output"])
            max_cost = _dec(in_cost + out_cost)
            min_cost = _dec(max_cost * Decimal("0.4"))
        else:
            return {
                "decision": "HOLD_UNKNOWN_COST",
                "ui_label": "Biaya belum diketahui",
                "allow_offline_work": True,
                "allow_billable_call": False,
                "send_executed": False,
                "bot": role,
                "mode": effective_mode,
                "calls_planned": calls_planned,
                "council_calls": council_calls,
                "first_line_summary": "Ditahan · Biaya belum diketahui (batas biaya tugas belum ditentukan)",
                "actions": ["Kerjakan bagian luring dulu", "Batal"],
                "model_calls": 0,
            }
    else:
        max_cost = _dec(single_bot_max_cost_usd if recalc_single_bot else max_cost_usd)
        min_cost = _dec(min_cost_usd) if (min_cost_usd is not None and not recalc_single_bot) else _dec(max_cost * Decimal("0.35"))

    bal = _dec(balance_usd)
    lowest_rem = bal - locked - max_cost
    highest_rem = bal - locked - min_cost
    lowest_idr = int((lowest_rem * fx).to_integral_value(rounding=ROUND_HALF_UP))
    reserve_idr = int((reserve * fx).to_integral_value(rounding=ROUND_HALF_UP))

    if lowest_rem < reserve:
        decision = "HOLD_ACTIVE_RESERVATION" if locked > 0 else "HOLD_BELOW_RESERVE"
        first_line = f"Ditahan · sisa terendah {_fmt_idr(lowest_idr)}, di bawah cadangan {_fmt_idr(reserve_idr)}"
        allow_billable = False
        actions = ["Hitung ulang dengan satu bot", "Pilih rute yang sudah saya izinkan", "Batal"]
    else:
        decision = "ALLOW"
        first_line = f"Aman · sisa terendah {_fmt_idr(lowest_idr)} (USD {lowest_rem:.2f}, cadangan {_fmt_idr(reserve_idr)} terjaga)"
        allow_billable = True
        actions = ["Lanjut eksekusi", "Hitung ulang dengan satu bot", "Batal"]

    return {
        "decision": decision,
        "allow_billable_call": allow_billable,
        "allow_offline_work": True,
        "send_executed": False,
        "recalculated_single_bot": bool(recalc_single_bot),
        "bot": role,
        "mode": effective_mode,
        "calls_planned": calls_planned,
        "council_calls": council_calls,
        "balance_recorded_usd": f"{bal:.2f}",
        "active_reservations_usd": f"{locked:.2f}",
        "min_cost_usd": f"{min_cost:.2f}",
        "max_cost_usd": f"{max_cost:.2f}",
        "lowest_remaining_usd": f"{lowest_rem:.2f}",
        "highest_remaining_usd": f"{highest_rem:.2f}",
        "lowest_remaining_idr": lowest_idr,
        "reserve_usd": f"{reserve:.2f}",
        "reserve_idr": reserve_idr,
        "fx_idr_per_usd": fx,
        "fx_rate_date": pricing_cfg.get("fx_rate_date", "2026-12-01"),
        "cache_discount_applied_to_upper_bound": False,
        "first_line_summary": first_line,
        "actions": actions,
        "model_calls": 0,
    }


# ---------------------------------------------------------------------------
# 4. Cross-Process Atomic Shared-Balance Ledger ($1.00 Reserve)
# ---------------------------------------------------------------------------
class SharedBalanceLedger:
    """Atomic file-locked local ledger preventing two bots from overspending shared credits."""

    def __init__(self, ledger_path: Path, *, reserve_usd: str = "1.00", fx_idr: int = 16000):
        self.path = Path(ledger_path)
        self.lock_dir = self.path.parent / ".ledger.lock"
        self.default_reserve = _dec(reserve_usd)
        self.fx_idr = int(fx_idr)

    @contextmanager
    def atomic_lock(self, timeout_s: float = 5.0):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        deadline = time.monotonic() + timeout_s
        while True:
            try:
                self.lock_dir.mkdir()
                break
            except FileExistsError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"Shared balance ledger lock busy: {self.lock_dir}")
                time.sleep(0.02)
        try:
            yield
        finally:
            try:
                self.lock_dir.rmdir()
            except OSError:
                pass

    def _load(self) -> dict[str, Any]:
        if self.path.is_file():
            return _read_json(self.path)
        return {
            "schema_version": 1,
            "balance_usd": "0.00",
            "reserve_usd": f"{self.default_reserve:.2f}",
            "fx_idr_per_usd": self.fx_idr,
            "active_reservations": {},
            "unreconciled_holds": {},
            "updated_at_utc": datetime.now(timezone.utc).isoformat(),
        }

    def _save(self, doc: dict[str, Any]) -> None:
        doc["updated_at_utc"] = datetime.now(timezone.utc).isoformat()
        _atomic_write_json(self.path, doc)

    def _locked_total(self, doc: dict[str, Any]) -> Decimal:
        a = sum((_dec(v) for v in doc.get("active_reservations", {}).values()), Decimal("0.0000"))
        u = sum((_dec(v) for v in doc.get("unreconciled_holds", {}).values()), Decimal("0.0000"))
        return a + u

    def init_balance(self, balance_usd: str, *, reserve_usd: str | None = None, fx_idr: int | None = None) -> dict[str, Any]:
        with self.atomic_lock():
            doc = {
                "schema_version": 1,
                "balance_usd": f"{_dec(balance_usd):.2f}",
                "reserve_usd": f"{_dec(reserve_usd) if reserve_usd is not None else self.default_reserve:.2f}",
                "fx_idr_per_usd": int(fx_idr or self.fx_idr),
                "active_reservations": {},
                "unreconciled_holds": {},
            }
            self._save(doc)
            return doc

    def status(self) -> dict[str, Any]:
        doc = self._load()
        bal = _dec(doc["balance_usd"])
        locked = self._locked_total(doc)
        return {
            **doc,
            "locked_total_usd": f"{locked:.2f}" if locked == locked.quantize(Decimal("0.01")) else format(locked,"f"),
            "available_above_zero_usd": f"{(bal - locked):.2f}",
            "model_calls": 0,
        }

    def reserve(self, job_id: str, max_cost_usd: str | None, *, is_verified_free: bool = False) -> dict[str, Any]:
        with self.atomic_lock():
            doc = self._load()
            bal = _dec(doc["balance_usd"])
            res = max(Decimal("1.00"), _dec(doc["reserve_usd"]))
            fx = int(doc.get("fx_idr_per_usd", self.fx_idr))
            locked = self._locked_total(doc)

            if is_verified_free:
                rem = bal - locked
                return {
                    "decision": "ALLOW_FREE_LOCAL",
                    "lowest_remaining_usd": f"{rem:.2f}",
                    "lowest_remaining_idr": int((rem * fx).to_integral_value(rounding=ROUND_HALF_UP)),
                }
            if max_cost_usd is None:
                return {
                    "decision": "HOLD_UNKNOWN_COST",
                    "ui_label": "Biaya belum diketahui",
                    "allow_offline_work": True,
                    "allow_billable_call": False,
                }
            cost = _dec(max_cost_usd)
            if not cost.is_finite() or cost < 0:
                raise ValueError("Invalid reservation amount")
            if job_id in doc.get("active_reservations", {}) or job_id in doc.get("unreconciled_holds", {}):
                return {"decision": "HOLD_ACTIVE_RESERVATION", "job_id": job_id}
            lowest_remaining = bal - locked - cost
            if lowest_remaining < res:
                reason = "HOLD_ACTIVE_RESERVATION" if locked > 0 else "HOLD_BELOW_RESERVE"
                return {
                    "decision": reason,
                    "lowest_remaining_usd": f"{lowest_remaining:.2f}",
                    "lowest_remaining_idr": int((lowest_remaining * fx).to_integral_value(rounding=ROUND_HALF_UP)),
                    "reserve_idr": int((res * fx).to_integral_value(rounding=ROUND_HALF_UP)),
                }
            doc.setdefault("active_reservations", {})[job_id] = format(cost, "f")
            self._save(doc)
            return {
                "decision": "RESERVED_ALLOW",
                "job_id": job_id,
                "reserved_usd": f"{cost:.2f}",
                "lowest_remaining_usd": f"{lowest_remaining:.2f}",
                "lowest_remaining_idr": int((lowest_remaining * fx).to_integral_value(rounding=ROUND_HALF_UP)),
            }

    def settle(self, job_id: str, actual_cost_usd: str) -> dict[str, Any]:
        with self.atomic_lock():
            doc = self._load()
            if job_id not in doc.get("active_reservations", {}) and job_id not in doc.get("unreconciled_holds", {}):
                return {"settled": False, "job_id": job_id}
            doc.get("active_reservations", {}).pop(job_id, None)
            doc.get("unreconciled_holds", {}).pop(job_id, None)
            amount = _dec(actual_cost_usd)
            if not amount.is_finite() or amount < 0:
                raise ValueError("Invalid settled amount")
            new_bal = _dec(doc["balance_usd"]) - amount
            doc["balance_usd"] = f"{new_bal:.2f}" if new_bal == new_bal.quantize(Decimal("0.01")) else format(new_bal, "f")
            self._save(doc)
            return {"settled": True, "job_id": job_id, "balance_usd": doc["balance_usd"]}

    def cancel_after_send(self, job_id: str) -> dict[str, Any]:
        with self.atomic_lock():
            doc = self._load()
            held = doc.get("active_reservations", {}).pop(job_id, None)
            if held is not None:
                doc.setdefault("unreconciled_holds", {})[job_id] = held
                self._save(doc)
            return {
                "cancelled_after_send": True,
                "job_id": job_id,
                "held_until_reconcile_usd": f"{_dec(held):.2f}" if held else "0.00",
            }


def estimate_status(home: Path) -> dict[str, Any]:
    pricing = _read_json(DEFAULT_PRICING_PATH)
    combo_path = ROOT / "configs" / "combo_pools.json"
    combo = _read_json(combo_path) if combo_path.is_file() else {}
    ledger_file = home / "msshi-private" / "shared-balance" / "ledger.json"
    return {
        "schema_version": 1,
        "ready": True,
        "jev_model_routing": False,
        "tokenshield_reserve_usd": pricing.get("tokenshield_reserve_usd", 1.0),
        "usd_to_idr_rate": pricing.get("usd_to_idr_rate", 16000),
        "fx_rate_date": pricing.get("fx_rate_date"),
        "combo_enabled": bool(combo.get("enabled", False)),
        "route_label": "Rute utama (dikelola mandiri pengguna)",
        "ledger_present": ledger_file.is_file(),
        "benchmark_60_present": DEFAULT_BENCHMARK_PATH.is_file(),
        "model_calls": 0,
        "network_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msshi estimate", description=__doc__)
    parser.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    parser.add_argument("--status", action="store_true", help="Tampilkan status kesiapan estimator & saldo bersama.")
    parser.add_argument("--benchmark-60", action="store_true", help="Jalankan kalibrasi 60 percakapan bahasa Indonesia (0 LLM).")
    parser.add_argument("--classify", help="Klasifikasikan satu giliran aktif secara deterministik.")
    parser.add_argument("--bot", default="val", help="Peran bot (yukino|shizuka|val|kiki-chii|shikaku).")
    parser.add_argument("--mode", default="type_2_council_2_rounds", help="Mode interaksi (single_bot|type_1_advisor|type_2_council_2_rounds).")
    parser.add_argument("--resource-profile", default="normal", choices=("normal", "light"))
    parser.add_argument("--balance-usd", default="1.10", help="Saldo tercatat (USD).")
    parser.add_argument("--min-cost-usd", help="Estimasi batas bawah biaya tugas (USD).")
    parser.add_argument("--max-cost-usd", help="Estimasi batas atas biaya tugas (USD).")
    parser.add_argument("--reserve-usd", default="1.00", help="Cadangan minimum TokenShield (USD).")
    parser.add_argument("--fx-idr", type=int, default=16000, help="Kurs simulasi Rp/USD.")
    parser.add_argument("--model", help="ID model untuk lookup 4-lapis di configs/model_pricing.json.")
    parser.add_argument("--unknown-rate", action="store_true", help="Simulasikan tarif belum diketahui (null).")
    parser.add_argument("--verified-free", action="store_true", help="Simulasikan langkah lokal gratis terverifikasi ($0).")
    parser.add_argument("--recalc-single-bot", action="store_true", help="Hitung ulang dengan satu bot tanpa mengirim prompt.")
    parser.add_argument("--single-bot-max-cost-usd", default="0.03", help="Batas biaya simulasi 1 bot saat hitung ulang.")
    parser.add_argument("--json", action="store_true", help="Keluaran JSON.")

    args = parser.parse_args(argv)
    home = Path(args.home).expanduser().absolute()
    try:
        if args.status:
            out = estimate_status(home)
        elif args.benchmark_60:
            out = run_calibration_benchmark(DEFAULT_BENCHMARK_PATH)
        elif args.classify:
            out = classify_active_turn(
                args.classify,
                bot_role=args.bot,
                resource_profile=args.resource_profile,
            )
        else:
            out = estimate_task(
                bot=args.bot,
                mode=args.mode,
                balance_usd=None if args.unknown_rate else args.balance_usd,
                min_cost_usd=args.min_cost_usd,
                max_cost_usd=args.max_cost_usd,
                reserve_usd=args.reserve_usd,
                fx_idr=args.fx_idr,
                unknown_rate=bool(args.unknown_rate),
                verified_free=bool(args.verified_free),
                recalc_single_bot=bool(args.recalc_single_bot),
                single_bot_max_cost_usd=args.single_bot_max_cost_usd,
                model_id=args.model,
            )
        if args.json or True:
            print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, TimeoutError) as exc:
        parser.exit(1, f"msshi estimate: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
