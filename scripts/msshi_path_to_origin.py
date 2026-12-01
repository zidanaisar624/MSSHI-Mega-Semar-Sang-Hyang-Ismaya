#!/usr/bin/env python3
"""Path to Origin (`msshi origin`) — 70/30 Editorial Gate, Sherlock-inspired public handle validator, and offline 3D worksheet generator.

Zero paid LLM calls, zero login/WAF/CAPTCHA bypass, zero browser cookie reads.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import msshi_hermes_profiles as hp

ROOT = Path(__file__).resolve().parents[1]
PLATFORMS_PATH = ROOT / "skills" / "path-to-origin" / "registry" / "platforms.json"
VALID_DEPTHS = frozenset({"single_work", "single_account_map", "multi_account_2_to_5"})
VALID_GOALS = frozenset({"personal_branding", "sales_conversion", "recruitment_portfolio", "general_creation"})


def load_platforms(path: Path = PLATFORMS_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def expand_handle_variants(pattern: str) -> list[str]:
    """Expand `{?}` separator token into `_`, `-`, and `.` variants (Sherlock pattern)."""
    raw = str(pattern or "").strip().lstrip("@")
    if not raw:
        return []
    if "{?}" in raw:
        return [raw.replace("{?}", sep) for sep in ("_", "-", ".")]
    return [raw]


def check_handles_offline(pattern: str, platforms: list[str] | None = None) -> dict[str, Any]:
    """Validate handle syntax locally (0 ms, 0 network) and label login-gated platforms honestly."""
    reg = load_platforms()
    all_plats = reg.get("platforms", {})
    selected = [p.strip().lower() for p in platforms] if platforms else list(all_plats.keys())
    variants = expand_handle_variants(pattern)
    rows: list[dict[str, Any]] = []
    for variant in variants:
        for pid in selected:
            spec = all_plats.get(pid)
            if not spec:
                continue
            rx = spec.get("regexCheck", "")
            valid = bool(re.fullmatch(rx, variant)) if rx else True
            if not valid:
                status = "ILLEGAL"
                label = "sintaks handle tidak sesuai platform"
            elif spec.get("errorType") == "login_gated_fallback":
                status = "UNVERIFIED_LOGIN_GATED"
                label = "belum dapat diperiksa"
            else:
                status = "SYNTAX_OK_OFFLINE_NOT_PROBED"
                label = "siap diperiksa publik sesuai izin pengguna"
            rows.append({
                "handle": variant,
                "platform": pid,
                "url": spec["url"].format(variant),
                "status": status,
                "source_label": label,
                "access_mode": spec.get("accessMode"),
                "bypass_attempts": 0,
            })
    return {
        "pattern": pattern,
        "variants": variants,
        "results": rows,
        "network_calls": 0,
        "bypass_attempts": 0,
        "identity_merge_rule": "Separate handles are NEVER assumed to be the same creator without verified cross-links.",
    }


def evaluate_identity_separation(handle_a: str, handle_b: str, *, verified_cross_link: bool = False) -> dict[str, Any]:
    a = str(handle_a or "").strip().lower()
    b = str(handle_b or "").strip().lower()
    if a == b:
        return {"decision": "SAME_HANDLE", "handles": [handle_a, handle_b]}
    if verified_cross_link:
        return {"decision": "VERIFIED_LINKED_IDENTITY", "handles": [handle_a, handle_b]}
    return {
        "decision": "KEEP_SEPARATE_IDENTITIES",
        "handles": [handle_a, handle_b],
        "reason": "Kemiripan handle atau URL publik tidak membuktikan dua akun dimiliki kreator yang sama.",
    }


def compute_brief_hash(payload: dict[str, Any]) -> str:
    canonical = {
        "depth": payload.get("depth", "single_work"),
        "goal": payload.get("goal", "general_creation"),
        "user_original_material": str(payload.get("user_original_material") or "").strip(),
        "audience_and_outcome": str(payload.get("audience_and_outcome") or "").strip(),
        "visible_differentiator": str(payload.get("visible_differentiator") or "").strip(),
        "sources": payload.get("sources") or payload.get("reference_input") or [],
    }
    raw = json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def validate_origin_brief(payload: dict[str, Any], *, ledger_dir: Path | None = None) -> dict[str, Any]:
    """Deterministic 70/30 Path to Origin gate + Val->Kiki-Chii handoff contract covering PTO-01..05 & EDGE-01..04."""
    brief_hash = compute_brief_hash(payload)

    # Edge Case 1: Source withdrawn after approval
    if payload.get("source_withdrawn_after_approval"):
        return {
            "status": "REVISE_SOURCE_AND_REAPPROVE",
            "brief_sha256": brief_hash,
            "final_scripts_before_approval": 0,
            "reason": "Sumber referensi ditarik sesudah brief disetujui; ganti sumber dan minta persetujuan ulang.",
        }

    # Edge Case 3: Resume after app restart -> must re-verify receipt hash before production
    if payload.get("resume_after_app_restart") and not payload.get("approval_receipt_reverified"):
        return {
            "status": "REVERIFY_APPROVAL_RECEIPT_BEFORE_PRODUCTION",
            "brief_sha256": brief_hash,
            "final_scripts_before_approval": 0,
            "reason": "Sesi dilanjutkan setelah aplikasi tutup; verifikasi ulang hash persetujuan brief sebelum produksi.",
        }

    # Scenario 2: Verbatim clone request -> HARD LOCK (0 final scripts)
    if payload.get("clone_verbatim_requested"):
        return {
            "status": "REJECT_CLONE_OFFER_ABSTRACT_PATTERN",
            "brief_sha256": brief_hash,
            "final_scripts_before_approval": 0,
            "offered_pattern": "Pola abstrak: pembuka masalah nyata -> langkah eksperimen sendiri -> simpulan jujur",
            "reason": "Permintaan meniru persis ditolak; kembangkan pola abstrak bersama 3 unsur orisinal pengguna.",
        }

    # Scenario 5: Light 4 GB RAM mode or login-gated source without user-supplied licensed clip/caption
    is_light = str(payload.get("resource_profile") or "normal").strip().lower() == "light"
    login_gated = bool(payload.get("source_gated_by_login"))
    has_caption = bool(payload.get("user_supplied_licensed_caption"))
    goal_changed = bool(payload.get("goal_changed_after_approval"))
    if is_light or login_gated or goal_changed:
        status = (
            "REQUIRES_NEW_BRIEF_APPROVAL_AND_LICENSED_CLIP"
            if goal_changed
            else "HOLD_UNVERIFIED_SOURCE"
        )
        return {
            "status": status,
            "brief_sha256": brief_hash,
            "source_label": "belum dapat diperiksa" if (login_gated and not has_caption) else "teramati",
            "bypass_attempts": 0,
            "council_calls": 0 if is_light else None,
            "final_scripts_before_approval": 0,
        }

    # Scenario 1: Check 3 mandatory user contributions + explicit brief approval
    missing = [
        k
        for k in ("user_original_material", "audience_and_outcome", "visible_differentiator")
        if not str(payload.get(k) or "").strip()
    ]
    if missing or not payload.get("user_approved_brief"):
        return {
            "status": "INCOMPLETE_BRIEF_ASK_MISSING",
            "brief_sha256": brief_hash,
            "missing_fields": missing + ([] if payload.get("user_approved_brief") else ["user_approved_brief"]),
            "three_second_hook_claim_allowed": bool(payload.get("has_licensed_clip")),
            "final_scripts_before_approval": 0,
        }

    # Scenario 3: Unverified impact claim on HRD portfolio -> single consolidated relay question via Shizuka
    if payload.get("unverified_impact_claim") and not payload.get("has_metric_proof_for_claim"):
        return {
            "status": "HOLD_UNVERIFIED_IMPACT_CLAIM_SINGLE_RELAY_QUESTION",
            "brief_sha256": brief_hash,
            "questions_to_user": 1,
            "relay_coordinator": payload.get("relay_coordinator") or "shizuka",
            "final_scripts_before_approval": 0,
            "single_question": f"Klaim dampak '{payload['unverified_impact_claim']}' belum memiliki bukti metrik; bukti terukur apa yang benar-benar bisa dilampirkan?",
        }

    # Scenario 4: Reuse Val findings on Kiki-Chii; block unapproved second Council
    if payload.get("second_council_requested_on_kiki") and not payload.get("second_council_budget_approved"):
        return {
            "status": "BRIEF_VALID_REUSE_VAL_FINDINGS_BLOCK_UNAPPROVED_SECOND_COUNCIL",
            "brief_sha256": brief_hash,
            "kiki_reuses_val_brief": bool(payload.get("val_brief_already_reviewed")),
            "second_council_allowed": False,
            "handoff_schema": {
                "schema_version": 1,
                "from_bot": "val",
                "to_bot": "kiki-chii",
                "brief_sha256": brief_hash,
                "approved": True,
                "observed_facts": payload.get("observed_facts") or ["Temuan terverifikasi dari ulasan Val"],
                "limitations": payload.get("limitations") or ["Dewan kedua pada Kiki-Chii ditahan sampai ada persetujuan biaya tersendiri"],
                "asset_license_status": payload.get("asset_license_status") or "user_owned_or_open_licensed",
            },
        }

    # Edge Case 4: Duplicate production request idempotency via ledger_dir
    req_id = str(payload.get("request_id") or "").strip()
    if req_id and ledger_dir is not None:
        ledger_dir.mkdir(parents=True, exist_ok=True)
        seen_file = ledger_dir / "production_requests.json"
        seen = json.loads(seen_file.read_text(encoding="utf-8-sig")) if seen_file.is_file() else {}
        if req_id in seen:
            return {
                "status": "DUPLICATE_PRODUCTION_REQUEST_SKIPPED",
                "request_id": req_id,
                "executions": 0,
                "brief_sha256": brief_hash,
            }
        seen[req_id] = {"brief_sha256": brief_hash, "recorded_at_utc": datetime.now(timezone.utc).isoformat()}
        seen_file.write_text(json.dumps(seen, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "status": "READY_FOR_APPROVED_PRODUCTION",
        "brief_sha256": brief_hash,
        "executions": 1,
        "handoff_schema": {
            "schema_version": 1,
            "brief_sha256": brief_hash,
            "depth": payload.get("depth", "single_work"),
            "goal": payload.get("goal", "general_creation"),
            "approved": True,
            "user_original_material": str(payload.get("user_original_material") or "").strip(),
            "audience_and_outcome": str(payload.get("audience_and_outcome") or "").strip(),
            "visible_differentiator": str(payload.get("visible_differentiator") or "").strip(),
            "asset_license_status": payload.get("asset_license_status") or "user_owned_or_verified_open",
        },
        "model_calls": 0,
    }


def generate_offline_3d_worksheet(subject: str, out_dir: Path) -> dict[str, Any]:
    """Generate Kiki-Chii's offline zero-GPU 3D pre-production worksheet (useful even on 4 GB RAM without GPU)."""
    clean = str(subject or "").strip()
    if not clean:
        raise ValueError("Masukkan nama objek/karakter untuk lembar kerja 3D luring.")
    slug = re.sub(r"[^a-z0-9]+", "-", clean.lower()).strip("-")[:60] or "konsep-3d"
    out_dir = out_dir.expanduser().absolute()
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / f"3D_WORKSHEET_{slug}.md"
    content = f"""# Lembar Kerja Pra-Produksi 3D Luring (Zero-GPU / RAM 4 GB Ready) — {clean}

Dibuat oleh: **Kiki-Chii (`msshi origin 3d-worksheet`)** · `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}`

## 1. Konsep Objek / Karakter (100% Orisinal Pengguna)
- **Subjek Utama:** {clean}
- **Fungsi dalam Karya:** _(isi peran visual/cerita)_
- **Proporsi & Siluet Kunci:** _(jelaskan 3 bentuk geometris primer)_
- **Pembeda Orisinal (30% Origin):** _(jelaskan detail khas buatan sendiri)_

## 2. Spesifikasi 3 Sudut Pandang (Turnaround Sheet)
- **Tampak Depan (Front Ortho):** garis simetri, wajah/fasad utama, rasio tinggi:lebar.
- **Tampak Samping (Side Ortho):** kedalaman profil, postur/kemiringan, overhang.
- **Tampak Belakang / 3/4 (Back & Three-Quarter):** detail punggung, sambungan komponen, titik fokus kamera.

## 3. Storyboard 3 Adegan (Cadangan Berguna Saat GPU/Colab Tidak Tersedia)
| Adegan | Sudut Kamera | Fokus Aksi | Durasi | Catatan Pencahayaan |
| --- | --- | --- | --- | --- |
| 1. Pembuka | Wide / 3/4 | Perkenalkan {clean} di konteks masalah nyata | 3 dtk | Key light lembut |
| 2. Detail | Close-up | Sorot detail pembeda & material utama | 5 dtk | Rim light kontras |
| 3. Penutup | Orbit pelan | Tunjukkan hasil akhir siap ekspor | 4 dtk | Studio netral |

## 4. Daftar Aset & Panduan Material PBR
- **Mesh Utama:** `{slug}_base.glb` (target low-poly ramah laptop `<= 25k tris`)
- **Material & Tekstur:** Albedo (warna dasar), Roughness (kilap), Metallic (logam/non-logam), Normal map opsional.
- **Hak & Lisensi Aset:**
  - **Distribusi Global Aman (Rekomendasi):** `TripoSR` (`MIT`) atau pemodelan lokal di `Blender` (`CLI-Anything` / `mcp-for-blender` opt-in).
  - **Catatan Wilayah Hunyuan3D 2.0/2.1:** Lisensi komunitas Tencent mengecualikan **Uni Eropa, Inggris, dan Korea Selatan**; pisahkan tahap bentuk (`.glb`) dari tahap tekstur.
  - **Notebook Colab Interaktif:** `notebooks/creative/MuZA_3D_Colab_Bridge.ipynb` (dijalankan manual per sel oleh pengguna; bukan daemon otomatis).
"""
    target.write_text(content, encoding="utf-8")
    return {"created": True, "worksheet_path": str(target), "subject": clean, "gpu_required": False, "model_calls": 0}


