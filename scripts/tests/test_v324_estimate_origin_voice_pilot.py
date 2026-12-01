"""Offline unit tests for MSSHI Core v3.2.4: Estimator, Shared Ledger, 60-Item Calibration, Combo Router, Path to Origin, 3D Colab Notebook, and MSSHIVoice Session Pilot."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import msshi_combo_router as combo_mod
import msshi_estimate as est_mod
import msshi_path_to_origin as origin_mod
import msshi_voice as voice_mod


class V324FoundationTests(unittest.TestCase):
    def test_60_example_indonesian_calibration_and_hard_role_locks(self):
        bench = est_mod.run_calibration_benchmark()
        self.assertEqual(bench["total_cases"], 60)
        self.assertGreaterEqual(bench["accuracy_pct"], 95.0, f"Mismatches: {bench['mismatches']}")
        self.assertEqual(bench["false_council_offers"], 0)
        self.assertEqual(bench["yukino_shizuka_council_violations"], 0)

        # Venting with thesis keyword -> 0 project points, light, 0 Council
        vent = est_mod.classify_active_turn("aku lagi capek mikirin skripsi", bot_role="yukino")
        self.assertEqual(vent["tier"], "light")
        self.assertFalse(vent["council_allowed"])
        self.assertEqual(vent["council_calls"], 0)

        # Light 4 GB RAM mode blocks Council even on heavy Val request
        val_light = est_mod.classify_active_turn(
            "Bandingkan metode 8 paper ini, periksa bukti, lalu buat matriks.",
            bot_role="val",
            tools_needed=2,
            attachments=2,
            dependent_stages=3,
            resource_profile="light",
        )
        self.assertEqual(val_light["tier"], "heavy")
        self.assertFalse(val_light["council_allowed"])
        self.assertEqual(val_light["council_calls"], 0)

    def test_preflight_estimator_and_atomic_shared_balance_ledger(self):
        # SB-02: $1.10 balance, $0.12 Council -> HOLD (Rp15.680 < Rp16.000), recalc 1-bot -> ALLOW ($1.07)
        hold = est_mod.estimate_task(
            bot="val",
            mode="type_2_council_2_rounds",
            balance_usd="1.10",
            min_cost_usd="0.04",
            max_cost_usd="0.12",
            fx_idr=16000,
        )
        self.assertEqual(hold["decision"], "HOLD_BELOW_RESERVE")
        self.assertEqual(hold["lowest_remaining_idr"], 15680)
        self.assertIn("Rp15.680", hold["first_line_summary"])
        self.assertEqual(hold["council_calls"], 6)
        self.assertFalse(hold["send_executed"])

        recalc = est_mod.estimate_task(
            bot="val",
            mode="type_2_council_2_rounds",
            balance_usd="1.10",
            recalc_single_bot=True,
            single_bot_max_cost_usd="0.03",
            fx_idr=16000,
        )
        self.assertEqual(recalc["decision"], "ALLOW")
        self.assertEqual(recalc["lowest_remaining_usd"], "1.07")
        self.assertEqual(recalc["council_calls"], 0)

        # SB-04: Unlisted/null rate NEVER coerces to $0
        unk = est_mod.estimate_task(bot="kiki-chii", balance_usd="1.10", model_id="vendor/unlisted-mystery-model")
        self.assertEqual(unk["decision"], "HOLD_UNKNOWN_COST")
        self.assertEqual(unk["ui_label"], "Biaya belum diketahui")
        self.assertFalse(unk["allow_billable_call"])
        self.assertTrue(unk["allow_offline_work"])

        free = est_mod.estimate_task(bot="val", balance_usd="1.10", model_id="local/verified-free")
        self.assertEqual(free["decision"], "ALLOW_FREE_LOCAL")

        # SB-03: Two bots sharing $1.10 atomically + cancel-after-send hold
        with tempfile.TemporaryDirectory() as tmp:
            ledger = est_mod.SharedBalanceLedger(Path(tmp) / "ledger.json")
            ledger.init_balance("1.10", reserve_usd="1.00", fx_idr=16000)
            a_res = ledger.reserve("job-val-a", "0.07")
            b_blocked = ledger.reserve("job-shikaku-b", "0.06")
            self.assertEqual(a_res["decision"], "RESERVED_ALLOW")
            self.assertEqual(b_blocked["decision"], "HOLD_ACTIVE_RESERVATION")
            self.assertEqual(b_blocked["lowest_remaining_usd"], "0.97")
            ledger.settle("job-val-a", "0.04")
            b_after = ledger.reserve("job-shikaku-b", "0.06")
            self.assertEqual(b_after["decision"], "RESERVED_ALLOW")
            self.assertEqual(b_after["lowest_remaining_usd"], "1.00")
            ledger.settle("job-shikaku-b", "0.06")
            self.assertEqual(ledger.status()["balance_usd"], "1.00")

            # Cancel-after-send keeps unreconciled hold
            ledger.init_balance("1.10", reserve_usd="1.00", fx_idr=16000)
            ledger.reserve("job-inflight", "0.08")
            ledger.cancel_after_send("job-inflight")
            blocked_after_cancel = ledger.reserve("job-next", "0.05")
            self.assertEqual(blocked_after_cancel["decision"], "HOLD_ACTIVE_RESERVATION")

    def test_sovereign_combo_router_guards(self):
        # Old image in history does NOT lock trailing text-only turn to vision
        msgs_old_img = [
            {"role": "user", "content": [{"type": "image_url", "url": "local"}]},
            {"role": "assistant", "content": "ok"},
            {"role": "user", "content": "Ringkas 2 kalimat saja."},
        ]
        self.assertEqual(combo_mod.detect_trailing_capabilities(msgs_old_img), [])

        # Trailing PDF floats PDF-capable candidate to front while preserving fallback list
        msgs_pdf = [{"role": "user", "content": [{"type": "file", "mime_type": "application/pdf"}]}]
        caps = combo_mod.detect_trailing_capabilities(msgs_pdf)
        self.assertEqual(caps, ["pdf"])
        ordered = combo_mod.reorder_candidates_by_capabilities(
            [{"id": "t1", "capabilities": []}, {"id": "t2", "capabilities": ["pdf"]}],
            caps,
        )
        self.assertEqual([c["id"] for c in ordered], ["t2", "t1"])

        # Safety stops: partial output, valid tool call with empty text, unknown next rate
        self.assertFalse(combo_mod.evaluate_fallback_step(attempt_index=0, partial_output_emitted=True)["allow_fallback"])
        self.assertEqual(
            combo_mod.evaluate_fallback_step(attempt_index=0, has_valid_tool_call_with_empty_text=True)["decision"],
            "KEEP_RESPONSE_VALID_TOOL_CALL",
        )
        self.assertFalse(combo_mod.evaluate_fallback_step(attempt_index=0, next_candidate_rate_known=False)["allow_fallback"])
        with self.assertRaises(ValueError):
            combo_mod.probe_loopback_bridge("https://evil.example.com/v1")

    def test_path_to_origin_all_scenarios_edge_cases_and_3d_artifacts(self):
        self.assertEqual(origin_mod.expand_handle_variants("kreator{?}id"), ["kreator_id", "kreator-id", "kreator.id"])
        chk = origin_mod.check_handles_offline("kreator{?}id", ["youtube", "instagram"])
        self.assertEqual(chk["bypass_attempts"], 0)
        ig_rows = [r for r in chk["results"] if r["platform"] == "instagram"]
        ig_valid = [r for r in ig_rows if r["handle"] in ("kreator_id", "kreator.id")]
        ig_illegal = [r for r in ig_rows if r["handle"] == "kreator-id"]
        self.assertEqual(len(ig_valid), 2)
        self.assertTrue(all(r["source_label"] == "belum dapat diperiksa" for r in ig_valid))
        self.assertEqual(len(ig_illegal), 1)
        self.assertEqual(ig_illegal[0]["status"], "ILLEGAL")

        # PTO-01 incomplete brief
        p1 = origin_mod.validate_origin_brief({"user_original_material": "catatan", "has_licensed_clip": False})
        self.assertEqual(p1["status"], "INCOMPLETE_BRIEF_ASK_MISSING")
        self.assertFalse(p1["three_second_hook_claim_allowed"])

        # PTO-02 verbatim clone
        p2 = origin_mod.validate_origin_brief({"clone_verbatim_requested": True})
        self.assertEqual(p2["status"], "REJECT_CLONE_OFFER_ABSTRACT_PATTERN")
        self.assertEqual(p2["final_scripts_before_approval"], 0)

        # PTO-03 unverified impact claim -> 1 single relay question
        p3 = origin_mod.validate_origin_brief({
            "user_original_material": "repo",
            "audience_and_outcome": "HRD",
            "visible_differentiator": "benchmark",
            "user_approved_brief": True,
            "unverified_impact_claim": "300%",
            "has_metric_proof_for_claim": False,
        })
        self.assertEqual(p3["status"], "HOLD_UNVERIFIED_IMPACT_CLAIM_SINGLE_RELAY_QUESTION")
        self.assertEqual(p3["questions_to_user"], 1)

        # PTO-04 reuse Val brief & block unapproved second Council
        p4 = origin_mod.validate_origin_brief({
            "user_original_material": "rekaman sendiri",
            "audience_and_outcome": "UMKM",
            "visible_differentiator": "uji kamera statis",
            "user_approved_brief": True,
            "val_brief_already_reviewed": True,
            "second_council_requested_on_kiki": True,
            "second_council_budget_approved": False,
        })
        self.assertEqual(p4["status"], "BRIEF_VALID_REUSE_VAL_FINDINGS_BLOCK_UNAPPROVED_SECOND_COUNCIL")
        self.assertFalse(p4["second_council_allowed"])

        # PTO-05 light mode + login wall + goal changed
        p5 = origin_mod.validate_origin_brief({
            "resource_profile": "light",
            "source_gated_by_login": True,
            "goal_changed_after_approval": True,
        })
        self.assertEqual(p5["status"], "REQUIRES_NEW_BRIEF_APPROVAL_AND_LICENSED_CLIP")
        self.assertEqual(p5["source_label"], "belum dapat diperiksa")
        self.assertEqual(p5["bypass_attempts"], 0)
        self.assertEqual(p5["council_calls"], 0)

        # Edge cases 1-4
        self.assertEqual(
            origin_mod.validate_origin_brief({"source_withdrawn_after_approval": True})["status"],
            "REVISE_SOURCE_AND_REAPPROVE",
        )
        self.assertEqual(
            origin_mod.evaluate_identity_separation("@kreator_senja", "@kreatorsenja_id")["decision"],
            "KEEP_SEPARATE_IDENTITIES",
        )
        self.assertEqual(
            origin_mod.validate_origin_brief({"resume_after_app_restart": True})["status"],
            "REVERIFY_APPROVAL_RECEIPT_BEFORE_PRODUCTION",
        )
        with tempfile.TemporaryDirectory() as tmp:
            ldir = Path(tmp)
            valid_req = {
                "user_original_material": "rekaman asli",
                "audience_and_outcome": "mahasiswa",
                "visible_differentiator": "uji langsung",
                "user_approved_brief": True,
                "request_id": "prod-req-001",
            }
            r1 = origin_mod.validate_origin_brief(valid_req, ledger_dir=ldir)
            r2 = origin_mod.validate_origin_brief(valid_req, ledger_dir=ldir)
            self.assertEqual(r1["executions"], 1)
            self.assertEqual(r2["executions"], 0)

            ws = origin_mod.generate_offline_3d_worksheet("Maskot Semar Chibi", ldir)
            self.assertTrue(Path(ws["worksheet_path"]).is_file())
            self.assertFalse(ws["gpu_required"])

        # Verify Colab notebook JSON structure and territory warning
        nb_path = ROOT / "notebooks" / "creative" / "MuZA_3D_Colab_Bridge.ipynb"
        self.assertTrue(nb_path.is_file())
        nb = json.loads(nb_path.read_text(encoding="utf-8"))
        self.assertEqual(nb["nbformat"], 4)
        nb_text = json.dumps(nb)
        self.assertIn("TripoSR", nb_text)
        self.assertIn("Uni Eropa", nb_text)

    def test_msshivoice_pilot_turn_session_binding_idempotency_and_guards(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "msshi-runtime").mkdir(parents=True)
            (home / "msshi-runtime/team-layout.json").write_text(
                json.dumps({"default_bot": "keep-hermes", "roles": {"yukino": "yukino"}}),
                encoding="utf-8",
            )
            # Relay author speaks as visible author (Shizuka summarizing Val -> voice shizuka)
            t1 = voice_mod.pilot_turn(
                home,
                session_id="sess-shizuka-1",
                profile_name="val",
                reply_author="shizuka",
                turn_id="turn-001",
                utterance="Sensei, apa hasil Val?",
                reply_text="Menurut Val, paper di https://doi.org/10.1000/x cocok.",
            )
            self.assertEqual(t1["status"], "TURN_BOUND_AND_PREPARED")
            self.assertEqual(t1["resolved_role"], "shizuka")
            self.assertIn("https://doi.org/", t1["chat_text_preserved"])
            self.assertNotIn("https://", t1["spoken_text"])

            # Duplicate turn_id blocked
            t1_dup = voice_mod.pilot_turn(
                home,
                session_id="sess-shizuka-1",
                profile_name="shizuka",
                turn_id="turn-001",
                utterance="ulang",
            )
            self.assertEqual(t1_dup["status"], "DUPLICATE_TURN_SKIPPED")

            # Session switch stops previous playback
            switched = voice_mod.pilot_turn(
                home,
                session_id="sess-shizuka-1",
                active_session="sess-kiki-2",
                profile_name="shizuka",
                turn_id="turn-002",
                utterance="halo",
            )
            self.assertEqual(switched["status"], "PREVIOUS_AUDIO_STOPPED_ON_SESSION_SWITCH")
            self.assertFalse(switched["cross_session_leak"])

            # Ambiguous voice action held for explicit confirmation
            amb = voice_mod.pilot_turn(
                home,
                session_id="sess-shizuka-1",
                profile_name="shizuka",
                turn_id="turn-003",
                utterance="Tolong kirim berkas itu sekarang.",
            )
            self.assertEqual(amb["status"], "HOLD_AMBIGUOUS_VOICE_ACTION_NEEDS_CONFIRMATION")
            self.assertFalse(amb["tool_executed"])


if __name__ == "__main__":
    unittest.main()
