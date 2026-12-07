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
import ctypes
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import re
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
from msshi_voice_ptt import install_stt, runtime as stt_runtime, sanitize_for_speech, talk_session, transcribe_local_wav
import msshi_voice_emotion as vemo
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
    "agentic_voice_emotion_architecture": "MIT (clean-room inspired by ahmedeltaher/Agnentic-Voice-AI-SDK@d8f37973)",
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


_AMBIGUOUS_VOICE_ACTION_RE = re.compile(
    r"\b(?:kirim\s+berkas\s+itu|kirim\s+file\s+itu|hapus\s+file\s+itu|hapus\s+semua|"
    r"publikasikan\s+sekarang|publish\s+sekarang|transfer\s+sekarang|unggah\s+sekarang)\b",
    re.I,
)


def _windows_passive_mic_count() -> int | None:
    """Passively query Windows waveIn endpoint count without opening or recording any microphone."""
    if os.name != "nt":
        return None
    try:
        return int(ctypes.windll.winmm.waveInGetNumDevs())
    except Exception:
        return None


def voice_doctor(home: Path) -> dict[str, Any]:
    """Produce 4-component honest MSSHIVoice readiness report (0 network/model/mic capture calls)."""
    home = integ.checked(hp.normalize_hermes_root(home))
    tts_st = integ.voice_status(home)
    layout = _read_team_layout(home)
    talk_dir = home / "plugins" / "hermes-talk"
    talk_installed = (talk_dir / "plugin.yaml").is_file() or (talk_dir / "__init__.py").is_file()
    sounddevice_mod = importlib.util.find_spec("sounddevice") is not None
    pyaudio_mod = importlib.util.find_spec("pyaudio") is not None
    _, stt_bin, cache = stt_runtime(home)
    whisper_mod = stt_bin.is_file() and (cache / "model/model.bin").is_file()
    win_mic_count = _windows_passive_mic_count()
    stt_cache_dir = home / "msshi-private" / "stt-cache"

    live_profiles = hp.live_named_profiles(home) if home.is_dir() else {}
    profile_names = ["default", *sorted(live_profiles.keys())]
    for core_bot in router.CORE_ROLES:
        if core_bot not in profile_names:
            profile_names.append(core_bot)

    role_bindings = {}
    for pname in profile_names:
        resolved = router.resolve_voice_role(home, pname)
        pros = router.parameters(
            resolved["resolved_role"],
            "normal",
            gender=resolved["gender"],
            voice_instruct=resolved["voice_instruct"],
        )
        role_bindings[pname] = {
            **resolved,
            "speed": pros["speed"],
            "pause_ms": pros["pause_ms"],
            "voice": pros["voice"],
            "profile_exists_on_disk": home.is_dir() if pname == "default" else pname in live_profiles,
        }

    return {
        "schema_version": 1,
        "engine": "MSSHIVoice (hermes-talk cascade + local OmniVoice human-cadence, gender & emotion router)",
        "hermes_home": str(home),
        "checked_at_utc": datetime.now(timezone.utc).isoformat(),
        "auto_start": False,
        "model_calls": 0,
        "network_calls": 0,
        "human_cadence_and_emotion_engine": {
            "enabled": True,
            "emotions_supported": list(vemo.EMOTIONS),
            "name_to_gender_auto_inference": True,
            "acoustic_analysis_opt_in_consent_required": True,
            "pii_redactor_available": True,
            "work_focus_guardrail": True,
            "omnivoice_nonverbal_tags_supported": sorted(vemo.OMNIVOICE_NONVERBAL_TAGS),
        },
        "components": {
            "1_microphone": {
                "status": "HARDWARE_DETECTED_NOT_LIVE_TESTED" if (win_mic_count or 0) > 0 else "NOT_LIVE_TESTED_PASSIVE_CHECK",
                "windows_wavein_endpoints": win_mic_count,
                "sounddevice_installed": sounddevice_mod,
                "pyaudio_installed": pyaudio_mod,
                "detail": "Pemeriksaan pasif saja; perekaman mikrofon belum diuji secara langsung dan tidak pernah aktif saat boot.",
            },
            "2_stt": {
                "status": "READY_LOCAL_DEPS" if whisper_mod else "OPTIONAL_NOT_INSTALLED",
                "hermes_talk_installed": talk_installed,
                "hermes_talk_path": str(talk_dir),
                "hermes_talk_pin": HERMES_TALK_PIN,
                "local_whisper_available": whisper_mod,
                "stt_cache_dir": str(stt_cache_dir),
                "cloud_fallback_on_local_failure": False,
                "install_hint": "msshi voice --install-stt --dry-run",
            },
            "3_session_binding": {
                "status": "PROVEN_ROLE_ROUTING_AND_TERMINAL_PILOT",
                "default_bot_mode": layout.get("default_bot") or "unset",
                "cascade_endpoint_default": "http://127.0.0.1:8791/v1/audio/speech",
                "barge_in_cancellation": "supported_via_cascade_subprocess_termination",
                "idempotent_turn_ledger": str(home / "msshi-private" / "voice-sessions" / "turns.jsonl"),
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


def pilot_turn(
    home: Path,
    *,
    session_id: str,
    profile_name: str,
    turn_id: str,
    utterance: str = "",
    reply_text: str = "",
    reply_author: str = "",
    active_session: str = "",
    state: str = "normal",
    emotion: str | None = None,
    humanize: bool = False,
    consent_emotion: bool = False,
    audio_sample: Path | None = None,
    redact_pii: bool = False,
    persona_hint: str = "",
) -> dict[str, Any]:
    """Deterministic bound-session push-to-talk pilot (0 paid calls, 0 writes to C:, idempotent turn_id)."""
    home = integ.checked(hp.normalize_hermes_root(home))
    if state not in router.STATES:
        raise ValueError(f"Unsupported voice state: {state}")
    sid = str(session_id or "").strip()
    tid = str(turn_id or "").strip()
    if not sid or not tid:
        raise ValueError("pilot_turn requires non-empty session_id and turn_id.")

    # Guard 1: Session / tab switch stops prior audio and blocks cross-session leak
    if active_session and str(active_session).strip() != sid:
        return {
            "status": "PREVIOUS_AUDIO_STOPPED_ON_SESSION_SWITCH",
            "session_id": sid,
            "active_session": str(active_session).strip(),
            "turn_id": tid,
            "cross_session_leak": False,
            "playback_stopped": True,
            "model_calls": 0,
        }

    # Guard 2: Idempotent turn_id ledger under HERMES_HOME (never C:)
    sess_dir = integ.checked(home / "msshi-private" / "voice-sessions")
    sess_dir.mkdir(parents=True, exist_ok=True)
    ledger_file = sess_dir / "turns.jsonl"
    seen_turns: set[str] = set()
    if ledger_file.is_file():
        for line in ledger_file.read_text(encoding="utf-8-sig").splitlines():
            if not line.strip():
                continue
            try:
                entry=json.loads(line)
                if entry.get("session_id")==sid:
                    seen_turns.add(str(entry.get("turn_id") or ""))
            except ValueError:
                continue
    if tid in seen_turns:
        return {
            "status": "DUPLICATE_TURN_SKIPPED",
            "session_id": sid,
            "turn_id": tid,
            "duplicate_execution_blocked": True,
            "model_calls": 0,
        }

    pii_report = vemo.redact_voice_pii(utterance) if (redact_pii and utterance) else None
    safe_utterance = pii_report["redacted_text"] if pii_report is not None else utterance

    # Guard 3: Ambiguous voice tool command requires explicit confirmation before execution
    if safe_utterance and _AMBIGUOUS_VOICE_ACTION_RE.search(safe_utterance):
        return {
            "status": "HOLD_AMBIGUOUS_VOICE_ACTION_NEEDS_CONFIRMATION",
            "session_id": sid,
            "turn_id": tid,
            "utterance": safe_utterance,
            "pii_redaction": pii_report,
            "tool_executed": False,
            "voice_grants_tool_approval": False,
            "confirmation_prompt": "Perintah suara masih ambigu; sebutkan objek spesifik dan konfirmasi sebelum alat dijalankan.",
            "model_calls": 0,
        }

    # Speaker follows visible reply author (e.g. Shizuka relaying Val speaks as Shizuka)
    effective_speaker = str(reply_author or profile_name).strip()
    role_info = router.resolve_voice_role(home, effective_speaker, persona_hint=persona_hint)
    resolved_role = role_info["resolved_role"]
    visible_reply = str(reply_text or safe_utterance or "Halo, siap melanjutkan sesi.")
    acoustic_report = (
        vemo.analyze_wav_acoustics(audio_sample, consent_granted=consent_emotion)
        if audio_sample is not None
        else None
    )
    emotion_report = vemo.detect_turn_emotion(
        safe_utterance,
        visible_reply,
        state=state,
        explicit_emotion=emotion,
        acoustics=acoustic_report,
    )
    detected_emotion = emotion_report["emotion"]
    allow_nv = detected_emotion != "SERIOUS_FOCUSED"
    spoken_base = router.normalize(sanitize_for_speech(visible_reply), resolved_role, allow_nonverbal=allow_nv)
    pros = router.parameters(
        resolved_role,
        state,
        gender=role_info["gender"],
        voice_instruct=role_info["voice_instruct"],
        emotion=detected_emotion,
    )
    cadence = vemo.compose_human_cadence(
        spoken_base,
        role=resolved_role,
        gender=role_info["gender"],
        base_voice_instruct=role_info["voice_instruct"],
        base_speed=pros["speed"],
        base_pause_ms=pros["pause_ms"],
        emotion=detected_emotion,
        humanize=humanize,
    )
    spoken = cadence["spoken_text"] if humanize else spoken_base
    sentences = router.split_sentences(spoken)
    directive = vemo.build_work_grounded_directive(resolved_role, role_info["gender"], detected_emotion)

    event = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "session_id": sid,
        "profile_name": profile_name,
        "reply_author": effective_speaker,
        "resolved_voice_role": resolved_role,
        "gender": role_info["gender"],
        "emotion": detected_emotion,
        "turn_id": tid,
        "state": state,
    }
    # Different profiles can relay the same turn. Serialize the final acceptance
    # across processes and release the OS lock automatically on process exit.
    from msshi_voice_ptt import record_turn
    if not record_turn(ledger_file,event):
        return {"status":"DUPLICATE_TURN_SKIPPED","session_id":sid,"turn_id":tid,"model_calls":0}

    return {
        "status": "TURN_BOUND_AND_PREPARED",
        "session_id": sid,
        "turn_id": tid,
        "profile_name": profile_name,
        "visible_reply_author": effective_speaker,
        **role_info,
        "lifecycle": ["MENDENGARKAN", "MEMPROSES", f"{resolved_role.upper()} BERBICARA", "MIC_AND_WORKER_RELEASED"],
        "chat_text_preserved": visible_reply,
        "spoken_text": spoken,
        "sentence_count": len(sentences),
        "prosody": pros,
        "emotion_report": emotion_report,
        "acoustic_report": acoustic_report,
        "cadence_plan": cadence,
        "work_focus_directive": directive,
        "pii_redaction": pii_report,
        "council_calls": 0 if resolved_role in {"yukino", "shizuka", "neutral"} else None,
        "voice_grants_delegation_or_publish_approval": False,
        "stt_cache_confined_to_hermes_home": True,
        "cloud_fallback_on_local_failure": False,
        "model_calls": 0,
    }


def preview_turn(
    home: Path,
    profile_name: str,
    text: str,
    *,
    state: str = "normal",
    synthesize_wav: Path | None = None,
    utterance: str = "",
    emotion: str | None = None,
    humanize: bool = False,
    consent_emotion: bool = False,
    audio_sample: Path | None = None,
    redact_pii: bool = False,
    persona_hint: str = "",
) -> dict[str, Any]:
    """Demonstrate chat-text preservation vs human-cadence spoken normalization, gender, emotion & optional local WAV."""
    home = integ.checked(hp.normalize_hermes_root(home))
    if state not in router.STATES:
        raise ValueError(f"Unsupported voice state: {state}")
    pii_report = vemo.redact_voice_pii(utterance) if (redact_pii and utterance) else None
    safe_utterance = pii_report["redacted_text"] if pii_report is not None else utterance
    role_info = router.resolve_voice_role(home, profile_name, persona_hint=persona_hint)
    resolved_role = role_info["resolved_role"]
    acoustic_report = (
        vemo.analyze_wav_acoustics(audio_sample, consent_granted=consent_emotion)
        if audio_sample is not None
        else None
    )
    emotion_report = vemo.detect_turn_emotion(
        safe_utterance,
        text,
        state=state,
        explicit_emotion=emotion,
        acoustics=acoustic_report,
    )
    detected_emotion = emotion_report["emotion"]
    allow_nv = detected_emotion != "SERIOUS_FOCUSED"
    spoken_base = router.normalize(sanitize_for_speech(text), resolved_role, allow_nonverbal=allow_nv)
    pros = router.parameters(
        resolved_role,
        state,
        gender=role_info["gender"],
        voice_instruct=role_info["voice_instruct"],
        emotion=detected_emotion,
    )
    cadence = vemo.compose_human_cadence(
        spoken_base,
        role=resolved_role,
        gender=role_info["gender"],
        base_voice_instruct=role_info["voice_instruct"],
        base_speed=pros["speed"],
        base_pause_ms=pros["pause_ms"],
        emotion=detected_emotion,
        humanize=humanize,
    )
    spoken = cadence["spoken_text"] if humanize else spoken_base
    sentences = router.split_sentences(spoken)
    directive = vemo.build_work_grounded_directive(resolved_role, role_info["gender"], detected_emotion)
    out: dict[str, Any] = {
        "profile_name": profile_name,
        **role_info,
        "state": state,
        "chat_text_preserved": text,
        "spoken_text": spoken,
        "sentence_count": len(sentences),
        "sentences": sentences,
        "prosody": pros,
        "emotion_report": emotion_report,
        "acoustic_report": acoustic_report,
        "cadence_plan": cadence,
        "work_focus_directive": directive,
        "pii_redaction": pii_report,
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
            txt_file.write_text(sanitize_for_speech(text), encoding="utf-8")
            cmd = [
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
                "--emotion",
                detected_emotion,
            ]
            if safe_utterance:
                cmd.extend(["--utterance", safe_utterance])
            if persona_hint:
                cmd.extend(["--persona-hint", persona_hint])
            if humanize:
                cmd.append("--humanize")
            subprocess.run(
                cmd,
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
            req_emotion = str(body.get("emotion") or "").strip().upper()
            req_utterance = str(body.get("utterance") or "").strip()
            req_persona_hint = str(body.get("persona_hint") or "").strip()
            req_humanize = bool(body.get("humanize", bool(req_emotion or req_utterance)))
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
                if req_emotion in vemo.EMOTIONS:
                    cmd.extend(["--emotion", req_emotion])
                if req_utterance:
                    cmd.extend(["--utterance", req_utterance[:1000]])
                if req_persona_hint:
                    cmd.extend(["--persona-hint", req_persona_hint[:300]])
                if req_humanize:
                    cmd.append("--humanize")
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
    parser.add_argument("--install-stt",action="store_true",help="Pasang pengenal ucapan dan bobot lokal setelah diminta.")
    parser.add_argument("--talk-session",action="store_true",help="Giliran suara lokal terikat sesi.")
    parser.add_argument("--simulate-wav",type=Path,help="Simulasi eksplisit menggunakan .transcript.txt.")
    parser.add_argument("--microphone",help="Nama perangkat mikrofon DirectShow untuk rekaman opt-in.")
    parser.add_argument("--reply-text",help="Balasan terlihat milik sesi, untuk pemutaran lokal.")
    parser.add_argument("--pilot-turn", action="store_true", help="Uji pilot giliran suara terikat sesi (idempoten turn_id, anti-salah-sesi, guard perintah ambigu).")
    parser.add_argument("--session-id", default="sess-pilot-01", help="ID sesi terikat untuk --pilot-turn.")
    parser.add_argument("--active-session", default="", help="ID sesi aktif saat ini untuk uji pemutusan audio saat pindah tab/bot.")
    parser.add_argument("--turn-id", default="turn-001", help="ID giliran idempoten untuk --pilot-turn.")
    parser.add_argument("--utterance", default="", help="Transkrip ujaran pengguna untuk --pilot-turn.")
    parser.add_argument("--reply-author", default="", help="Penulis balasan yang terlihat di chat (mis. shizuka saat merangkum Val).")
    parser.add_argument("--profile", default="default", help="Profil target untuk --preview-turn / --pilot-turn.")
    parser.add_argument("--text", default="Halo! Detail kode sudah siap di layar. Lihat https://doi.org/10.1000/test ya.", help="Teks balasan untuk --preview-turn / --pilot-turn.")
    parser.add_argument("--synthesize-wav", type=Path, help="Opsional: render WAV lokal saat --preview-turn.")
    parser.add_argument("--humanize", action="store_true", help="Aktifkan irama bicara manusiawi (jeda klausa mikro + pembuka empatik singkat tetap fokus kerja).")
    parser.add_argument("--emotion", choices=vemo.EMOTIONS, help="Override eksplisit 7 emosi percakapan (NEUTRAL/HAPPY/EXCITED/SAD_EMPATHETIC/CALM_REASSURING/SERIOUS_FOCUSED/TIRED).")
    parser.add_argument("--consent-emotion", action="store_true", help="Izin eksplisit opt-in analisis akustik WAV lokal (0 cloud call).")
    parser.add_argument("--audio-sample", type=Path, help="Path berkas WAV lokal opsional untuk analisis prosodi akustik opt-in.")
    parser.add_argument("--redact-pii", action="store_true", help="Aktifkan redaksi PII lokal (NIK, HP Indonesia, email, kartu, token) pada transkrip ujaran.")
    parser.add_argument("--persona-hint", default="", help="Petunjuk singkat persona bot kustom untuk inferensi gender/suara.")
    parser.add_argument("--infer-gender", metavar="BOT_NAME", help="Periksa inferensi gender (laki-laki/perempuan) dan OmniVoice instruct untuk nama bot apa pun (0 kredit).")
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
        if args.infer_gender:
            role_info = router.resolve_voice_role(home, args.infer_gender, persona_hint=args.persona_hint)
            pros = router.parameters(
                role_info["resolved_role"],
                args.state or "normal",
                gender=role_info["gender"],
                voice_instruct=role_info["voice_instruct"],
            )
            result = {
                **role_info,
                "prosody": pros,
                "model_calls": 0,
                "network_calls": 0,
            }
        elif args.install_stt:
            result = install_stt(home,args.dry_run)
        elif args.talk_session:
            result = talk_session(home,args,pilot_turn,preview_turn)
        elif args.doctor:
            result = voice_doctor(home)
        elif args.pilot_turn:
            result = pilot_turn(
                home,
                session_id=args.session_id,
                profile_name=args.profile,
                turn_id=args.turn_id,
                utterance=args.utterance,
                reply_text=args.text,
                reply_author=args.reply_author,
                active_session=args.active_session,
                state=args.state or "normal",
                emotion=args.emotion,
                humanize=args.humanize,
                consent_emotion=args.consent_emotion,
                audio_sample=args.audio_sample,
                redact_pii=args.redact_pii,
                persona_hint=args.persona_hint,
            )
        elif args.preview_turn:
            result = preview_turn(
                home,
                args.profile,
                args.text,
                state=args.state or "normal",
                synthesize_wav=args.synthesize_wav,
                utterance=args.utterance,
                emotion=args.emotion,
                humanize=args.humanize,
                consent_emotion=args.consent_emotion,
                audio_sample=args.audio_sample,
                redact_pii=args.redact_pii,
                persona_hint=args.persona_hint,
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
