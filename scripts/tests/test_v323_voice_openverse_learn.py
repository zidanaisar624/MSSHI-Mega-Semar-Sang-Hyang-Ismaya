"""Offline unit tests for MSSHI Core v3.2.3: MSSHIVoice, Openverse Sound Design, LearnHarness DAG, and interaction license retention."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import msshi_learn as learn_mod
import msshi_voice as voice_mod
import omnivoice_prosody_router as router_mod


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _write_dummy_wav(path: Path, frames: int = 240, framerate: int = 24000) -> None:
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(struct.pack("<" + "h" * frames, *([1000] * frames)))


class V323FeaturesTests(unittest.TestCase):
    def test_voice_role_resolution_and_pause_ms_wav_stitching(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            rt = home / "msshi-runtime"
            rt.mkdir(parents=True)

            # keep-hermes layout -> default resolves to neutral
            (rt / "team-layout.json").write_text(
                json.dumps({"default_bot": "keep-hermes", "roles": {"yukino": "yukino"}}),
                encoding="utf-8",
            )
            self.assertEqual(router_mod.resolve_voice_role(home, "default")["resolved_role"], "neutral")
            self.assertEqual(router_mod.resolve_voice_role(home, "yukino")["resolved_role"], "yukino")

            # fresh default-yukino layout -> default resolves to yukino
            (rt / "team-layout.json").write_text(
                json.dumps({"default_bot": "yukino", "roles": {"yukino": "default"}}),
                encoding="utf-8",
            )
            self.assertEqual(router_mod.resolve_voice_role(home, "default")["resolved_role"], "yukino")

            # custom Bot Forge profile mapping
            (rt / "voice-role-map.json").write_text(
                json.dumps({"mentor-fisika": "shizuka"}),
                encoding="utf-8",
            )
            self.assertEqual(router_mod.resolve_voice_role(home, "mentor-fisika")["resolved_role"], "shizuka")
            self.assertEqual(router_mod.resolve_voice_role(home, "bot-baru")["resolved_role"], "neutral")

            # sentence splitting and pause_ms WAV stitching
            parts = router_mod.split_sentences("Halo Zidan, kita mulai pelan-pelan. Ini kalimat kedua! Siap lanjut?")
            self.assertEqual(len(parts), 3)
            s1, s2, out = home / "s1.wav", home / "s2.wav", home / "stitched.wav"
            _write_dummy_wav(s1, frames=240, framerate=24000)
            _write_dummy_wav(s2, frames=240, framerate=24000)
            router_mod.stitch_wav_with_pauses([s1, s2], pause_ms=500, output_path=out)
            with wave.open(str(out), "rb") as wf:
                # 240 + 12000 silence (500ms @ 24kHz) + 240 = 12480
                self.assertEqual(wf.getnframes(), 240 + 12000 + 240)

    def test_msshi_voice_doctor_preview_and_loopback_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "msshi-runtime").mkdir(parents=True)
            (home / "msshi-runtime/team-layout.json").write_text(
                json.dumps({"default_bot": "keep-hermes", "roles": {"yukino": "yukino"}}),
                encoding="utf-8",
            )
            doc = voice_mod.voice_doctor(home)
            self.assertEqual(doc["model_calls"], 0)
            self.assertEqual(doc["network_calls"], 0)
            for key in ("1_microphone", "2_stt", "3_session_binding", "4_tts_playback"):
                self.assertIn(key, doc["components"])
            self.assertIn("CC-BY-NC", doc["licenses"]["omnivoice_model_weights"])

            turn = voice_mod.preview_turn(
                home,
                "shikaku",
                "Cek patch ini:\n```python\nx = 1\n```\nSumber https://doi.org/10.1000/abc",
                state="calm",
            )
            self.assertEqual(turn["resolved_role"], "shikaku")
            self.assertIn("```python", turn["chat_text_preserved"])
            self.assertIn("Detail kode sudah tertulis di layar", turn["spoken_text"])
            self.assertNotIn("https://", turn["spoken_text"])

            # Non-loopback host MUST be rejected
            with self.assertRaises(ValueError):
                voice_mod.validate_loopback_host("0.0.0.0")
            self.assertEqual(voice_mod.validate_loopback_host("127.0.0.1"), "127.0.0.1")

    def test_openverse_sound_design_offline_mock_and_ssrf_guard(self):
        ov_mod = _load_module(
            "msshi_openverse_sound_test",
            ROOT / "skills" / "openverse-sound-design" / "scripts" / "msshi_openverse_sound.py",
        )
        # SSRF & non-HTTPS guards
        for bad in ("http://api.openverse.org/v1/audio/", "https://127.0.0.1/a.mp3", "https://localhost/a.mp3", "https://10.0.0.1/a.mp3"):
            with self.assertRaises(ValueError):
                ov_mod.validate_public_https_url(bad)

        fake_payload = {
            "result_count": 2,
            "page_count": 1,
            "results": [
                {
                    "id": "aud-1",
                    "title": "Rain Ambience",
                    "creator": "FoleyArtist",
                    "source": "freesound",
                    "category": "sound_effect",
                    "duration": 5200,
                    "url": "https://cdn.example.org/rain.wav",
                    "license": "by",
                    "license_version": "4.0",
                    "attribution": '"Rain Ambience" by FoleyArtist (CC BY 4.0)',
                },
                {
                    "id": "aud-2",
                    "title": "Synth Loop NC",
                    "creator": "IndieMaker",
                    "source": "jamendo",
                    "category": "music",
                    "duration": 18000,
                    "url": "https://cdn.example.org/synth.mp3",
                    "license": "by-nc",
                    "license_version": "4.0",
                    "attribution": '"Synth Loop NC" by IndieMaker (CC BY-NC 4.0)',
                },
            ],
        }
        res = ov_mod.search_openverse(
            "rain ambience",
            category="sound_effect",
            commercial_only=True,
            fetcher=lambda _u, _h: json.dumps(fake_payload).encode("utf-8"),
        )
        self.assertEqual(len(res["items"]), 2)
        self.assertTrue(res["items"][0]["commercial_safe"])
        self.assertIsNone(res["items"][0]["license_warning"])
        self.assertFalse(res["items"][1]["commercial_safe"])
        self.assertIn("NON_COMMERCIAL_ONLY", res["items"][1]["license_warning"])

        md = ov_mod.render_cue_sheet_markdown(res["items"], project_name="Short Film Test")
        self.assertIn("Rain Ambience", md)
        self.assertIn("PERINGATAN (Cek NC/ND)", md)

        with tempfile.TemporaryDirectory() as tmp:
            dl = ov_mod.download_with_attribution(
                url="https://cdn.example.org/rain.wav",
                title="Rain Ambience",
                creator="FoleyArtist",
                license_code="by",
                attribution='"Rain Ambience" by FoleyArtist (CC BY 4.0)',
                out_dir=Path(tmp),
                fetcher=lambda _u: b"RIFF0000WAVE",
            )
            self.assertTrue(Path(dl["audio_path"]).is_file())
            self.assertTrue(Path(dl["attribution_sidecar"]).is_file())
            self.assertTrue(Path(dl["cue_sheet_path"]).is_file())

    def test_learnharness_clean_room_dag_and_checkpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            dag = learn_mod.create_learning_dag(home, "Kalkulus Dasar", goal="Paham turunan fungsi")
            self.assertTrue(dag["created"])
            self.assertEqual(dag["node_count"], 5)
            self.assertEqual(dag["next_unlocked_nodes"], ["n1_baseline_probe"])

            # Prereq guard: cannot jump directly to n2 before n1 mastered
            with self.assertRaises(ValueError):
                learn_mod.record_learning_checkpoint(home, dag["slug"], "n2_core_intuition", "tebakan awal")

            # Master n1 -> unlocks n2
            chk = learn_mod.record_learning_checkpoint(
                home, dag["slug"], "n1_baseline_probe", "Turunan mengukur laju perubahan sesaat", mastered=True
            )
            self.assertEqual(chk["status"], "mastered")
            self.assertEqual(chk["newly_unlocked"], ["n2_core_intuition"])
            self.assertTrue(Path(chk["ledger_path"]).is_file())

            st = learn_mod.learn_status(home)
            self.assertEqual(st["learnharness_external"]["license"], "AGPL-3.0-only")
            self.assertFalse(st["learnharness_external"]["vendored_in_msshi_repo"])
            self.assertEqual(st["learning_dags"]["count"], 1)

    def test_interaction_compactor_preserves_license_and_access_status_lines(self):
        inter_mod = _load_module(
            "msshi_interaction_v323_test",
            ROOT / "hermes_plugins" / "msshi-interaction" / "__init__.py",
        )
        sample = (
            "Judul: Deep Residual Learning\n"
            "DOI: 10.1109/CVPR.2016.90\n"
            + ("Filler penjelasan panjang satu " * 20)
            + "\nLisensi: CC-BY-4.0\n"
            + "Status akses: green_oa_accepted_manuscript\n"
            + ("Baris tambahan narasi umum tanpa sitasi.\n" * 25)
        )
        compacted = inter_mod._compact_preserve_code_and_citations(sample, 260)
        self.assertIn("Lisensi: CC-BY-4.0", compacted)
        self.assertIn("Status akses: green_oa", compacted)


if __name__ == "__main__":
    unittest.main()