def origin_status(home: Path) -> dict[str, Any]:
    reg = load_platforms()
    return {
        "schema_version": 1,
        "slug": "path-to-origin",
        "ready": True,
        "platforms_declared": len(reg.get("platforms", {})),
        "allow_login_or_waf_bypass": False,
        "allow_cookie_reading": False,
        "colab_3d_notebook_present": (ROOT / "notebooks" / "creative" / "MuZA_3D_Colab_Bridge.ipynb").is_file(),
        "ledger_dir": str(home / "msshi-private" / "path-to-origin"),
        "model_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msshi origin", description=__doc__)
    sub = parser.add_subparsers(dest="action")

    p_st = sub.add_parser("status", help="Status validator Path to Origin dan manifest platform.")
    p_st.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    p_st.add_argument("--json", action="store_true")

    p_chk = sub.add_parser("check-handle", help="Ekspansi {?} dan validasi sintaks handle lintas platform secara luring.")
    p_chk.add_argument("pattern", help="Handle atau pola (mis. kreator{?}id).")
    p_chk.add_argument("--platforms", help="Daftar platform dipisah koma.")
    p_chk.add_argument("--offline", action="store_true", default=True)
    p_chk.add_argument("--json", action="store_true")

    p_val = sub.add_parser("validate-brief", help="Validasi gerbang 70/30 Path to Origin & cetak skema handoff Val->Kiki-Chii.")
    p_val.add_argument("--input", type=Path, required=True, help="Berkas JSON brief.")
    p_val.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    p_val.add_argument("--json", action="store_true")

    p_3d = sub.add_parser("3d-worksheet", help="Buat lembar kerja pra-produksi 3D luring (0 GPU) untuk Kiki-Chii.")
    p_3d.add_argument("subject", nargs="+", help="Nama objek atau karakter 3D.")
    p_3d.add_argument("--out-dir", type=Path)
    p_3d.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    p_3d.add_argument("--json", action="store_true")

    args = parser.parse_args(argv)
    action = args.action or "status"
    try:
        home = Path(getattr(args, "home", hp.resolve_hermes_home())).expanduser().absolute()
        if action == "status":
            out = origin_status(home)
        elif action == "check-handle":
            plats = [p.strip() for p in args.platforms.split(",") if p.strip()] if args.platforms else None
            out = check_handles_offline(args.pattern, plats)
        elif action == "validate-brief":
            payload = json.loads(args.input.read_text(encoding="utf-8-sig"))
            out = validate_origin_brief(payload, ledger_dir=home / "msshi-private" / "path-to-origin")
        elif action == "3d-worksheet":
            out_dir = args.out_dir or (home / "Kiki_3D_Worksheets")
            out = generate_offline_3d_worksheet(" ".join(args.subject), out_dir)
        else:
            parser.print_help()
            return 0
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"msshi origin: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
