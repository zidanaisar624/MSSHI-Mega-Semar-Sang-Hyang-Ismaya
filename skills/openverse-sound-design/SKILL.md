---
name: openverse-sound-design
description: "Rp0 open-licensed sound design for Kiki-Chii via WordPress Openverse API (Freesound, Jamendo, Wikimedia): search SFX, foley, ambience, and music with commercial filtering and mandatory CC attribution cue sheets."
---

# Openverse Sound Design (Kiki-Chii)

Use this skill whenever **Kiki-Chii** needs sound effects (SFX), foley, room ambience, UI clicks, transitions, or background music for videos, reels, Hyperframes, slides, or animations at **Rp0 / \$0** without mandatory API keys.

## Workflow & Licensing Rules

1. **Search first with commercial filter by default:** Use `scripts/msshi_openverse_sound.py search "<query>" --category sound_effect --commercial-only` (covers `CC0`, `PDM`, `CC-BY`, `CC-BY-SA`).
2. **Flag non-commercial (`NC`) or no-derivatives (`ND`) explicitly:** Never silently drop `CC-BY-NC` or `CC-BY-ND` audio into a commercial or monetized video edit; always warn the user with `license_warning`.
3. **Mandatory Attribution Cue Sheet:** Every downloaded audio file is stored under `$HERMES_HOME/Kiki_Sound_Design/` with an automatic `<filename>.attribution.json` sidecar and an entry in `CUE_SHEET_ATTRIBUTION.md` so YouTube/Reels/film credits stay legally clean.
4. **Zero paid calls & bounded downloads:** Pure Python stdlib, HTTPS-only allowlist (`api.openverse.org` for search; public HTTPS audio URLs only for download, rejecting loopback/private hosts), `<= 4 MiB` JSON cap, `<= 25 MiB` per audio file.

## Commands

- Search SFX: `python -B -X utf8 skills/openverse-sound-design/scripts/msshi_openverse_sound.py search "rain forest ambience" --category sound_effect --commercial-only --json`
- Search music: `python -B -X utf8 skills/openverse-sound-design/scripts/msshi_openverse_sound.py search "lo-fi chill" --category music --commercial-only --json`
- Generate attribution cue sheet: `python -B -X utf8 skills/openverse-sound-design/scripts/msshi_openverse_sound.py cue-sheet --input results.json --out CUE_SHEET_ATTRIBUTION.md`
- Download approved track with sidecar attribution: `python -B -X utf8 skills/openverse-sound-design/scripts/msshi_openverse_sound.py download --url "https://..." --title "..." --creator "..." --license "by" --attribution "..."`

Optional higher rate limits: users who have their own Openverse OAuth token may set `OPENVERSE_ACCESS_TOKEN` in their private environment; MSSHI never stores or requests credentials automatically.
