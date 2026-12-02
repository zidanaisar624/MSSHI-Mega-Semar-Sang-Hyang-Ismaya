"""Offline unit tests for MSSHI Core v3.2.5: MSSHIVoice Human Cadence, Name-Gender (Laki/Cewe), 7-Emotion & PII Redactor."""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import msshi_voice as voice_mod
import msshi_voice_emotion as vemo
import omnivoice_prosody_router as router_mod


def _write_tone_wav(path: Path, *, duration_sec: float = 0.6, amp: int = 8000, freq_hz: float = 220.0, sr: int = 16000) -> None:
    nframes = int(sr * duration_sec)
    samples = [int(amp * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(nframes)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{nframes}h", *samples))


class V325HumanVoiceEmotionGenderTests(unittest.TestCase):
    def test_1_name_to_gender_muza_and_custom_bot_forge_names_plus_overrides(self):
        # Locked 5 MuZA bots
        for fbot in ("yukino", "shizuka", "val", "kiki-chii"):
            info = vemo.infer_bot_gender_and_voice(fbot)
            self.assertEqual(info["gender"], "female", fbot)
            self.assertEqual(info["gender_label_id"], "perempuan")
            self.assertTrue(info["voice_instruct"].startswith("female,"))
        for mbot in ("shikaku", "sir-robot", "semar"):
            info = vemo.infer_bot_gender_and_voice(mbot)
            self.assertEqual(info["gender"], "male", mbot)
            self.assertEqual(info["gender_label_id"], "laki-laki")
            self.assertTrue(info["voice_instruct"].startswith("male,"))

        # Custom Indonesian, honorific, Japanese, and Western names
        male_cases = ("Raka", "Pak Budi", "Mas Bagas", "Kenji", "Damian", "Arjuna-Bot", "Bang Hendra", "Bambang-Putra")
        for name in male_cases:
            info = vemo.infer_bot_gender_and_voice(name)
            self.assertEqual(info["gender"], "male", f"Expected male for {name}, got {info}")
            self.assertTrue(info["voice_instruct"].startswith("male,"))

        female_cases = ("Ayu", "Mbak Sari", "Bu Dewi", "Sakura", "Citra-AI", "Nabila-01", "Ratna-Wati")
        for name in female_cases:
            info = vemo.infer_bot_gender_and_voice(name)
            self.assertEqual(info["gender"], "female", f"Expected female for {name}, got {info}")
            self.assertTrue(info["voice_instruct"].startswith("female,"))

        # voice-role-map.json dict override and router integration
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            rt = home / "msshi-runtime"
            rt.mkdir(parents=True)
            (rt / "voice-role-map.json").write_text(
                json.dumps(
                    {
                        "mentor-coding": {"gender": "male", "age": "middle-aged", "pitch": "very low pitch"},
                        "asisten-santai": {"gender": "cewe", "age": "young adult", "pitch": "low pitch", "whisper": True},
                    }
                ),
                encoding="utf-8",
            )
            r_male = router_mod.resolve_voice_role(home, "mentor-coding")
            self.assertEqual(r_male["resolved_role"], "neutral")
            self.assertEqual(r_male["gender"], "male")
            self.assertEqual(r_male["voice_instruct"], "male, middle-aged, very low pitch")
            p_male = router_mod.parameters(r_male["resolved_role"], "normal", gender=r_male["gender"], voice_instruct=r_male["voice_instruct"])
            self.assertEqual(p_male["voice"], "instruct:male, middle-aged, very low pitch")

            r_fem = router_mod.resolve_voice_role(home, "asisten-santai")
            self.assertEqual(r_fem["gender"], "female")
            self.assertEqual(r_fem["voice_instruct"], "female, young adult, low pitch, whisper")

            # Custom male bot name without explicit map still resolves to male voice!
            r_raka = router_mod.resolve_voice_role(home, "Pak Raka")
            self.assertEqual(r_raka["resolved_role"], "neutral")
            self.assertEqual(r_raka["gender"], "male")
            self.assertIn("male,", r_raka["voice_instruct"])

    def test_2_all_engine_voices_and_instructs_obey_omnivoice_valid_en_grammar(self):
        # Prove the legacy 'adult' crash bug is permanently gone
        self.assertNotIn("adult", router_mod.ENGINE_VOICES["neutral"].split(", "))
        with self.assertRaises(ValueError):
            vemo.validate_omnivoice_instruct("female, adult, moderate pitch")
        with self.assertRaises(ValueError):
            vemo.validate_omnivoice_instruct("male, female, young adult")

        for role, inst in router_mod.ENGINE_VOICES.items():
            validated = vemo.validate_omnivoice_instruct(inst)
            parts = [p.strip() for p in validated.split(",")]
            self.assertTrue(all(p in vemo.VALID_INSTRUCT_EN for p in parts), f"Invalid tag in {role}: {inst}")

        for role in (*router_mod.CORE_ROLES, "neutral"):
            for state in router_mod.STATES:
                for gender in ("male", "female"):
                    p = router_mod.parameters(role, state, gender=gender)
                    self.assertTrue(p["voice"].startswith("instruct:"))
                    vemo.validate_omnivoice_instruct(p["voice"].removeprefix("instruct:"))

    def test_3_seven_emotions_and_opt_in_acoustic_consent_gate(self):
        cases = [
            ("Tolong rangkum bab 2 hari ini", "normal", "NEUTRAL"),
            ("Makasih banyak ya, hasilnya mantap!", "normal", "HAPPY"),
            ("Hore akhirnya lulus dan di-acc dosen!", "normal", "EXCITED"),
            ("Aku lagi sedih dan mentok banget sama bab ini", "normal", "SAD_EMPATHETIC"),
            ("Bisa jelasin pelan-pelan langkah demi langkah?", "normal", "CALM_REASSURING"),
            ("Darurat! Server down dan ada bug kritis di produksi", "normal", "SERIOUS_FOCUSED"),
            ("Aduh capek banget habis begadang ngerjain laporan", "normal", "TIRED"),
            # Guard against false-positive technical "uji stres"
            ("Tolong jalankan uji stres pada modul HTTP", "normal", "NEUTRAL"),
        ]
        for utterance, st, expected in cases:
            res = vemo.detect_turn_emotion(utterance, state=st)
            self.assertEqual(res["emotion"], expected, f"Utterance={utterance!r} -> {res}")

        # Opt-in consent gate on WAV acoustic analyzer
        with tempfile.TemporaryDirectory() as tmp:
            wav_path = Path(tmp) / "sample.wav"
            _write_tone_wav(wav_path, duration_sec=0.5, amp=12000, freq_hz=260.0)

            denied = vemo.analyze_wav_acoustics(wav_path, consent_granted=False)
            self.assertFalse(denied["analyzed"])
            self.assertTrue(denied["consent_required"])
            self.assertIsNone(denied["acoustic_emotion_hint"])

            allowed = vemo.analyze_wav_acoustics(wav_path, consent_granted=True)
            self.assertTrue(allowed["analyzed"])
            self.assertFalse(allowed["consent_required"])
            self.assertGreater(allowed["duration_sec"], 0.4)
            self.assertIn(allowed["acoustic_emotion_hint"], vemo.EMOTIONS)

    def test_4_dessa_human_cadence_variable_pauses_nonverbal_tags_and_wav_stitching(self):
        # Canonicalize native OmniVoice non-verbal tags & strip unknown stage directions
        raw = "[giggle] Halo! [breath] Bagian ini sudah aman [unknown_stage_tag], tapi tetap cek ulang ya [gasp]."
        norm_ok = router_mod.normalize(raw, "kiki-chii", allow_nonverbal=True)
        self.assertIn("[laughter]", norm_ok)
        self.assertIn("[sigh]", norm_ok)
        self.assertIn("[surprise-oh]", norm_ok)
        self.assertNotIn("[unknown_stage_tag]", norm_ok)

        # SERIOUS_FOCUSED / incident suppresses laughter & surprise
        norm_serious = router_mod.normalize(raw, "shikaku", allow_nonverbal=False)
        self.assertNotIn("[laughter]", norm_serious)
        self.assertNotIn("[surprise-oh]", norm_serious)

        # Variable clause micro-pauses: comma < sentence <= reflective empathy
        cadence = vemo.compose_human_cadence(
            "Fungsi utamanya sudah rapi, tapi bagian validasi inputnya masih perlu kita rapikan. Setelah itu kita jalankan uji otomatisnya.",
            role="shizuka",
            gender="female",
            base_voice_instruct="female, middle-aged, low pitch",
            base_speed=0.94,
            base_pause_ms=340,
            emotion="SAD_EMPATHETIC",
            humanize=True,
        )
        self.assertTrue(cadence["opener_injected"])
        self.assertLess(cadence["comma_pause_ms"], cadence["sentence_pause_ms"])
        self.assertLessEqual(cadence["sentence_pause_ms"], cadence["reflective_pause_ms"])
        self.assertGreaterEqual(cadence["segment_count"], 3)
        self.assertEqual(cadence["segments"][0]["kind"], "opener")
        self.assertEqual(cadence["segments"][-1]["pause_after_ms"], 0)
        # Core work clauses stay anchored at base_speed (0.94)
        work_segs = [s for s in cadence["segments"] if s["kind"] != "opener"]
        self.assertTrue(all(s["speed"] == 0.94 for s in work_segs))

        # Exact frame math for variable-pause WAV stitching
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp)
            s1, s2, s3, out = p / "s1.wav", p / "s2.wav", p / "s3.wav", p / "var_stitched.wav"
            _write_tone_wav(s1, duration_sec=0.05, sr=16000)  # 800 frames
            _write_tone_wav(s2, duration_sec=0.05, sr=16000)  # 800 frames
            _write_tone_wav(s3, duration_sec=0.05, sr=16000)  # 800 frames
            router_mod.stitch_wav_segments([(s1, 150), (s2, 400), (s3, 0)], out)
            with wave.open(str(out), "rb") as wf:
                # 800 + 2400 (150ms) + 800 + 6400 (400ms) + 800 = 11200 frames
                self.assertEqual(wf.getnframes(), 800 + 2400 + 800 + 6400 + 800)

    def test_5_work_focus_guardrail_pii_redactor_and_cli_integration(self):
        # Work-focus guardrail
        d_sad = vemo.build_work_grounded_directive("yukino", "female", "SAD_EMPATHETIC")
        self.assertTrue(d_sad["work_focus_locked"])
        self.assertEqual(d_sad["max_empathy_opening_sentences"], 1)
        self.assertFalse(d_sad["task_drift_allowed"])
        self.assertFalse(d_sad["allow_laughter_tag"])
        self.assertTrue(d_sad["allow_sigh_tag"])

        d_inc = vemo.build_work_grounded_directive("shikaku", "male", "SERIOUS_FOCUSED")
        self.assertEqual(d_inc["max_empathy_opening_sentences"], 0)
        self.assertFalse(d_inc["allow_laughter_tag"])

        # Indonesian + global PII Redactor
        fake_tok = "sk" + "-demo" + ("0" * 20)
        sample = (
            "Tolong hubungi +62 812-3456-7890 atau 081398765432, email user.demo@example.com, "
            f"NIK 3201012304990001, kunci {fake_tok}."
        )
        red = vemo.redact_voice_pii(sample)
        self.assertGreaterEqual(red["redactions_count"], 5)
        self.assertIn("[REDACTED_PHONE]", red["redacted_text"])
        self.assertIn("[REDACTED_EMAIL]", red["redacted_text"])
        self.assertIn("[REDACTED_NIK]", red["redacted_text"])
        self.assertIn("[REDACTED_TOKEN]", red["redacted_text"])
        self.assertNotIn("081398765432", red["redacted_text"])
        self.assertNotIn("3201012304990001", red["redacted_text"])
        self.assertNotIn(fake_tok, red["redacted_text"])

        # End-to-end preview_turn & CLI --infer-gender / --preview-turn --humanize
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "msshi-runtime").mkdir(parents=True)
            (home / "msshi-runtime/team-layout.json").write_text(
                json.dumps({"default_bot": "keep-hermes", "roles": {"yukino": "yukino"}}),
                encoding="utf-8",
            )
            res = voice_mod.preview_turn(
                home,
                "Pak Raka",
                "Bagian fungsi utamanya sudah rapi:\n```python\ndef ok(): return True\n```\nTinggal uji batas inputnya.",
                utterance="Aduh lagi capek banget, hubungi 081234567890 ya",
                humanize=True,
                redact_pii=True,
            )
            self.assertEqual(res["gender"], "male")
            self.assertEqual(res["emotion_report"]["emotion"], "TIRED")
            self.assertTrue(res["prosody"]["voice"].startswith("instruct:male,"))
            self.assertIn("```python", res["chat_text_preserved"])
            self.assertNotIn("```python", res["spoken_text"])
            self.assertEqual(res["pii_redaction"]["redactions_count"], 1)
            self.assertTrue(res["work_focus_directive"]["work_focus_locked"])

            proc = subprocess.run(
                [
                    sys.executable,
                    "-B",
                    "-X",
                    "utf8",
                    str(ROOT / "scripts" / "msshi_voice.py"),
                    "--home",
                    str(home),
                    "--infer-gender",
                    "Mbak Kirana",
                    "--json",
                ],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=True,
            )
            cli_out = json.loads(proc.stdout)
            self.assertEqual(cli_out["gender"], "female")
            self.assertEqual(cli_out["gender_label_id"], "perempuan")
            self.assertEqual(cli_out["model_calls"], 0)


if __name__ == "__main__":
    unittest.main()
