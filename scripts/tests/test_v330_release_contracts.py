"""Offline contracts for release 3.3.0. No credentials or audio devices needed."""
from decimal import Decimal
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
import wave
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0,str(ROOT/'scripts'))
import msshi_path_to_origin as origin
import msshi_voice as voice
from msshi_estimate import SharedBalanceLedger

spec = importlib.util.spec_from_file_location('test_interaction_v330',ROOT/'hermes_plugins/msshi-interaction/__init__.py')
interaction = importlib.util.module_from_spec(spec)
spec.loader.exec_module(interaction)


class ReleaseContracts(unittest.TestCase):
    def test_four_adapters_golden_cases(self):
        for platform in ('chatgpt','claude','msshi','antigravity'):
            contract=json.loads((ROOT/'adapters/path-to-origin'/platform/'adapter_contract.json').read_text())
            self.assertEqual(contract['platform'],platform)
            self.assertEqual(contract['validator'],'scripts/msshi_path_to_origin.py')
            for case in json.loads((ROOT/contract['fixtures']).read_text())['cases']:
                with self.subTest(platform=platform,case=case['id']), tempfile.TemporaryDirectory() as td:
                    for _ in range(case['repeat']):
                        result=origin.validate_origin_brief(case['input'],ledger_dir=Path(td))
                    self.assertEqual(result['status'],case['expected_status'])

    def test_ledger_shared_profiles_and_cancel(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td)
            ledger=SharedBalanceLedger(base/'msshi-private/shared-balance/ledger.json')
            ledger.init_balance('1.10')
            obj=interaction.Controller(base/'profiles'/'val','val',lambda:{},options={'max_dispatch_cost_usd':'0.12'})
            job={'job_id':'a'*32,'rounds_completed':0}
            self.assertEqual(obj.budget(job,'advisor'),'HOLD_BELOW_RESERVE')
            obj.options.clear()
            self.assertEqual(obj.budget(job,'advisor',True),'HOLD_UNKNOWN_COST')
            obj.options['max_dispatch_cost_usd']='0.08'
            obj._save=lambda data: None
            self.assertIsNone(obj.budget(job,'advisor',True))
            self.assertEqual(obj.budget(dict(job,job_id='b'*32),'advisor'),'HOLD_ACTIVE_RESERVATION')
            obj.close_budget(job,uncertain=True)
            self.assertEqual(len(ledger.status()['unreconciled_holds']),1)
            self.assertEqual(obj.estimate({'scope':'halo','unknown_rate':True})['route_display_label'],'Rute utama')

    def test_type_one_classification_and_settlement(self):
        with tempfile.TemporaryDirectory() as td:
            obj=interaction.Controller(Path(td),'yukino',lambda:{'session_id':'test'})
            result=obj.begin({'scope':'teliti dan buatkan banyak laporan','initial_plan':'cek data','confirmed':True})
            self.assertFalse(obj._load(result['job_id'])['turn_classification']['council_allowed'])
            ledger=SharedBalanceLedger(Path(td)/'msshi-private/shared-balance/ledger.json')
            ledger.init_balance('2.00')
            data=obj._load(result['job_id'])
            obj.options['max_dispatch_cost_usd']='0.21'
            self.assertIsNone(obj.budget(data,'advisor',True))
            key=data['budget_reservation']
            obj.billed(data,SimpleNamespace(usage_metadata={'cost_usd':'0.12'}))
            obj.close_budget(data)
            self.assertEqual(Decimal(ledger.status()['balance_usd']),Decimal('1.88'))
            self.assertFalse(ledger.settle(key,'0.12')['settled'])

    def test_before_dispatch_and_uncertain_post_send(self):
        from scripts.tests.test_interaction_controller import config, Llm
        with tempfile.TemporaryDirectory() as td:
            home=Path(td)
            ledger=SharedBalanceLedger(home/'msshi-private/shared-balance/ledger.json')
            ledger.init_balance('1.10')
            llm=Llm(fail=True)
            obj=interaction.Controller(home,'val',lambda:{'session_id':'qa'},llm=llm,
                config=config(),register_task=lambda *a,**kw: None,options={'max_dispatch_cost_usd':'0.03'})
            job=obj.begin({'scope':'evaluasi metode riset','initial_plan':'bandingkan bukti','confirmed':True})['job_id']
            step={'job_id':job,'action':'council_round'}
            self.assertEqual(obj.step(step)['decision'],'HOLD_BELOW_RESERVE')
            self.assertEqual(len(llm.calls),0)
            self.assertEqual(obj._load(job)['state'],'INITIAL_PLAN')
            ledger.init_balance('2.00')
            with self.assertRaises(TimeoutError):
                obj.step(step)
            self.assertEqual(len(llm.calls),1)
            self.assertTrue(ledger.status()['unreconciled_holds'])
            self.assertEqual(obj._load(job)['state'],'FAILED')

    def test_simulated_voice_uses_no_device_and_preserves_chat(self):
        with tempfile.TemporaryDirectory() as td:
            home=Path(td);wav=home/'sample.wav'
            with wave.open(str(wav),'wb') as w:
                w.setparams((1,2,16000,0,'NONE','not compressed'));w.writeframes(bytes(320))
            wav.with_suffix('.transcript.txt').write_text('halo',encoding='utf-8')
            args=SimpleNamespace(active_session='s',session_id='s',turn_id='1',profile='val',simulate_wav=wav,
                state='normal',humanize=False,emotion=None,redact_pii=False,persona_hint='',reply_text='Lihat https://example.org',reply_author='',dry_run=True)
            result=voice.talk_session(home,args,voice.pilot_turn,voice.preview_turn)
            self.assertEqual(result['chat_text_preserved'],args.reply_text)
            self.assertNotIn('https://',result['spoken_text'])
            self.assertFalse(result['raw_audio_retained'])
            self.assertIsNone(result['eos_to_first_audio_ms'])
            self.assertEqual(result['model_calls'],0)
