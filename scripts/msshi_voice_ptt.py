"""Opt-in, sequential, local push-to-talk. No recognizer is started on import."""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import wave

from msshi_integrations import checked


def sanitize_for_speech(text):
    text = re.sub(r'~~~[\s\S]*?(?:~~~|$)|\x60{3}[\s\S]*?(?:\x60{3}|$)', 'Contoh kode lengkap ada di layar.', text)
    return re.sub(r'https?://\S+|\b10\.\d{4,9}/\S+', 'Tautan rujukan tercatat di percakapan.', text)


def runtime(home):
    base = checked(home / 'msshi-private/stt-runtime')
    return base, checked(base / ('venv/Scripts/python.exe' if os.name == 'nt' else 'venv/bin/python')), checked(home / 'msshi-private/stt-cache')


def install_stt(home, dry_run=False):
    base, py, cache = runtime(home)
    report = dict(status='PREVIEW' if dry_run else 'INSTALLED', runtime=str(base), model_directory=str(cache/'model'), model_calls=0)
    if dry_run:
        return report
    cache.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, PIP_CACHE_DIR=str(cache/'pip'), TEMP=str(cache), TMP=str(cache), HF_HOME=str(cache))
    if not py.is_file():
        subprocess.run([sys.executable,'-m','venv',str(base/'venv')],env=env,check=True)
    subprocess.run([str(py),'-m','pip','install','faster-whisper>=1.1,<2'],env=env,check=True)
    # This explicit installation is the only download path. Recognition is offline.
    subprocess.run([str(py),'-c','from faster_whisper.utils import download_model; import sys; download_model("base", output_dir=sys.argv[1])',str(cache/'model')],env=env,check=True)
    return report


