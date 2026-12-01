#!/usr/bin/env python3
"""Rp0 Openverse Sound Design CLI for Kiki-Chii (pure Python stdlib, HTTPS-only, mandatory CC attribution)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import sys
from typing import Any
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, urlopen

sys.dont_write_bytecode = True

OPENVERSE_API_HOST = "api.openverse.org"
OPENVERSE_AUDIO_ENDPOINT = f"https://{OPENVERSE_API_HOST}/v1/audio/"
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_AUDIO_BYTES = 25 * 1024 * 1024
COMMERCIAL_SAFE_LICENSES = frozenset({"cc0", "pdm", "by", "by-sa"})
SAFE_AUDIO_EXTS = frozenset({".mp3", ".wav", ".ogg", ".flac", ".m4a", ".aac", ".opus"})
USER_AGENT = "MSSHI-Openverse-SoundDesign/3.2.3 (+https://github.com/zidanaisar624/MSSHI-Mega-Semar-Sang-Hyang-Ismaya)"


def validate_public_https_url(url: str, *, required_host: str | None = None) -> str:
    """Reject non-HTTPS URLs, foreign API hosts, and loopback/private/link-local SSRF targets."""
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"Only public HTTPS URLs are allowed: {url}")
    host = parsed.hostname.lower()
    if required_host and host != required_host.lower():
        raise ValueError(f"Host '{host}' is not allowed; expected '{required_host}'.")
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local") or host.endswith(".internal"):
        raise ValueError(f"Refusing loopback/internal host: {host}")
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError(f"Refusing private/reserved IP target: {host}")
    except ValueError as exc:
        if "Refusing" in str(exc):
            raise
    return parsed.geturl()


def _check_resolved_not_private(url: str) -> None:
    host = urlsplit(url).hostname or ""
    try:
        infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    except OSError:
        return
    for info in infos:
        addr = info[4][0]
        try:
            ip = ipaddress.ip_address(addr)
        except ValueError:
            continue
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            raise ValueError(f"Refusing DNS resolution to private/loopback IP: {addr}")


def classify_license(code: str) -> dict[str, Any]:
    norm = str(code or "").strip().lower()
    commercial_safe = norm in COMMERCIAL_SAFE_LICENSES
    requires_attribution = norm not in {"cc0", "pdm"}
    warnings: list[str] = []
    if "nc" in norm:
        warnings.append("NON_COMMERCIAL_ONLY: dilarang untuk proyek komersial/monetisasi tanpa izin tambahan.")
    if "nd" in norm:
        warnings.append("NO_DERIVATIVES: tidak boleh dimodifikasi/di-remix dalam karya turunan.")
    if not commercial_safe and not warnings:
        warnings.append(f"PERIKSA_LISENSI: kode lisensi '{norm or 'unknown'}' perlu verifikasi manual sebelum publikasi.")
    return {
        "license": norm or "unknown",
        "commercial_safe": commercial_safe,
        "requires_attribution": requires_attribution,
        "license_warning": " ".join(warnings) if warnings else None,
    }


def _http_get_bounded(url: str, *, max_bytes: int, headers: dict[str, str] | None = None, required_host: str | None = None) -> tuple[bytes, str]:
    safe_url = validate_public_https_url(url, required_host=required_host)
    _check_resolved_not_private(safe_url)
    req_headers = {"User-Agent": USER_AGENT, **(headers or {})}
    req = Request(safe_url, headers=req_headers)
    with urlopen(req, timeout=30) as resp:
        final_url = validate_public_https_url(resp.geturl(), required_host=required_host)
        data = resp.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise ValueError(f"Response exceeded safe cap ({max_bytes} bytes).")
    return data, final_url


def normalize_openverse_results(payload: dict[str, Any]) -> dict[str, Any]:
    raw_items = payload.get("results") if isinstance(payload.get("results"), list) else []
    items: list[dict[str, Any]] = []
    for row in raw_items:
        if not isinstance(row, dict):
            continue
        lic_info = classify_license(str(row.get("license") or ""))
        title = str(row.get("title") or "Untitled Audio").strip()
        creator = str(row.get("creator") or "Unknown Creator").strip()
        lic_ver = str(row.get("license_version") or "").strip()
        lic_label = f"CC {lic_info['license'].upper()} {lic_ver}".strip() if lic_info["license"] not in {"cc0", "pdm", "unknown"} else lic_info["license"].upper()
        attribution = str(row.get("attribution") or f'"{title}" by {creator} ({lic_label}) via Openverse').strip()
        items.append({
            "id": row.get("id"),
            "title": title,
            "creator": creator,
            "source": row.get("source"),
            "category": row.get("category"),
            "duration_ms": row.get("duration"),
            "audio_url": row.get("url"),
            "foreign_landing_url": row.get("foreign_landing_url"),
            "license_url": row.get("license_url"),
            "license_version": lic_ver,
            "attribution": attribution,
            **lic_info,
        })
    return {
        "source": "WordPress Openverse Audio API",
        "result_count": payload.get("result_count", len(items)),
        "page_count": payload.get("page_count", 1),
        "items": items,
    }


def search_openverse(
    query: str,
    *,
    category: str = "all",
    commercial_only: bool = True,
    license_filter: str = "",
    source: str = "",
    page_size: int = 10,
    fetcher=None,
) -> dict[str, Any]:
    q = str(query or "").strip()
    if not q:
        raise ValueError("Search query cannot be empty.")
    params: dict[str, str] = {"q": q, "page_size": str(max(1, min(int(page_size), 20)))}
    if category in {"sound_effect", "music"}:
        params["category"] = category
    if license_filter.strip():
        params["license"] = license_filter.strip()
    elif commercial_only:
        params["license_type"] = "commercial"
    if source.strip():
        params["source"] = source.strip()

    url = f"{OPENVERSE_AUDIO_ENDPOINT}?{urlencode(params)}"
    headers: dict[str, str] = {"Accept": "application/json"}
    token = (os.environ.get("OPENVERSE_ACCESS_TOKEN") or "").strip()
    if token:
        headers["Authorization"] = f"Bearer {token}"

    if fetcher is not None:
        raw_bytes = fetcher(url, headers)
    else:
        raw_bytes, _ = _http_get_bounded(url, max_bytes=MAX_JSON_BYTES, headers=headers, required_host=OPENVERSE_API_HOST)
    payload = json.loads(raw_bytes.decode("utf-8"))
    normalized = normalize_openverse_results(payload)
    normalized["query"] = q
    normalized["commercial_only"] = commercial_only
    return normalized


def render_cue_sheet_markdown(items: list[dict[str, Any]], *, project_name: str = "Kiki-Chii Sound Design") -> str:
    lines = [
        f"# Cue Sheet & Atribusi Audio Openverse — {project_name}",
        "",
        f"Dibuat: `{datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}`",
        "",
        "| No | Judul | Kreator | Sumber | Lisensi | Aman Komersial | Teks Atribusi Wajib |",
        "| --- | --- | --- | --- | --- | --- | --- |",
    ]
    for idx, item in enumerate(items, start=1):
        lic = classify_license(str(item.get("license") or ""))
        safe_label = "Ya" if lic["commercial_safe"] else "PERINGATAN (Cek NC/ND)"
        title = str(item.get("title") or "-").replace("|", "/")
        creator = str(item.get("creator") or "-").replace("|", "/")
        src = str(item.get("source") or "openverse").replace("|", "/")
        attr = str(item.get("attribution") or "-").replace("|", "/")
        lines.append(f"| {idx} | {title} | {creator} | {src} | `{lic['license']}` | {safe_label} | {attr} |")
    lines.append("")
    return "\n".join(lines)


def _safe_filename(title: str, url: str) -> str:
    stem = re.sub(r"[^A-Za-z0-9._-]+", "_", str(title or "openverse_audio").strip()).strip("._-") or "openverse_audio"
    stem = stem[:72]
    ext = Path(urlsplit(url).path).suffix.lower()
    if ext not in SAFE_AUDIO_EXTS:
        ext = ".mp3"
    return stem + ext


def download_with_attribution(
    *,
    url: str,
    title: str,
    creator: str,
    license_code: str,
    attribution: str,
    out_dir: Path,
    source: str = "openverse",
    landing_url: str = "",
    fetcher=None,
) -> dict[str, Any]:
    safe_url = validate_public_https_url(url)
    out_dir = out_dir.expanduser().absolute()
    out_dir.mkdir(parents=True, exist_ok=True)
    if fetcher is not None:
        audio_bytes = fetcher(safe_url)
    else:
        audio_bytes, safe_url = _http_get_bounded(safe_url, max_bytes=MAX_AUDIO_BYTES)

    fname = _safe_filename(title, safe_url)
    audio_path = out_dir / fname
    audio_path.write_bytes(audio_bytes)
    sha256 = hashlib.sha256(audio_bytes).hexdigest()
    lic_info = classify_license(license_code)

    sidecar_data = {
        "schema_version": 1,
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "file": audio_path.name,
        "sha256": sha256,
        "bytes": len(audio_bytes),
        "title": title,
        "creator": creator,
        "source": source,
        "audio_url": safe_url,
        "foreign_landing_url": landing_url,
        "attribution": attribution,
        **lic_info,
    }
    sidecar_path = audio_path.with_suffix(audio_path.suffix + ".attribution.json")
    sidecar_path.write_text(json.dumps(sidecar_data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    cue_path = out_dir / "CUE_SHEET_ATTRIBUTION.md"
    entry_line = (
        f"- **{title}** (`{audio_path.name}`, `{lic_info['license']}`, "
        f"commercial_safe={lic_info['commercial_safe']}): {attribution}\n"
    )
    if cue_path.is_file():
        existing = cue_path.read_text(encoding="utf-8")
        if entry_line not in existing:
            cue_path.write_text(existing.rstrip() + "\n" + entry_line, encoding="utf-8")
    else:
        cue_path.write_text(
            "# Kiki-Chii Openverse Attribution Cue Sheet\n\n" + entry_line,
            encoding="utf-8",
        )
    return {
        "downloaded": True,
        "audio_path": str(audio_path),
        "attribution_sidecar": str(sidecar_path),
        "cue_sheet_path": str(cue_path),
        "sha256": sha256,
        "bytes": len(audio_bytes),
        **lic_info,
    }


def _default_output_dir(home: Path | None) -> Path:
    if home is not None:
        return home.expanduser().absolute() / "Kiki_Sound_Design"
    env_home = (os.environ.get("HERMES_HOME") or "").strip()
    if env_home:
        return Path(env_home).expanduser().absolute() / "Kiki_Sound_Design"
    if os.name == "nt" and Path("D:/HermesData").is_dir():
        return Path("D:/HermesData/Kiki_Sound_Design")
    return Path.home() / "HermesData" / "Kiki_Sound_Design"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msshi-openverse-sound", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    p_search = sub.add_parser("search", help="Search Openverse open-licensed SFX/music ($0, no mandatory API key).")
    p_search.add_argument("query", nargs="+")
    p_search.add_argument("--category", choices=("all", "sound_effect", "music"), default="all")
    p_search.add_argument("--commercial-only", action="store_true", default=False)
    p_search.add_argument("--license", default="")
    p_search.add_argument("--source", default="")
    p_search.add_argument("--page-size", type=int, default=10)
    p_search.add_argument("--json", action="store_true")

    p_cue = sub.add_parser("cue-sheet", help="Render attribution Markdown cue sheet from saved search JSON.")
    p_cue.add_argument("--input", type=Path, required=True)
    p_cue.add_argument("--out", type=Path)
    p_cue.add_argument("--project", default="Kiki-Chii Sound Design")

    p_dl = sub.add_parser("download", help="Download an approved audio track and write mandatory CC attribution sidecar.")
    p_dl.add_argument("--url", required=True)
    p_dl.add_argument("--title", required=True)
    p_dl.add_argument("--creator", required=True)
    p_dl.add_argument("--license", required=True)
    p_dl.add_argument("--attribution", required=True)
    p_dl.add_argument("--source", default="openverse")
    p_dl.add_argument("--landing-url", default="")
    p_dl.add_argument("--home", type=Path)
    p_dl.add_argument("--out-dir", type=Path)

    args = parser.parse_args(argv)
    try:
        if args.command == "search":
            res = search_openverse(
                " ".join(args.query),
                category=args.category,
                commercial_only=bool(args.commercial_only),
                license_filter=args.license,
                source=args.source,
                page_size=args.page_size,
            )
            if args.json:
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"Openverse Audio Results ({len(res['items'])}/{res['result_count']}): {res['query']}")
                for idx, item in enumerate(res["items"], start=1):
                    warn = f" [WARN: {item['license_warning']}]" if item["license_warning"] else ""
                    print(f"{idx}. {item['title']} — {item['creator']} [{item['license']}]{warn}")
                    print(f"   Attribution: {item['attribution']}")
            return 0

        if args.command == "cue-sheet":
            raw = json.loads(args.input.read_text(encoding="utf-8-sig"))
            items = raw.get("items") if isinstance(raw, dict) else raw
            if not isinstance(items, list):
                raise ValueError("Input JSON must contain an 'items' list.")
            md = render_cue_sheet_markdown(items, project_name=args.project)
            if args.out:
                args.out.parent.mkdir(parents=True, exist_ok=True)
                args.out.write_text(md, encoding="utf-8")
                print(json.dumps({"written": str(args.out), "entries": len(items)}, ensure_ascii=False))
            else:
                print(md)
            return 0

        if args.command == "download":
            target_dir = args.out_dir or _default_output_dir(args.home)
            res = download_with_attribution(
                url=args.url,
                title=args.title,
                creator=args.creator,
                license_code=args.license,
                attribution=args.attribution,
                out_dir=target_dir,
                source=args.source,
                landing_url=args.landing_url,
            )
            print(json.dumps(res, ensure_ascii=False, indent=2))
            return 0
        return 0
    except (OSError, ValueError) as exc:
        parser.exit(1, f"msshi-openverse-sound: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
