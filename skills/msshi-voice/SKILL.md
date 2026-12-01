---
name: msshi-voice
description: "MSSHIVoice: direct voice conversation bridge with Hermes (hermes-talk cascade mode + local OmniVoice persona prosody) preserving each bot's persona, chat code/URLs, barge-in, and license boundaries."
---

# MSSHIVoice (Hermes-Talk Cascade + OmniVoice Personas)

Use this skill when the user wants to speak directly with Hermes while keeping each bot's distinct persona (`Yukino`, `Sensei Shizuka`, `Val`, `Kiki-Chii`, `Shikaku`, or `default` resolved via `msshi-runtime/team-layout.json`).

## Core Rules

1. **Preserve visible chat answers:** Never strip code blocks, file paths, citations, or URLs from the text reply. `omnivoice_prosody_router.py` normalizes only the spoken audio stream (e.g., code fences become *"Detail kode sudah tertulis di layar"* / *"Rincian teknis sudah tertulis di layar"*, URLs become *"tautan sumber"*).
2. **Respect profile layout & persona prosody:** Always resolve `default` via `team-layout.json` (`default -> yukino` on fresh install, `default -> neutral` on `keep-hermes`, or custom `voice-role-map.json`). Multi-sentence WAV output applies each bot's `pause_ms` silence gaps between sentences.
3. **Strict loopback & on-demand only:** `msshi voice --serve-cascade` binds strictly to `127.0.0.1` (`auto_start: false`), caps request bodies at `32 KiB`, and cancels any prior synthesis subprocess on barge-in.
4. **Never mutate user provider/model/API keys:** MSSHIVoice never edits model routing, endpoints, `.env`, or `SOUL.md`.

## Terminal Commands (`0` paid model calls)

- `msshi voice --doctor --json` — inspect all 4 components (`1_microphone`, `2_stt`, `3_session_binding`, `4_tts_playback`) and license separation.
- `msshi voice --preview-turn --profile yukino --text "Halo! Cek https://doi.org/10.1000/x"` — preview chat-vs-spoken normalization and prosody offline.
- `msshi voice --serve-cascade --port 8791` — start the local OpenAI-compatible `/v1/audio/speech` bridge for `hermes-talk` cascade mode (`TALK_VOICE_MODE=cascade`, `cascade_tts: openai`, `cascade_openai_base_url: http://127.0.0.1:8791/v1`).
- `msshi voice --install-talk --dry-run` / `msshi voice --install-talk` — opt-in install of pinned `TheSmokeDev/hermes-talk` (`MIT`) plus example cascade YAML snippet.
- `msshi voice --role shizuka --state calm` — store an explicit user speaking-pace preference (`normal`, `calm`, `tired`, `incident`).

## License Separation

- **MSSHIVoice bridge & `TheSmokeDev/hermes-talk` & `ThaungThanHan/hermes-omnivoice`:** MIT.
- **`k2-fsa/OmniVoice` engine code:** Apache-2.0.
- **`k2-fsa/OmniVoice` pretrained model weights:** **CC-BY-NC** (non-commercial model weights; downloaded separately by user via `msshi voice --install-runtime`, never bundled in this MIT repository).
