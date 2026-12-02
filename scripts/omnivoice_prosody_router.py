"""Normalize speech and route explicit user energy, gender, and emotion cadence to local OmniVoice."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import wave

sys.dont_write_bytecode = True

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)

import msshi_voice_emotion as vemo

PROSODY = {
    "yukino": {
        "speeds": [0.92, 0.88, 0.89, 0.90],
        "pauses": [380, 520, 480, 420],
        "voice": "female, soft composed gentle voice, soothing intimate Mommy ASMR warmth, calm breathing pace",
    },
    "shizuka": {
        "speeds": [0.94, 0.90, 0.91, 0.93],
        "pauses": [340, 450, 430, 360],
        "voice": "female, mature warm contralto, calm motherly teacher voice, clear articulation, reassuring mentor cadence",
    },
    "shikaku": {
        "speeds": [0.94, 0.91, 0.92, 0.95],
        "pauses": [350, 440, 420, 310],
        "voice": "male, deep calm fatherly baritone, relaxed strategic commander tone, steady grounded pace",
    },
    "kiki-chii": {
        "speeds": [1.00, 0.93, 0.94, 0.97],
        "pauses": [260, 380, 370, 290],
        "voice": "female, bright expressive warm voice, enthusiastic creative director tone, lively natural cadence",
    },
    "val": {
        "speeds": [0.97, 0.93, 0.94, 0.97],
        "pauses": [300, 390, 380, 290],
        "voice": "female, clear composed analytical voice, precise academic articulation, calm steady rhythm",
    },
    "neutral": {
        "speeds": [0.96, 0.92, 0.93, 0.96],
        "pauses": [320, 420, 400, 320],
        "voice": "neutral, clear composed balanced voice, steady helpful cadence",
    },
}
ENGINE_VOICES = {
    "yukino": "female, young adult, low pitch, whisper",
    "shizuka": "female, middle-aged, low pitch",
    "shikaku": "male, middle-aged, very low pitch",
    "kiki-chii": "female, young adult, high pitch",
    "val": "female, young adult, moderate pitch",
    "neutral": "female, young adult, moderate pitch",
    "neutral_male": "male, young adult, low pitch",
}
CORE_ROLES = ("yukino", "shizuka", "shikaku", "kiki-chii", "val")
STATES = ("normal", "calm", "tired", "incident")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")


def _read_json_safe(path: Path) -> dict:
    try:
        if path.is_file() and path.stat().st_size <= 262144:
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            if isinstance(data, dict):
                return data
    except (OSError, ValueError):
        pass
    return {}


def resolve_voice_role(
    home: Path | str | None,
    requested_role: str,
    *,
    persona_hint: str = "",
) -> dict[str, str]:
    """Resolve Hermes profile or logical bot name to a concrete voice persona role, gender, and valid OmniVoice instruct."""
    raw = str(requested_role or "default").strip()
    norm = raw.lower()
    canonical = vemo.CORE_BOT_ALIASES.get(norm, norm)

    if canonical in PROSODY:
        inferred = vemo.infer_bot_gender_and_voice(
            canonical if canonical != "neutral" else raw,
            persona_hint=persona_hint,
        )
        return {
            "requested_role": raw,
            "resolved_role": canonical,
            "role_source": "direct_role",
            "gender": inferred["gender"],
            "gender_label_id": inferred["gender_label_id"],
            "gender_source": inferred["gender_source"],
            "voice_instruct": inferred["voice_instruct"],
        }

    base = Path(home) if home is not None else Path(".")
    layout = _read_json_safe(base / "msshi-runtime" / "team-layout.json")
    custom_map = _read_json_safe(base / "msshi-runtime" / "voice-role-map.json")

    if norm == "default":
        default_bot = str(layout.get("default_bot") or "").strip().lower()
        roles = layout.get("roles") if isinstance(layout.get("roles"), dict) else {}
        if default_bot == "keep-hermes":
            inferred = vemo.infer_bot_gender_and_voice("default", persona_hint=persona_hint)
            return {
                "requested_role": raw,
                "resolved_role": "neutral",
                "role_source": "team_layout_keep_hermes",
                "gender": inferred["gender"],
                "gender_label_id": inferred["gender_label_id"],
                "gender_source": inferred["gender_source"],
                "voice_instruct": inferred["voice_instruct"],
            }
        if str(roles.get("yukino") or "").strip().lower() == "default" or default_bot == "yukino":
            inferred = vemo.infer_bot_gender_and_voice("yukino")
            return {
                "requested_role": raw,
                "resolved_role": "yukino",
                "role_source": "team_layout_default_yukino",
                "gender": inferred["gender"],
                "gender_label_id": inferred["gender_label_id"],
                "gender_source": inferred["gender_source"],
                "voice_instruct": inferred["voice_instruct"],
            }
        inferred = vemo.infer_bot_gender_and_voice("default", persona_hint=persona_hint)
        return {
            "requested_role": raw,
            "resolved_role": "neutral",
            "role_source": "default_neutral_fallback",
            "gender": inferred["gender"],
            "gender_label_id": inferred["gender_label_id"],
            "gender_source": inferred["gender_source"],
            "voice_instruct": inferred["voice_instruct"],
        }

    # Check custom Bot Forge profile voice mapping first (supports string role/gender or dict override)
    custom_entry = custom_map.get(norm)
    if custom_entry is None:
        custom_entry = custom_map.get(raw)
    if custom_entry is not None:
        inferred = vemo.infer_bot_gender_and_voice(
            raw,
            persona_hint=persona_hint,
            custom_entry=custom_entry,
        )
        mapped_role = inferred.get("matched_core_role")
        if mapped_role in PROSODY:
            return {
                "requested_role": raw,
                "resolved_role": str(mapped_role),
                "role_source": "voice_role_map",
                "gender": inferred["gender"],
                "gender_label_id": inferred["gender_label_id"],
                "gender_source": inferred["gender_source"],
                "voice_instruct": inferred["voice_instruct"],
            }
        return {
            "requested_role": raw,
            "resolved_role": "neutral",
            "role_source": "voice_role_map_custom_voice",
            "gender": inferred["gender"],
            "gender_label_id": inferred["gender_label_id"],
            "gender_source": inferred["gender_source"],
            "voice_instruct": inferred["voice_instruct"],
        }

    # Check if team-layout assigns a core role to this profile name
    roles = layout.get("roles") if isinstance(layout.get("roles"), dict) else {}
    for role_id, target_profile in roles.items():
        if str(target_profile or "").strip().lower() == norm and role_id in PROSODY:
            inferred = vemo.infer_bot_gender_and_voice(role_id)
            return {
                "requested_role": raw,
                "resolved_role": role_id,
                "role_source": "team_layout_reverse_match",
                "gender": inferred["gender"],
                "gender_label_id": inferred["gender_label_id"],
                "gender_source": inferred["gender_source"],
                "voice_instruct": inferred["voice_instruct"],
            }

    inferred = vemo.infer_bot_gender_and_voice(raw, persona_hint=persona_hint)
    return {
        "requested_role": raw,
        "resolved_role": "neutral",
        "role_source": "custom_neutral_fallback",
        "gender": inferred["gender"],
        "gender_label_id": inferred["gender_label_id"],
        "gender_source": inferred["gender_source"],
        "voice_instruct": inferred["voice_instruct"],
    }


def normalize(text: str, role: str, *, allow_nonverbal: bool = True) -> str:
    replacement = (
        " Detail kode sudah tertulis di layar. "
        if role == "shikaku"
        else " Rincian teknis sudah tertulis di layar. "
    )
    fence = chr(96) * 3
    text = re.sub("(?s)" + fence + ".*?" + fence, replacement, text)
    text = re.sub(r"https?://\S+", " tautan sumber ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"(?m)^\s*(?:#{1,6}|[-*>])\s*", "", text)
    text = re.sub(r"[*_\x60~]+", "", text)
    for pattern, spoken in (
        (r"\bMSSHI\b", "M S S H I"),
        (r"\bMuZA\b", "Muza"),
        (r"\bS1\b", "Strata Satu"),
        (r"\bS2\b", "Strata Dua"),
        (r"\bS3\b", "Strata Tiga"),
        (r"\bRp0\b", "nol rupiah"),
        (r"\bUMKM\b", "U M K M"),
    ):
        text = re.sub(pattern, spoken, text)
    text = vemo.sanitize_and_canonicalize_nonverbal_tags(text, allow_nonverbal=allow_nonverbal)
    return re.sub(r"\s+", " ", text).strip()


def split_sentences(text: str) -> list[str]:
    """Split normalized speech text into sentence chunks for natural pause_ms stitching."""
    cleaned = re.sub(r"\s+", " ", str(text or "")).strip()
    if not cleaned:
        return []
    raw_parts = [p.strip() for p in _SENTENCE_SPLIT_RE.split(cleaned) if p.strip()]
    if len(raw_parts) <= 1:
        return raw_parts
    merged: list[str] = []
    for part in raw_parts:
        if merged and len(merged[-1]) < 12:
            merged[-1] = f"{merged[-1]} {part}"
        else:
            merged.append(part)
    return merged


def stitch_wav_segments(segments: list[tuple[Path, int]], output_path: Path) -> Path:
    """Concatenate mono/stereo PCM WAV segments with per-segment variable silence frames."""
    if not segments:
        raise ValueError("No WAV segments provided for stitching.")
    output_path.parent.mkdir(parents=True, exist_ok=True)
    first_path = segments[0][0]
    with wave.open(str(first_path), "rb") as first:
        params = first.getparams()
        nchannels = first.getnchannels()
        sampwidth = first.getsampwidth()
        framerate = first.getframerate()

    with wave.open(str(output_path), "wb") as out:
        out.setparams(params)
        for idx, (seg, pause_ms) in enumerate(segments):
            with wave.open(str(seg), "rb") as reader:
                if (
                    reader.getnchannels() != nchannels
                    or reader.getsampwidth() != sampwidth
                    or reader.getframerate() != framerate
                ):
                    raise ValueError(f"Incompatible WAV parameters in segment: {seg}")
                out.writeframes(reader.readframes(reader.getnframes()))
            if idx + 1 < len(segments):
                silence_frames = int(round(framerate * max(int(pause_ms), 0) / 1000.0))
                if silence_frames > 0:
                    out.writeframes(b"\x00" * (silence_frames * nchannels * sampwidth))
    return output_path


def stitch_wav_with_pauses(wav_paths: list[Path], pause_ms: int, output_path: Path) -> Path:
    """Concatenate mono/stereo PCM WAV segments with constant silence frames matching pause_ms."""
    if not wav_paths:
        raise ValueError("No WAV segments provided for stitching.")
    pairs = [
        (seg, int(pause_ms) if idx + 1 < len(wav_paths) else 0)
        for idx, seg in enumerate(wav_paths)
    ]
    return stitch_wav_segments(pairs, output_path)


def parameters(
    role: str,
    state: str,
    *,
    gender: str | None = None,
    voice_instruct: str | None = None,
    emotion: str = "NEUTRAL",
) -> dict:
    resolved = role if role in PROSODY else "neutral"
    row = PROSODY[resolved]
    index = STATES.index(state)
    resolved_gender = gender or ("male" if resolved == "shikaku" else "female")
    if voice_instruct:
        inst = vemo.validate_omnivoice_instruct(voice_instruct)
    elif resolved == "neutral" and resolved_gender == "male":
        inst = vemo.validate_omnivoice_instruct(ENGINE_VOICES["neutral_male"])
    else:
        inst = vemo.validate_omnivoice_instruct(ENGINE_VOICES[resolved])
    return {
        "speed": row["speeds"][index],
        "pause_ms": row["pauses"][index],
        "voice": "instruct:" + inst,
        "voice_instruct": inst,
        "gender": resolved_gender,
        "gender_label_id": "laki-laki" if resolved_gender == "male" else "perempuan",
        "emotion": emotion if emotion in vemo.EMOTIONS else "NEUTRAL",
        "persona_style": row["voice"],
        "state": state,
        "pause_ms_wired": True,
        "variable_cadence_wired": True,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--home", type=Path, required=True)
    parser.add_argument("--role", required=True, help="Bot role, 'default', or custom Hermes profile name.")
    parser.add_argument("--state", choices=STATES)
    parser.add_argument("--text-file", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--format", choices=("wav", "mp3", "ogg", "flac"), default="wav")
    parser.add_argument("--describe", action="store_true")
    parser.add_argument("--utterance", default="", help="Optional user utterance for 7-state emotion detection.")
    parser.add_argument("--emotion", choices=vemo.EMOTIONS, help="Optional explicit 7-state emotion override.")
    parser.add_argument("--humanize", action="store_true", help="Enable Dessa-inspired variable clause cadence & bounded human opener.")
    parser.add_argument("--persona-hint", default="", help="Optional persona text hint for custom bot gender inference.")
    args = parser.parse_args(argv)

    role_info = resolve_voice_role(args.home, args.role, persona_hint=args.persona_hint)
    resolved_role = role_info["resolved_role"]

    state = args.state
    if state is None:
        state = "normal"
        for cand_name in dict.fromkeys((args.role, resolved_role)):
            preference = args.home / "msshi-private/integrations/voice-state" / (cand_name + ".json")
            if preference.is_file():
                try:
                    value = json.loads(preference.read_text(encoding="utf-8")).get("state", "normal")
                    state = value if value in STATES else "normal"
                    break
                except (OSError, ValueError):
                    pass

    raw_text = args.text_file.read_text(encoding="utf-8-sig") if args.text_file.is_file() else ""
    emotion_report = vemo.detect_turn_emotion(
        args.utterance,
        raw_text,
        state=state,
        explicit_emotion=args.emotion,
    )
    detected_emotion = emotion_report["emotion"]
    selected = {
        **parameters(
            resolved_role,
            state,
            gender=role_info["gender"],
            voice_instruct=role_info["voice_instruct"],
            emotion=detected_emotion,
        ),
        **role_info,
        "emotion_report": emotion_report,
    }
    if args.describe:
        print(json.dumps(selected, ensure_ascii=False))
        return 0

    runtime = args.home / "msshi-private/omnivoice-runtime"
    model = runtime / "model"
    if not (model / "model.safetensors").is_file():
        raise FileNotFoundError("Install the verified OmniVoice model first.")
    allow_nv = detected_emotion != "SERIOUS_FOCUSED"
    text = normalize(args.text_file.read_text(encoding="utf-8-sig"), resolved_role, allow_nonverbal=allow_nv)
    if not text:
        raise ValueError("No spoken text remains after normalization.")
    if len(text) > 1500:
        raise ValueError("Use speech chunks below 1500 characters on this local CPU runtime.")

    os.environ.update(
        HF_HOME=str(runtime / "hf-cache"),
        HF_HUB_OFFLINE="1",
        HF_HUB_DISABLE_XET="1",
        TRANSFORMERS_OFFLINE="1",
        OMP_NUM_THREADS="2",
        MKL_NUM_THREADS="2",
        NUMBA_NUM_THREADS="2",
    )
    os.environ["OMNIVOICE_MODEL"] = str(model)
    os.environ["OMNIVOICE_DEVICE"] = "cpu"
    os.environ["OMNIVOICE_DTYPE"] = "float32"
    os.environ["OMNIVOICE_NUM_STEP"] = "16"
    os.environ["OMNIVOICE_LOAD_ASR"] = "false"
    os.environ["OMNIVOICE_LANGUAGE"] = "Indonesian"
    os.environ["OMNIVOICE_VOICE"] = selected["voice"]
    ffmpeg = args.home / "tools/ffmpeg-9.0.1-win32-x64/bin/ffmpeg.exe"
    if ffmpeg.is_file():
        os.environ["FFMPEG_BINARY"] = str(ffmpeg)
        os.environ["PATH"] = str(ffmpeg.parent) + os.pathsep + os.environ.get("PATH", "")

    import torch

    torch.set_num_threads(2)
    torch.set_num_interop_threads(1)
    from hermes_omnivoice.provider import OmniVoiceTTSProvider

    args.output.parent.mkdir(parents=True, exist_ok=True)
    print("OmniVoice loading local model for this speech request.", flush=True)
    provider = OmniVoiceTTSProvider()

    use_cadence = bool(args.humanize or detected_emotion != "NEUTRAL")
    cadence = vemo.compose_human_cadence(
        text,
        role=resolved_role,
        gender=role_info["gender"],
        base_voice_instruct=role_info["voice_instruct"],
        base_speed=selected["speed"],
        base_pause_ms=selected["pause_ms"],
        emotion=detected_emotion,
        humanize=args.humanize,
    )

    if args.format == "wav" and use_cadence and len(cadence["segments"]) > 1:
        seg_dir_parent = runtime / "temp"
        seg_dir_parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="msshi-voice-seg-", dir=str(seg_dir_parent)) as seg_tmp:
            seg_pairs: list[tuple[Path, int]] = []
            for idx, seg in enumerate(cadence["segments"]):
                seg_out = Path(seg_tmp) / f"seg_{idx:03d}.wav"
                provider.synthesize(
                    seg["text"],
                    str(seg_out),
                    voice=seg["voice"],
                    model=str(model),
                    speed=seg["speed"],
                    format="wav",
                )
                seg_pairs.append((seg_out, int(seg["pause_after_ms"])))
            produced = str(stitch_wav_segments(seg_pairs, args.output))
        sentence_count = len(cadence["segments"])
    else:
        spoken_final = cadence["spoken_text"] if args.humanize else text
        sentences = split_sentences(spoken_final)
        if args.format == "wav" and len(sentences) > 1 and selected["pause_ms"] > 0:
            seg_dir_parent = runtime / "temp"
            seg_dir_parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="msshi-voice-seg-", dir=str(seg_dir_parent)) as seg_tmp:
                seg_paths: list[Path] = []
                for idx, sentence in enumerate(sentences):
                    seg_out = Path(seg_tmp) / f"seg_{idx:03d}.wav"
                    provider.synthesize(
                        sentence,
                        str(seg_out),
                        voice=selected["voice"],
                        model=str(model),
                        speed=selected["speed"],
                        format="wav",
                    )
                    seg_paths.append(seg_out)
                produced = str(stitch_wav_with_pauses(seg_paths, selected["pause_ms"], args.output))
        else:
            produced = provider.synthesize(
                spoken_final,
                str(args.output),
                voice=selected["voice"],
                model=str(model),
                speed=selected["speed"],
                format=args.format,
            )
        sentence_count = len(sentences)

    print(
        json.dumps(
            {
                "output": produced,
                "role": resolved_role,
                "requested_role": args.role,
                "gender": role_info["gender"],
                "emotion": detected_emotion,
                "humanize": bool(args.humanize),
                "sentences": sentence_count,
                "prosody": selected,
                "unload": "process exit",
                "at": datetime.now(timezone.utc).isoformat(),
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
