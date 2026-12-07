#!/usr/bin/env python3
"""MSSHI Sovereign Local Combo Router (`msshi combo`).

Inspired by architectural patterns in decolua/9router (MIT, pin 5ae63d22) adapted to MSSHI's sovereignty rules:
- 0 MB idle RAM, pure Python stdlib, `jev_model_routing: false` locked, empty public pools by default.
- Trailing-turn capability detection (`vision`, `pdf`, `audioInput`, `videoInput`) with stable candidate floating.
- Maximum 1 fallback attempt by default; strictly halts auto-switch after partial response output, started tool calls,
  unsupported attachment modalities, or unknown next-tier pricing.
- Redacted client reports ('Rute utama') hiding raw URLs, provider keys, and private model identifiers.
- Optional loopback-only (`127.0.0.1` / `localhost`) capability probe for external bridges without sending chat content.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import msshi_hermes_profiles as hp

ROOT = Path(__file__).resolve().parents[1]
COMBO_CONFIG_PATH = ROOT / "configs" / "combo_pools.json"
HARD_CAPABILITIES = ("vision", "pdf", "audioInput", "videoInput")
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def detect_trailing_capabilities(messages: list[dict[str, Any]]) -> list[str]:
    """Detect required media capabilities ONLY from the trailing user turn(s) so old media never locks a session."""
    trailing: list[dict[str, Any]] = []
    for msg in reversed(messages or []):
        if str(msg.get("role") or "").lower() == "user":
            trailing.append(msg)
        else:
            break
    found: set[str] = set()
    for msg in trailing:
        content = msg.get("content")
        if isinstance(content, list):
            for part in content:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "").lower()
                mime = str(part.get("mime_type") or part.get("media_type") or "").lower()
                if "image" in ptype or mime.startswith("image/"):
                    found.add("vision")
                if "pdf" in ptype or mime == "application/pdf":
                    found.add("pdf")
                if "audio" in ptype or mime.startswith("audio/"):
                    found.add("audioInput")
                if "video" in ptype or mime.startswith("video/"):
                    found.add("videoInput")
        for cap in msg.get("attachments_capabilities", []) or []:
            if cap in HARD_CAPABILITIES:
                found.add(cap)
    return [c for c in HARD_CAPABILITIES if c in found]


def reorder_candidates_by_capabilities(
    candidates: list[dict[str, Any]],
    required_caps: list[str],
) -> list[dict[str, Any]]:
    """Stable-sort candidates supporting all required trailing capabilities to the front without dropping fallbacks."""
    if not required_caps:
        return list(candidates)
    req = set(required_caps)
    supporting = [c for c in candidates if req.issubset(set(c.get("capabilities", [])))]
    others = [c for c in candidates if not req.issubset(set(c.get("capabilities", [])))]
    return supporting + others


def evaluate_fallback_step(
    *,
    attempt_index: int,
    max_fallback_attempts: int = 1,
    partial_output_emitted: bool = False,
    tool_call_started: bool = False,
    has_valid_tool_call_with_empty_text: bool = False,
    next_candidate_supports_attachments: bool = True,
    next_candidate_rate_known: bool = True,
    user_approved_next_target: bool = True,
) -> dict[str, Any]:
    """Decide whether automatic fallback to the next approved tier is safe."""
    if has_valid_tool_call_with_empty_text:
        return {
            "allow_fallback": False,
            "decision": "KEEP_RESPONSE_VALID_TOOL_CALL",
            "reason": "Respons berisi panggilan alat yang sah meski kolom teks kosong; bukan silent-empty-200.",
        }
    if partial_output_emitted or tool_call_started:
        return {
            "allow_fallback": False,
            "decision": "STOP_SAVE_PROGRESS_ASK_USER",
            "reason": "Sebagian jawaban sudah tampil atau alat sudah mulai bekerja; simpan kemajuan dan minta keputusan sebelum mengulang.",
        }
    if attempt_index >= max_fallback_attempts:
        return {
            "allow_fallback": False,
            "decision": "STOP_MAX_FALLBACK_REACHED",
            "reason": f"Batas percobaan cadangan ({max_fallback_attempts}) sudah tercapai.",
        }
    if not user_approved_next_target:
        return {
            "allow_fallback": False,
            "decision": "STOP_UNAPPROVED_TARGET",
            "reason": "Tujuan cadangan belum diizinkan pengguna untuk data/lampiran ini.",
        }
    if not next_candidate_supports_attachments:
        return {
            "allow_fallback": False,
            "decision": "STOP_ATTACHMENT_UNSUPPORTED",
            "reason": "Tujuan cadangan tidak mendukung modalitas lampiran yang dikirim.",
        }
    if not next_candidate_rate_known:
        return {
            "allow_fallback": False,
            "decision": "STOP_UNKNOWN_NEXT_RATE",
            "reason": "Tarif tujuan cadangan belum diketahui ('Biaya belum diketahui'); perpindahan otomatis dihentikan.",
        }
    return {
        "allow_fallback": True,
        "decision": "ALLOW_APPROVED_FALLBACK",
        "reason": "Fallback satu tahap diizinkan ke rute cadangan yang disetujui pengguna.",
    }


def probe_loopback_bridge(url: str) -> dict[str, Any]:
    """Capability-only probe against an explicit loopback external bridge without sending any chat content."""
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise ValueError("URL bridge tidak valid.")
    host = parsed.hostname.lower()
    if host not in LOOPBACK_HOSTS:
        raise ValueError(f"Refusing non-loopback external bridge host '{host}'. Start with 127.0.0.1 / localhost.")
    probe_url = f"{parsed.scheme}://{parsed.netloc}/v1/models"
    try:
        req = Request(probe_url, headers={"User-Agent": "MSSHI-Combo-Capability-Probe/3.3.0"})
        with urlopen(req, timeout=5) as resp:
            status = getattr(resp, "status", 200)
            _ = resp.read(65536)
        return {
            "reachable": True,
            "http_status": status,
            "route_label": "Bridge lokal loopback",
            "chat_content_sent": False,
            "fallback_recommendation": None,
        }
    except OSError as exc:
        return {
            "reachable": False,
            "error": str(exc)[:200],
            "route_label": "Bridge lokal loopback (tidak terjangkau)",
            "chat_content_sent": False,
            "fallback_recommendation": "Kembali ke Rute utama lokal tanpa bridge.",
        }


def combo_status(home: Path) -> dict[str, Any]:
    """Return redacted local combo router status (never prints raw URLs, provider keys, or model IDs)."""
    cfg = json.loads(COMBO_CONFIG_PATH.read_text(encoding="utf-8-sig")) if COMBO_CONFIG_PATH.is_file() else {}
    user_cfg_path = home / "msshi-runtime" / "combo-pools.local.json"
    user_cfg = {}
    if user_cfg_path.is_file():
        try:
            user_cfg = json.loads(user_cfg_path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            user_cfg = {}
    enabled = bool(user_cfg.get("enabled", cfg.get("enabled", False)))
    has_bridge = bool(str(user_cfg.get("external_router_bridge_url") or cfg.get("external_router_bridge_url") or "").strip())
    pools = user_cfg.get("pools") if isinstance(user_cfg.get("pools"), dict) else cfg.get("pools", {})
    redacted_pools = {
        name: {
            "interaction_type": p.get("interaction_type"),
            "configured_tiers": len(p.get("tiers", [])),
            "display_label": "Pool hemat disetujui" if p.get("tiers") else "Rute utama",
        }
        for name, p in pools.items()
        if isinstance(p, dict)
    }
    return {
        "schema_version": 1,
        "enabled": enabled,
        "jev_model_routing": False,
        "auto_start": False,
        "idle_ram_mb": 0,
        "max_fallback_attempts": int(user_cfg.get("max_fallback_attempts", cfg.get("max_fallback_attempts", 1))),
        "external_bridge_configured": has_bridge,
        "route_display_label": "Bridge lokal loopback" if has_bridge else ("Pool hemat disetujui" if enabled else "Rute utama"),
        "pools": redacted_pools,
        "secrets_or_urls_exposed": False,
        "model_calls": 0,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msshi combo", description=__doc__)
    parser.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    parser.add_argument("--status", action="store_true", help="Tampilkan status combo router tersamarkan (0 LLM).")
    parser.add_argument("--probe-bridge", help="Uji kapabilitas bridge loopback (http://127.0.0.1:...) tanpa mengirim isi chat.")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        home = Path(args.home).expanduser().absolute()
        if args.probe_bridge:
            out = probe_loopback_bridge(args.probe_bridge)
        else:
            out = combo_status(home)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"msshi combo: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
