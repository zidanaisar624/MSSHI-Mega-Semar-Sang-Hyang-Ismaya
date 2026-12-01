#!/usr/bin/env python3
"""MSSHIVoice — Direct Hermes voice conversation bridge fusing hermes-talk cascade mode + OmniVoice personas.

Preserves every legacy `msshi voice` flag (`--status`, `--enable`, `--install-runtime`, `--role`, `--state`)
and adds:
- `--doctor [--json]`: 4-component honest readiness (`microphone`, `stt`, `session_binding`, `tts_playback`) + license separation.
- `--preview-turn`: offline chat-vs-spoken normalization & prosody verification (plus optional local WAV synthesis).
- `--serve-cascade`: loopback-only (`127.0.0.1`) OpenAI-compatible `POST /v1/audio/speech` bridge for `TheSmokeDev/hermes-talk`
  with profile->persona prosody routing, `pause_ms` sentence stitching, 32 KB body cap, and barge-in cancellation.
- `--install-talk`: opt-in pinned `TheSmokeDev/hermes-talk` (MIT) installer without touching user `config.yaml` or `.env`.

Zero paid model calls, zero provider/model/SOUL mutations, zero background startup on boot.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
from typing import Any

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import msshi_hermes_profiles as hp
import msshi_integrations as integ
import omnivoice_prosody_router as router

ROOT = Path(__file__).resolve().parents[1]
HERMES_TALK_REPO = "https://github.com/TheSmokeDev/hermes-talk.git"
HERMES_TALK_PIN = "6772e9b102d60059aa703ba4b25effb7f73a6ddc"
HERMES_TALK_LICENSE = "MIT"
MAX_SPEECH_BODY_BYTES = 32 * 1024
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})

VOICE_LICENSES = {
    "msshi_voice_bridge": "MIT",
    "hermes_talk_upstream": f"{HERMES_TALK_LICENSE} (TheSmokeDev/hermes-talk@{HERMES_TALK_PIN[:8]})",
    "hermes_omnivoice_wrapper": "MIT (ThaungThanHan/hermes-omnivoice@21d2900c)",
    "omnivoice_code": "Apache-2.0",
    "omnivoice_model_weights": "CC-BY-NC (non-commercial model weights; separate from MIT code)",
}


def validate_loopback_host(host: str) -> str:
    clean = str(host or "").strip().lower()
    if clean not in LOOPBACK_HOSTS:
        raise ValueError(
            f"Refusing non-loopback bind host '{host}'. MSSHIVoice cascade server is loopback-only (127.0.0.1 / ::1 / localhost)."
        )
    return clean


def _read_team_layout(home: Path) -> dict[str, Any]:
    path = home / "msshi-runtime" / "team-layout.json"
    try:
        if path.is_file() and path.stat().st_size <= 262144:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def voice_doctor(home: Path) -> dict[str, Any]:
    """Produce 4-component honest MSSHIVoice readiness report (0 network/model/mic capture calls)."""
    home = integ.checked(hp.normalize_hermes_root(home))
    tts_st = integ.voice_status(home)
    layout = _read_team_layout(home)
    talk_dir = home / "plugins" / "hermes-talk"
    talk_installed = (talk_dir / "plugin.yaml").is_file() or (talk_dir / "__init__.py").is_file()
    sounddevice_mod = importlib.util.find_spec("sounddevice") is not None
    pyaudio_mod = importlib.util.find_spec("pyaudio") is not None
    whisper_mod = (
        importlib.util.find_spec("faster_whisper") is not None
        or importlib.util.find_spec("whisper") is not None
    )

    live_profiles = hp.live_named_profiles(home) if home.is_dir() else {}
    profile_names = ["default", *sorted(live_profiles.keys())]
    for core_bot in router.CORE_ROLES:
        if core_bot not in profile_names:
            profile_names.append(core_bot)

    role_bindings = {}
    for pname in profile_names:
        resolved = router.resolve_voice_role(home, pname)
        pros = router.parameters(resolved["resolved_role"], "normal")
        role_bindings[pname] = {
            **resolved,
            "speed": pros["speed"],
            "pause_ms": pros["pause_ms"],
            "voice": pros["voice"],
            "profile_exists_on_disk": home.is_dir() if pname == "default" else pname in live_profiles,
        }

    return {
        "schema_version": 1,
        "engine": "MSSHIVoice (hermes-talk cascade + local OmniVoice persona router)",
        "hermes_home": str(home),
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "auto_start": False,
        "model_calls": 0,
        "network_calls": 0,
        "components": {
            "1_microphone": {
                "status": "NOT_LIVE_TESTED_PASSIVE_CHECK",
                "sounddevice_installed": sounddevice_mod,
                "pyaudio_installed": pyaudio_mod,
                "detail": "Pemeriksaan pasif saja; perekaman mikrofon belum diuji secara langsung dan tidak pernah aktif saat boot.",
            },
            "2_stt": {
                "status": "READY_LOCAL_DEPS" if (talk_installed and whisper_mod) else "OPTIONAL_NOT_INSTALLED",
                "hermes_talk_installed": talk_installed,
                "hermes_talk_path": str(talk_dir),
                "hermes_talk_pin": HERMES_TALK_PIN,
                "local_whisper_available": whisper_mod,
                "install_hint": "msshi voice --install-talk (opt-in MIT plugin + cascade YAML template)",
            },
            "3_session_binding": {
                "status": "PROVEN_ROLE_ROUTING",
                "default_bot_mode": layout.get("default_bot") or "unset",
                "cascade_endpoint_default": "http://127.0.0.1:8791/v1/audio/speech",
                "barge_in_cancellation": "supported_via_cascade_subprocess_termination",
                "profile_voice_map": role_bindings,
            },
            "4_tts_playback": {
                "status": "VERIFIED_LOCAL_CPU" if tts_st["synthesis_verified"] else "PENDING_RUNTIME_INSTALL",
                "pause_ms_sentence_stitching": True,
                **tts_st,
            },
        },
        "licenses": VOICE_LICENSES,
    }


def preview_turn(
    home: Path,
    profile_name: str,
    text: str,
    *,
    state: str = "normal",
    synthesize_wav: Path | None = None,
) -> dict[str, Any]:
    """Demonstrate chat-text preservation vs spoken normalization + persona prosody (and optional local WAV)."""
    home = integ.checked(hp.normalize_hermes_root(home))
    if state not in router.STATES:
        raise ValueError(f"Unsupported voice state: {state}")
    role_info = router.resolve_voice_role(home, profile_name)
    resolved_role = role_info["resolved_role"]
    spoken = router.normalize(text, resolved_role)
    sentences = router.split_sentences(spoken)
    pros = router.parameters(resolved_role, state)
    out: dict[str, Any] = {
        "profile_name": profile_name,
        **role_info,
        "state": state,
        "chat_text_preserved": text,
        "spoken_text": spoken,
        "sentence_count": len(sentences),
        "sentences": sentences,
        "prosody": pros,
        "wav_output": None,
        "model_calls": 0,
    }
    if synthesize_wav is not None:
        tts_st = integ.voice_status(home)
        if not tts_st["synthesis_verified"]:
            raise FileNotFoundError("Local OmniVoice runtime is not verified yet. Run `msshi voice --install-runtime` first.")
        runtime, env = integ.voice_environment(home)
        py_bin = Path(tts_st["python"])
        worker = ROOT / "scripts" / "omnivoice_prosody_router.py"
        with tempfile.TemporaryDirectory(prefix="msshi-voice-preview-", dir=str(runtime / "temp")) as tmp:
            txt_file = Path(tmp) / "turn.txt"
            txt_file.write_text(text, encoding="utf-8")
            subprocess.run(
                [
                    str(py_bin),
                    "-B",
                    "-X",
                    "utf8",
                    str(worker),
                    "--home",
                    str(home),
                    "--role",
                    profile_name,
                    "--state",
                    state,
                    "--text-file",
                    str(txt_file),
                    "--output",
                    str(synthesize_wav),
                    "--format",
                    "wav",
                ],
                env=env,
                stdin=subprocess.DEVNULL,
                check=True,
                timeout=600,
            )
        out["wav_output"] = str(synthesize_wav)
    return out


def install_hermes_talk(home: Path, *, dry_run: bool = False) -> dict[str, Any]:
    """Opt-in installer pinning TheSmokeDev/hermes-talk (MIT) without modifying user config.yaml or .env."""
    home = integ.checked(hp.normalize_hermes_root(home))
    plugin_dst = integ.checked(home / "plugins" / "hermes-talk")
    example_yaml = integ.checked(home / "msshi-runtime" / "msshi-voice-cascade.example.yaml")
    snippet = (
        "# Contoh konfigurasi opsional MSSHIVoice (cascade mode -> loopback OmniVoice persona bridge)\n"
        "# Salin secara manual ke bagian plugin hermes-talk jika diinginkan; MSSHI tidak menimpa config.yaml Anda.\n"
        "talk:\n"
        "  voice_mode: cascade\n"
        "  cascade_tts: openai\n"
        "  cascade_openai_base_url: http://127.0.0.1:8791/v1\n"
        "  cascade_openai_voice: default  # atau yukino | shizuka | val | kiki-chii | shikaku\n"
        "  auto_start: false\n"
    )
    if dry_run:
        return {
            "dry_run": True,
            "repository": HERMES_TALK_REPO,
            "commit": HERMES_TALK_PIN,
            "license": HERMES_TALK_LICENSE,
            "target_plugin_dir": str(plugin_dst),
            "cascade_template_path": str(example_yaml),
            "user_config_mutated": False,
        }

    staging_parent = home / "msshi-private" / "temp"
    staging_parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="msshi-talk-clone-", dir=str(staging_parent)) as tmp:
        clone_dir = Path(tmp) / "repo"
        subprocess.run(
            [
                "git",
                "-c",
                "http.postBuffer=16777216",
                "-c",
                "pack.threads=1",
                "-c",
                "pack.windowMemory=32m",
                "clone",
                "-4",
                "--depth=1",
                HERMES_TALK_REPO,
                str(clone_dir),
            ],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
            timeout=180,
        )
        head = subprocess.run(
            ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
            stdin=subprocess.DEVNULL,
            check=True,
            capture_output=True,
            text=True,
        ).stdout.strip()
        if head.lower() != HERMES_TALK_PIN.lower():
            subprocess.run(
                [
                    "git",
                    "-C",
                    str(clone_dir),
                    "-c",
                    "http.postBuffer=16777216",
                    "-c",
                    "pack.threads=1",
                    "-c",
                    "pack.windowMemory=32m",
                    "fetch",
                    "-4",
                    "--depth=1",
                    "origin",
                    HERMES_TALK_PIN,
                ],
                stdin=subprocess.DEVNULL,
                check=True,
                capture_output=True,
                timeout=180,
            )
            subprocess.run(
                ["git", "-C", str(clone_dir), "checkout", "--detach", HERMES_TALK_PIN],
                stdin=subprocess.DEVNULL,
                check=True,
                capture_output=True,
                timeout=60,
            )
            actual = subprocess.run(
                ["git", "-C", str(clone_dir), "rev-parse", "HEAD"],
                stdin=subprocess.DEVNULL,
                check=True,
                capture_output=True,
                text=True,
            ).stdout.strip()
            if actual.lower() != HERMES_TALK_PIN.lower():
                raise ValueError(f"Pinned commit verification failed: expected {HERMES_TALK_PIN}, got {actual}")

        if plugin_dst.exists():
            shutil.rmtree(plugin_dst)
        plugin_dst.mkdir(parents=True, exist_ok=True)
        copied = 0
        for item in sorted(clone_dir.rglob("*")):
            if item.is_symlink() or not item.is_file():
                continue
            rel = item.relative_to(clone_dir)
            if ".git" in rel.parts or "__pycache__" in rel.parts or item.suffix in {".pyc", ".pyo"}:
                continue
            dest = plugin_dst / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, dest)
            copied += 1

    integ.atomic(example_yaml, snippet.encode("utf-8"))
    return {
        "installed": True,
        "repository": HERMES_TALK_REPO,
        "commit": HERMES_TALK_PIN,
        "license": HERMES_TALK_LICENSE,
        "files_copied": copied,
        "target_plugin_dir": str(plugin_dst),
        "cascade_template_path": str(example_yaml),
        "user_config_mutated": False,
        "auto_start": False,
    }


def serve_cascade(home: Path, *, host: str = "127.0.0.1", port: int = 8791, default_profile: str = "default") -> int:
    """Run loopback-only OpenAI-compatible /v1/audio/speech TTS server backed by local OmniVoice personas."""
    safe_host = validate_loopback_host(host)
    home = integ.checked(hp.normalize_hermes_root(home))
    proc_lock = threading.Lock()
    active_proc: dict[str, subprocess.Popen | None] = {"proc": None}

    class CascadeTTSHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:
            if self.path.split("?", 1)[0] == "/health":
                st = integ.voice_status(home)
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "service": "MSSHIVoice-cascade-tts",
                        "loopback_only": True,
                        "default_profile": default_profile,
                        "tts_verified": st["synthesis_verified"],
                        "model_license": "CC-BY-NC",
                    },
                )
                return
            self._send_json(404, {"error": "Not found"})

        def do_POST(self) -> None:
            if self.path.split("?", 1)[0] != "/v1/audio/speech":
                self._send_json(404, {"error": "Not found"})
                return
            try:
                content_len = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "Invalid Content-Length"})
                return
            if content_len <= 0 or content_len > MAX_SPEECH_BODY_BYTES:
                self._send_json(413 if content_len > MAX_SPEECH_BODY_BYTES else 400, {"error": "Body size out of 1..32768 bytes bound"})
                return
            raw_body = self.rfile.read(content_len)
            try:
                body = json.loads(raw_body.decode("utf-8"))
            except (UnicodeDecodeError, ValueError):
                self._send_json(400, {"error": "Invalid JSON body"})
                return
            text = str(body.get("input") or "").strip()
            voice = str(body.get("voice") or default_profile).strip()
            state = str(body.get("state") or "normal").strip()
            if state not in router.STATES:
                state = "normal"
            if not text:
                self._send_json(400, {"error": "Missing 'input' text"})
                return

            tts_st = integ.voice_status(home)
            if not tts_st["synthesis_verified"]:
                self._send_json(503, {"error": "Local OmniVoice runtime not verified. Run `msshi voice --install-runtime`."})
                return

            runtime, env = integ.voice_environment(home)
            py_bin = Path(tts_st["python"])
            worker = ROOT / "scripts" / "omnivoice_prosody_router.py"
            with tempfile.TemporaryDirectory(prefix="msshi-cascade-", dir=str(runtime / "temp")) as tmp:
                in_txt = Path(tmp) / "in.txt"
                out_wav = Path(tmp) / "out.wav"
                in_txt.write_text(text, encoding="utf-8")
                cmd = [
                    str(py_bin),
                    "-B",
                    "-X",
                    "utf8",
                    str(worker),
                    "--home",
                    str(home),
                    "--role",
                    voice,
                    "--state",
                    state,
                    "--text-file",
                    str(in_txt),
                    "--output",
                    str(out_wav),
                    "--format",
                    "wav",
                ]
                with proc_lock:
                    prior = active_proc.get("proc")
                    if prior is not None and prior.poll() is None:
                        prior.terminate()
                        try:
                            prior.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            prior.kill()
                    proc = subprocess.Popen(
                        cmd,
                        env=env,
                        stdin=subprocess.DEVNULL,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                    )
                    active_proc["proc"] = proc
                try:
                    _, err = proc.communicate(timeout=600)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    self._send_json(504, {"error": "Synthesis timeout"})
                    return
                if proc.returncode != 0 or not out_wav.is_file():
                    self._send_json(500, {"error": (err.decode("utf-8", errors="replace") or "Synthesis interrupted")[-400:]})
                    return
                wav_bytes = out_wav.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "audio/wav")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(wav_bytes)))
            self.end_headers()
            self.wfile.write(wav_bytes)

    server = ThreadingHTTPServer((safe_host, int(port)), CascadeTTSHandler)
    print(
        json.dumps(
            {
                "status": "LISTENING",
                "url": f"http://{safe_host}:{server.server_address[1]}/v1/audio/speech",
                "default_profile": default_profile,
                "loopback_only": True,
                "auto_start": False,
            },
            ensure_ascii=False,
        ),
        flush=True,
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="msshi voice", description=__doc__)
    parser.add_argument("--home", type=Path, default=hp.resolve_hermes_home())
    parser.add_argument("--status", action="store_true", help="Status ringkas runtime OmniVoice lokal.")
    parser.add_argument("--doctor", action="store_true", help="Audit 4 komponen MSSHIVoice (mikrofon, STT, sesi/persona, TTS) + lisensi.")
    parser.add_argument("--enable", action="store_true", help="Aktifkan provider OmniVoice di profil Hermes (wajib sudah terverifikasi).")
    parser.add_argument("--install-runtime", action="store_true", help="Pasang runtime OmniVoice lokal terisolasi (opt-in).")
    parser.add_argument("--install-talk", action="store_true", help="Pasang plugin hermes-talk MIT ter-pin + contoh YAML cascade (opt-in).")
    parser.add_argument("--dry-run", action="store_true", help="Pratinjau tanpa menulis berkas.")
    parser.add_argument("--role", help="Peran bot atau profil Hermes (yukino/shizuka/val/kiki-chii/shikaku/default/custom).")
    parser.add_argument("--state", choices=router.STATES, help="Preferensi energi/tempo suara (normal/calm/tired/incident).")
    parser.add_argument("--preview-turn", action="store_true", help="Simulasi 1 giliran suara (chat vs spoken + prosodi) tanpa kredit.")
    parser.add_argument("--profile", default="default", help="Profil target untuk --preview-turn.")
    parser.add_argument("--text", default="Halo! Detail kode sudah siap di layar. Lihat https://doi.org/10.1000/test ya.", help="Teks balasan untuk --preview-turn.")
    parser.add_argument("--synthesize-wav", type=Path, help="Opsional: render WAV lokal saat --preview-turn.")
    parser.add_argument("--serve-cascade", action="store_true", help="Jalankan server loopback OpenAI-compatible /v1/audio/speech untuk hermes-talk.")
    parser.add_argument("--host", default="127.0.0.1", help="Host bind (wajib loopback: 127.0.0.1 / ::1 / localhost).")
    parser.add_argument("--port", type=int, default=8791, help="Port bind loopback (default 8791).")
    parser.add_argument("--default-profile", default="default", help="Profil default untuk --serve-cascade.")
    parser.add_argument("--json", action="store_true", help="Keluaran JSON (default JSON untuk semua sub-aksi).")

    args = parser.parse_args(argv)
    try:
        home = integ.checked(hp.normalize_hermes_root(args.home))
        if args.serve_cascade:
            return serve_cascade(home, host=args.host, port=args.port, default_profile=args.default_profile)
        if args.doctor:
            result = voice_doctor(home)
        elif args.preview_turn:
            result = preview_turn(
                home,
                args.profile,
                args.text,
                state=args.state or "normal",
                synthesize_wav=args.synthesize_wav,
            )
        elif args.install_talk:
            result = install_hermes_talk(home, dry_run=args.dry_run)
        elif args.install_runtime:
            if args.dry_run:
                result = {"dry_run": True, "action": "install_omnivoice_runtime", "home": str(home), "model_license": "CC-BY-NC"}
            else:
                result = integ.voice_install_runtime(home)
        elif args.enable:
            if args.dry_run:
                result = {"dry_run": True, "action": "enable_omnivoice_profiles", "home": str(home)}
            else:
                result = integ.voice_enable(home)
        elif args.state:
            if not args.role:
                raise ValueError("A voice state requires --role.")
            resolved = router.resolve_voice_role(home, args.role)
            path = home / "msshi-private/integrations/voice-state" / (resolved["resolved_role"] + ".json")
            result = {
                "role": resolved["resolved_role"],
                "requested_role": args.role,
                "role_source": resolved["role_source"],
                "state": args.state,
                "source": "explicit task preference",
            }
            if not args.dry_run:
                integ.atomic(path, integ.encode(result))
        else:
            result = integ.voice_status(home)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"msshi voice: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