def transcribe_local_wav(home, wav_path, *, language='id', simulate=False):
    if str(wav_path).startswith(("\\\\","//")):
        raise ValueError("Pilih WAV pada disk lokal.")
    wav = checked(wav_path)
    if wav.suffix.lower() != '.wav' or not wav.is_file() or not 0 < wav.stat().st_size < 25*1024*1024:
        raise ValueError('Pilih WAV lokal di bawah 25 MiB.')
    with wave.open(str(wav),'rb') as stream:
        if not stream.getnframes():
            raise ValueError('WAV kosong.')
    report = dict(network_calls=0,billable=False,worker_exited=True)
    if simulate or os.environ.get('MSSHI_VOICE_SIMULATE') == '1':
        side = checked(wav.with_suffix('.transcript.txt'))
        if not side.is_file() or side.stat().st_size > 64*1024:
            return dict(report,ok=False,status='SIMULATED_TRANSCRIPT_MISSING')
        transcript = side.read_text(encoding='utf-8-sig').strip()
        return dict(report,ok=bool(transcript),provider='simulated_offline',text=transcript,status='SIMULATED')
    _, py, cache = runtime(home)
    model = checked(cache/'model')
    env = dict(os.environ, HF_HUB_OFFLINE='1',HF_HOME=str(cache),XDG_CACHE_HOME=str(cache),MSSHI_WAV_INPUT=str(wav),MSSHI_WAV_LANG=language)
    if py.is_file() and (model/'model.bin').is_file():
        worker = ('import sys; from faster_whisper import WhisperModel; '
                  'm=WhisperModel(sys.argv[1],device="cpu",compute_type="int8",cpu_threads=2,local_files_only=True); '
                  'segments,_=m.transcribe(sys.argv[2],language=sys.argv[3],beam_size=1); '
                  'print(" ".join(s.text for s in segments))')
        cmd = [str(py),'-B','-X','utf8','-c',worker,str(model),str(wav),language]
        engine = 'faster_whisper_local'
    elif os.name == 'nt' and shutil.which('powershell.exe'):
        # Only use an installed recognizer explicitly matching the requested language.
        script = """$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Speech
$t=[System.Speech.Recognition.SpeechRecognitionEngine]
$r=$t::InstalledRecognizers() | Where-Object {$_.Culture.TwoLetterISOLanguageName -eq $env:MSSHI_WAV_LANG} | Select-Object -First 1
if (!$r) { exit 3 }
$e=New-Object System.Speech.Recognition.SpeechRecognitionEngine($r)
try { $e.LoadGrammar((New-Object System.Speech.Recognition.DictationGrammar))
$e.SetInputToWaveFile($env:MSSHI_WAV_INPUT)
while ($null -ne ($word=$e.Recognize())) { $word.Text } } finally { $e.Dispose() }"""
        cmd = ['powershell.exe','-NoProfile','-NonInteractive','-Command',script]
        engine = 'windows_system_speech'
    else:
        return dict(report,ok=False,status='STT_RUNTIME_NOT_INSTALLED')
    try:
        p = subprocess.run(cmd,env=env,capture_output=True,encoding='utf-8',errors='replace',timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return dict(report,ok=False,status='LOCAL_STT_FAILED')
    if p.returncode:
        return dict(report,ok=False,status='STT_RUNTIME_NOT_INSTALLED' if engine=='windows_system_speech' else 'LOCAL_STT_FAILED')
    transcript=p.stdout.strip()
    return dict(report,ok=bool(transcript),text=transcript,provider=engine,status='TRANSCRIBED' if transcript else 'NO_SPEECH')


def record_turn(path,event):
    lock = checked(path.with_suffix('.lock'))
    with lock.open('a+b') as stream:
        stream.seek(0)
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(stream.fileno(),msvcrt.LK_LOCK,1)
        else:
            import fcntl
            fcntl.flock(stream,fcntl.LOCK_EX)
        with checked(path).open('a+',encoding='utf-8') as log:
            log.seek(0)
            for line in log:
                try:
                    row=json.loads(line)
                except ValueError:
                    continue
                if (row.get('session_id'),row.get('turn_id')) == (event['session_id'],event['turn_id']):
                    return False
            log.write(json.dumps(event,ensure_ascii=False)+'\n')
        return True


def ram_mb():
    try:
        import psutil
        proc=psutil.Process()
        return round(sum(p.memory_info().rss for p in [proc,*proc.children(recursive=True)])/1048576,1)
    except (ImportError,OSError,RuntimeError):
        return None


def talk_session(home,args,pilot,preview):
    import threading
    if args.dry_run and not args.simulate_wav:
        return {'status':'PREVIEW_NO_CAPTURE','model_calls':0,'raw_audio_retained':False}
    if args.active_session and args.active_session != args.session_id:
        return {'status':'SESSION_MISMATCH','model_calls':0,'raw_audio_retained':False}
    root=checked(home/'msshi-private/voice-sessions')
    root.mkdir(parents=True,exist_ok=True)
    before=ram_mb()
    samples=[] if before is None else [before]
    done=threading.Event()
    def measure():
        while not done.wait(.1):
            value=ram_mb()
            if value is not None:
                samples.append(value)
    watcher=threading.Thread(target=measure,daemon=True)
    watcher.start()
    first_audio=None
    result={}
    try:
        with tempfile.TemporaryDirectory(dir=root,prefix='ptt-') as scratch:
            wav=Path(scratch)/'capture.wav'
            if args.simulate_wav:
                wav=checked(args.simulate_wav)
            else:
                if not sys.stdin.isatty() or not args.microphone or not shutil.which('ffmpeg'):
                    return {'status':'MIC_INPUT_REQUIRED','hint':'Pilih --microphone dengan nama perangkat Windows.','model_calls':0}
                input('Tekan Enter untuk mulai merekam, lalu Enter untuk berhenti. ')
                proc=subprocess.Popen(['ffmpeg','-loglevel','error','-f','dshow','-i','audio='+args.microphone,'-t','90','-ac','1','-ar','16000',str(wav)],stdin=subprocess.PIPE)
                try:
                    input('MENDENGARKAN — Enter untuk memproses. ')
                finally:
                    if proc.poll() is None:
                        try:
                            proc.communicate(b'q\n',timeout=5)
                        except subprocess.TimeoutExpired:
                            proc.kill()
                            proc.wait()
            eos=time.perf_counter()
            speech=transcribe_local_wav(home,wav,simulate=bool(args.simulate_wav))
            if not speech['ok']:
                result=speech
            else:
                options=dict(state=args.state or 'normal',humanize=args.humanize,emotion=args.emotion,redact_pii=args.redact_pii,persona_hint=args.persona_hint)
                result=pilot(home,session_id=args.session_id,profile_name=args.profile,turn_id=args.turn_id,utterance=speech['text'],reply_text=args.reply_text or '',reply_author=args.reply_author,active_session=args.active_session,**options)
                if result.get('status')=='TURN_BOUND_AND_PREPARED' and args.reply_text and not args.dry_run and not args.simulate_wav:
                    import winsound,msvcrt
                    out=Path(scratch)/'reply.wav'
                    preview(home,result['visible_reply_author'],args.reply_text,synthesize_wav=out,**options)
                    with wave.open(str(out),'rb') as audio:
                        duration=audio.getnframes()/audio.getframerate()
                    winsound.PlaySound(str(out),winsound.SND_FILENAME|winsound.SND_ASYNC)
                    first_audio=round(1000*(time.perf_counter()-eos),1)
                    until=time.monotonic()+duration
                    try:
                        while time.monotonic()<until:
                            if msvcrt.kbhit() and msvcrt.getwch() in ('\r','\x1b'):
                                break
                            time.sleep(.02)
                    finally:
                        winsound.PlaySound(None,0)
    finally:
        done.set()
        watcher.join()
    return dict(result,eos_to_first_audio_ms=first_audio,ram_mb_before=before,ram_mb_peak=max(samples,default=None),ram_mb_after=ram_mb(),raw_audio_retained=False,model_calls=0)
