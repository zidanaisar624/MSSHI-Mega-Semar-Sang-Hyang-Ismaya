---
name: msshi-voice
description: "MSSHIVoice: direct voice conversation bridge with Hermes (hermes-talk cascade mode + local OmniVoice human-cadence, name-to-gender laki/cewe inference, work-disciplined 7-emotion engine, opt-in acoustic consent gate, and local PII redactor)."
---

# MSSHIVoice (Hermes-Talk Cascade + Human-Cadence & Emotion-Aware OmniVoice Personas)

Use this skill when the user wants to speak directly with Hermes while keeping each bot's realistic conversational cadence, gender-matched voice (`laki-laki` / `perempuan` inferred from persona or custom Bot Forge name), genuine bounded empathy, and strict focus on the actual task (`Yukino`, `Sensei Shizuka`, `Val`, `Kiki-Chii`, `Shikaku`, `default`, or any custom Bot Forge profile).

## Core Rules

1. **Preserve visible chat answers:** Never strip code blocks, file paths, citations, or URLs from the text reply. `omnivoice_prosody_router.py` normalizes only the spoken audio stream (e.g., code fences become *"Detail kode sudah tertulis di layar"* / *"Rincian teknis sudah tertulis di layar"*, URLs become *"tautan sumber"*).
2. **Name-to-Gender & Persona Voice Routing (`laki-laki` vs `perempuan`):**
   - Core 5 MuZA bots remain locked (`yukino`, `shizuka`, `val`, `kiki-chii` = `female`; `shikaku` / `sir-robot` = `male`).
   - Custom Bot Forge profiles automatically resolve `male` vs `female` from honorifics (`Pak/Mas/Bang/Mr` vs `Bu/Mbak/Neng/Ms`), Indonesian/Japanese/international names, persona hints, or explicit overrides in `msshi-runtime/voice-role-map.json` — and every generated `instruct:` string strictly conforms to OmniVoice's `_INSTRUCT_VALID_EN` grammar.
3. **Human Cadence & Work-Grounded 7-Emotion Discipline:**
   - Supports 7 states (`NEUTRAL`, `HAPPY`, `EXCITED`, `SAD_EMPATHETIC`, `CALM_REASSURING`, `SERIOUS_FOCUSED`, `TIRED`) plus opt-in on-device WAV acoustic prosody analysis gated behind explicit consent (`--consent-emotion`; `0` cloud calls, `0 MB` extra ML weights).
   - `--humanize` applies clause-level variable micro-pauses (shorter breath pauses at commas/conjunctions vs reflective pauses at transitions), native OmniVoice non-verbal cues (`[laughter]`, `[sigh]`, `[surprise-oh]`, suppressed automatically during `SERIOUS_FOCUSED`/`incident`), and at most **1 short empathetic opening beat** before returning to crisp, disciplined task execution.
4. **Local Voice PII Redactor (Opt-In):** `--redact-pii` locally masks Indonesian NIK (16 digits), `+62`/`08xx` phone numbers, emails, payment cards, and API keys (`sk-`, `ghp_`, `AIza`) before external LLM transmission.
5. **Strict loopback, on-demand only, zero config mutation:** `msshi voice --serve-cascade` binds strictly to `127.0.0.1` (`auto_start: false`), caps request bodies at `32 KiB`, cancels prior synthesis on barge-in, and never edits model routing, endpoints, `.env`, or `SOUL.md`.

## Terminal Commands (`0` paid model calls)

- `msshi voice --doctor --json` — inspect all 4 components (`1_microphone`, `2_stt`, `3_session_binding`, `4_tts_playback`), gender bindings, emotion engine status, and license separation.
- `msshi voice --infer-gender "Pak Raka"` — inspect deterministic gender (`laki-laki` / `perempuan`) and validated OmniVoice `instruct:` voice design for any bot name.
- `msshi voice --preview-turn --profile "Pak Raka" --utterance "Lagi capek banget" --text "Fungsi utamanya sudah rapi, tinggal uji batas inputnya." --humanize` — preview 7-emotion classification, Dessa-style variable clause cadence, work-focus directive, and chat preservation offline (add `--synthesize-wav out.wav` for local CPU WAV render).
- `msshi voice --pilot-turn --profile shizuka --utterance "Hubungi 081234567890" --redact-pii` — run bound-session pilot with local PII redaction, idempotent `turn_id`, and ambiguous-action guard.
- `msshi voice --serve-cascade --port 8791` — start the local OpenAI-compatible `/v1/audio/speech` bridge for `hermes-talk` cascade mode (`TALK_VOICE_MODE=cascade`, `cascade_tts: openai`, `cascade_openai_base_url: http://127.0.0.1:8791/v1`).
- `msshi voice --install-talk --dry-run` / `msshi voice --install-talk` — opt-in install of pinned `TheSmokeDev/hermes-talk` (`MIT`) plus example cascade YAML snippet.
- `msshi voice --role shizuka --state calm` — store an explicit user speaking-pace preference (`normal`, `calm`, `tired`, `incident`).

## License Separation

- **MSSHIVoice bridge, human-emotion/gender engine, `TheSmokeDev/hermes-talk`, `ThaungThanHan/hermes-omnivoice`, & `ahmedeltaher/Agnentic-Voice-AI-SDK` architectural reference:** MIT.
- **`k2-fsa/OmniVoice` engine code:** Apache-2.0.
- **`k2-fsa/OmniVoice` pretrained model weights:** **CC-BY-NC** (non-commercial model weights; downloaded separately by user via `msshi voice --install-runtime`, never bundled in this MIT repository).
