#!/usr/bin/env python3
"""MSSHIVoice Human-Cadence, Name-Gender, Work-Disciplined 7-Emotion Engine & PII Redactor.

Pure Python standard-library module (0 MB extra idle RAM, 0 cloud/paid calls).
Clean-room MIT architecture inspired by ahmedeltaher/Agnentic-Voice-AI-SDK
(OnDeviceEmotionDetector consent gate, EmotionAwareAI, PiiRedactor) paired with
clause-level conversational cadence and k2-fsa/OmniVoice strict voice-design &
native non-verbal tag support.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import struct
import sys
from typing import Any
import wave

sys.dont_write_bytecode = True

# ---------------------------------------------------------------------------
# 1. Exact k2-fsa/OmniVoice Voice-Design Vocabulary & Non-Verbal Tag Whitelist
# ---------------------------------------------------------------------------

GENDER_TAGS = frozenset({"male", "female"})
AGE_TAGS = frozenset({"child", "teenager", "young adult", "middle-aged", "elderly"})
PITCH_TAGS = frozenset(
    {"very low pitch", "low pitch", "moderate pitch", "high pitch", "very high pitch"}
)
STYLE_TAGS = frozenset({"whisper"})
VALID_INSTRUCT_EN = GENDER_TAGS | AGE_TAGS | PITCH_TAGS | STYLE_TAGS
INSTRUCT_CATEGORIES = (GENDER_TAGS, AGE_TAGS, PITCH_TAGS, STYLE_TAGS)

OMNIVOICE_NONVERBAL_TAGS = frozenset(
    {
        "laughter",
        "sigh",
        "confirmation-en",
        "question-en",
        "question-ah",
        "question-oh",
        "question-ei",
        "question-yi",
        "surprise-ah",
        "surprise-oh",
        "surprise-wa",
        "surprise-yo",
        "dissatisfaction-hnn",
    }
)

_NONVERBAL_ALIASES: dict[str, str] = {
    "laugh": "laughter",
    "laughs": "laughter",
    "laughing": "laughter",
    "chuckle": "laughter",
    "chuckles": "laughter",
    "giggle": "laughter",
    "giggles": "laughter",
    "tertawa": "laughter",
    "tawa": "laughter",
    "haha": "laughter",
    "hehe": "laughter",
    "breath": "sigh",
    "breathe": "sigh",
    "exhale": "sigh",
    "hela napas": "sigh",
    "menghela napas": "sigh",
    "napas": "sigh",
    "gasp": "surprise-oh",
    "gasps": "surprise-oh",
    "wah": "surprise-wa",
    "whoa": "surprise-oh",
    "wow": "surprise-oh",
    "hmm": "dissatisfaction-hnn",
    "hm": "dissatisfaction-hnn",
    "mm-hmm": "confirmation-en",
    "mhm": "confirmation-en",
    "uh-huh": "confirmation-en",
}

_BRACKET_TAG_RE = re.compile(r"\[([^\[\]]+)\]")

EMOTIONS = (
    "NEUTRAL",
    "HAPPY",
    "EXCITED",
    "SAD_EMPATHETIC",
    "CALM_REASSURING",
    "SERIOUS_FOCUSED",
    "TIRED",
)

# ---------------------------------------------------------------------------
# 2. Core MuZA Personas & Name-to-Gender Inference (Laki-laki vs Perempuan)
# ---------------------------------------------------------------------------

CORE_BOT_PROFILES: dict[str, dict[str, Any]] = {
    "yukino": {
        "role": "yukino",
        "gender": "female",
        "gender_label_id": "perempuan",
        "age": "young adult",
        "pitch": "low pitch",
        "whisper": True,
        "voice_instruct": "female, young adult, low pitch, whisper",
    },
    "shizuka": {
        "role": "shizuka",
        "gender": "female",
        "gender_label_id": "perempuan",
        "age": "middle-aged",
        "pitch": "low pitch",
        "whisper": False,
        "voice_instruct": "female, middle-aged, low pitch",
    },
    "val": {
        "role": "val",
        "gender": "female",
        "gender_label_id": "perempuan",
        "age": "young adult",
        "pitch": "moderate pitch",
        "whisper": False,
        "voice_instruct": "female, young adult, moderate pitch",
    },
    "kiki-chii": {
        "role": "kiki-chii",
        "gender": "female",
        "gender_label_id": "perempuan",
        "age": "young adult",
        "pitch": "high pitch",
        "whisper": False,
        "voice_instruct": "female, young adult, high pitch",
    },
    "shikaku": {
        "role": "shikaku",
        "gender": "male",
        "gender_label_id": "laki-laki",
        "age": "middle-aged",
        "pitch": "very low pitch",
        "whisper": False,
        "voice_instruct": "male, middle-aged, very low pitch",
    },
}

CORE_BOT_ALIASES: dict[str, str] = {
    "sir-robot": "shikaku",
    "sir.robot": "shikaku",
    "sir_robot": "shikaku",
    "sirrobot": "shikaku",
    "semar": "shikaku",
    "kiki": "kiki-chii",
    "kikichii": "kiki-chii",
    "sensei-shizuka": "shizuka",
    "sensei_shizuka": "shizuka",
    "sensei shizuka": "shizuka",
}

MALE_GENDER_TOKENS = frozenset(
    {"male", "laki", "laki-laki", "pria", "cowok", "cowo", "man", "boy", "masculine"}
)
FEMALE_GENDER_TOKENS = frozenset(
    {"female", "cewe", "cewek", "perempuan", "wanita", "woman", "girl", "feminine"}
)

MALE_HONORIFICS = frozenset(
    {
        "pak",
        "bapak",
        "mas",
        "bang",
        "abang",
        "bung",
        "kang",
        "tuan",
        "mr",
        "sir",
        "bro",
        "om",
        "paman",
        "ayah",
        "koko",
        "koh",
        "ustadz",
        "ustad",
        "gus",
        "raden",
        "raja",
        "putra",
        "lord",
        "king",
        "pangeran",
        "kakek",
        "opa",
    }
)
FEMALE_HONORIFICS = frozenset(
    {
        "bu",
        "ibu",
        "mbak",
        "mba",
        "neng",
        "eneng",
        "teteh",
        "teh",
        "uni",
        "nyonya",
        "nona",
        "ms",
        "mrs",
        "miss",
        "sis",
        "tante",
        "bibi",
        "bunda",
        "mama",
        "umi",
        "ci",
        "cici",
        "nyai",
        "ratu",
        "putri",
        "lady",
        "queen",
        "mommy",
        "nenek",
        "oma",
    }
)

MIDDLE_AGED_HONORIFICS = frozenset(
    {"pak", "bapak", "bu", "ibu", "om", "tante", "ayah", "bunda", "ustadz", "ustad", "prof", "dr", "sensei"}
)
ELDERLY_HONORIFICS = frozenset({"kakek", "nenek", "opa", "oma", "eyang", "mbah"})
TEEN_HONORIFICS = frozenset({"dek", "adik", "bocil"})

# Disjoint curated given-name lexicons (Indonesian, Javanese/Sundanese, Arabic, Japanese, Western)
MALE_NAMES = frozenset(
    {
        "zidan", "aisar", "muhammad", "mohammad", "ahmad", "budi", "raka", "bagas", "dimas",
        "rizky", "rizki", "fajar", "arjuna", "bima", "satria", "hendra", "agus", "andika",
        "farhan", "ilham", "reza", "aditya", "pratama", "saputra", "wijaya", "bayu", "wahyu",
        "gilang", "galih", "danu", "rangga", "angga", "tegar", "taufik", "hidayat", "akbar",
        "ikhsan", "irfan", "yusuf", "ibrahim", "ali", "umar", "hasan", "zaki", "rafli", "rafi",
        "daffa", "naufal", "aldo", "kevin", "ryan", "david", "daniel", "michael", "alex", "leo",
        "max", "damian", "lucas", "nathan", "ethan", "arthur", "felix", "victor", "atlas",
        "orion", "titan", "jarvis", "kenji", "haruto", "ren", "hiro", "akira", "kaito", "ryu",
        "shin", "taro", "daisuke", "takumi", "eko", "joko", "santoso", "wibowo", "surya",
        "yudha", "darma", "dharma", "pandu", "panji", "radit", "raditya", "alif", "bagus",
        "cahyo", "doni", "dony", "edi", "eddy", "fadli", "fahmi", "faisal", "fandi", "faris",
        "fauzan", "febri", "ferdi", "firdaus", "ghani", "gunawan", "hadi", "hafiz", "hakim",
        "hamzah", "hanif", "hari", "haris", "herman", "heru", "imam", "indra", "iqbal",
        "ismail", "ivan", "jaka", "jamal", "kemal", "kurnia", "lukman", "lutfi", "mahendra",
        "malik", "maulana", "nando", "nugroho", "okky", "prabowo", "pramono", "puji", "rahmat",
        "rama", "ramadhan", "rayhan", "rehan", "rendi", "rendra", "ridho", "ridwan", "rifqi",
        "rio", "rizal", "robi", "rudi", "rudy", "salman", "samudra", "sandi", "setiawan",
        "sigit", "slamet", "subhan", "sultan", "supri", "syahrul", "syarif", "taufiq", "teguh",
        "tito", "toni", "tri", "usman", "vino", "wisnu", "yanto", "yoga", "yogi", "yudi",
        "zainal", "zaky", "adam", "noah", "oliver", "james", "william", "henry", "samuel",
        "benjamin", "sebastian", "gabriel", "julian", "marcus", "roman", "dante", "soren",
        "kazuki", "yuuki", "daiki", "shota", "ryota", "itsuki", "hayato", "minato", "kuro",
    }
)

FEMALE_NAMES = frozenset(
    {
        "ayu", "sari", "putri", "dewi", "citra", "nabila", "zahra", "aisyah", "intan", "lestari",
        "wulan", "kirana", "nadia", "maya", "laras", "melati", "kartika", "ratna", "indah",
        "fitri", "annisa", "anisa", "salma", "salsa", "salsabila", "yasmin", "amanda", "amelia",
        "dinda", "tiara", "mutiara", "sekar", "anggun", "cantika", "shintia", "shinta", "sinta",
        "rini", "rina", "dian", "dina", "tari", "lina", "nina", "rani", "ika", "nia", "lia",
        "mia", "vina", "vera", "bella", "clara", "claire", "elena", "sophia", "sofia", "chloe",
        "emma", "olivia", "aria", "luna", "nova", "stella", "iris", "lyra", "freya", "aurora",
        "hana", "sakura", "aoi", "mei", "yuna", "rin", "hinata", "mio", "rika", "nanami",
        "ayaka", "chisato", "adinda", "afifah", "agustin", "aina", "aini", "ajeng", "alya",
        "amira", "anggi", "anggita", "ani", "anindya", "anita", "aprilia", "arumi", "astri",
        "astrid", "aulia", "aura", "aziza", "azizah", "bunga", "cahaya", "cempaka", "cindy",
        "cinta", "delia", "desi", "desy", "devi", "devina", "diah", "diana", "dini", "dita",
        "elisa", "elsa", "endah", "endang", "erika", "erna", "estu", "eva", "fadhilah",
        "farah", "fatimah", "febrina", "fiona", "fitria", "gita", "hana", "hanifah", "hani",
        "hasna", "hesti", "hilda", "husna", "ines", "inggit", "ira", "irene", "irma", "isabela",
        "jasmine", "jelita", "jessica", "julia", "juwita", "kamila", "karina", "kayla", "keisha",
        "khairunnisa", "khansa", "laila", "laili", "latifah", "laura", "lidia", "lilis", "linda",
        "lisa", "lusi", "maemunah", "maharani", "maisa", "marta", "marwa", "maulida", "mawar",
        "mega", "meilani", "melisa", "mira", "mona", "monica", "nadine", "nadira", "nafa",
        "naila", "najwa", "nanda", "naomi", "natasha", "nayla", "nela", "nelly", "neni", "nesa",
        "nisa", "nita", "novi", "novita", "nur", "nurul", "oktavia", "oliv", "paramita",
        "permata", "pipit", "pratiwi", "puput", "puspa", "puspita", "qonita", "rahmah",
        "rahmawati", "raisa", "rania", "rasya", "ratih", "raudah", "regina", "renata", "reni",
        "resti", "retno", "ria", "riana", "rifa", "rima", "ririn", "risa", "riska", "risma",
        "rita", "rizka", "rosa", "rosita", "ruby", "safira", "safitri", "sahara", "sakinah",
        "sandra", "santi", "sarah", "saskia", "savira", "selena", "selvi", "septi", "sera",
        "serena", "shafa", "shakila", "sheila", "sherly", "silvi", "silvia", "siti", "sonia",
        "sri", "suci", "sukma", "susan", "susanti", "susi", "syafa", "syifa", "tania", "tasya",
        "tati", "tia", "tika", "tina", "tini", "titik", "titin", "triana", "ulfa", "ulfah",
        "utami", "valerie", "vanessa", "velia", "venny", "vicky", "vidya", "viona", "vita",
        "vivi", "vivian", "wahyuni", "wanda", "wardah", "widia", "widya", "wina", "winda",
        "windi", "wini", "wita", "wiwin", "yanti", "yeni", "yesi", "yulia", "yuliana", "yuni",
        "yunita", "yusra", "zahira", "zalfa", "zara", "zaskia", "zulaikha", "alice", "charlotte",
        "haruka", "kaede", "koharu", "kotone", "mai", "miku", "mizuki", "nana", "rei", "saki",
        "shiori", "tsubasa", "yui", "yuka", "yuki", "yumi", "yuzuki",
    }
)

MALE_SUFFIXES = (
    "putra", "wan", "tono", "udin", "uddin", "ullah", "ansyah", "iansyah",
    "taro", "suke", "hiro", "maru", "pratama", "wijaya", "santoso", "wibowo",
)
FEMALE_SUFFIXES = (
    "putri", "wati", "sari", "ningrum", "ningsih", "ita", "lia", "bella",
    "ina", "ana", "ko", "mi", "rahma", "fitri", "nisa", "sabila",
)

_MALE_HINT_RE = re.compile(
    r"\b(?:male|laki-laki|laki|pria|cowok|cowo|bapak|baritone|bariton|fatherly|kebapakan|masculine|maskulin)\b",
    re.I,
)
_FEMALE_HINT_RE = re.compile(
    r"\b(?:female|perempuan|wanita|cewek|cewe|ibu|soprano|contralto|motherly|keibuan|feminine|feminin)\b",
    re.I,
)


def validate_omnivoice_instruct(instruct: str) -> str:
    """Validate and normalize an OmniVoice English voice-design instruct string.

    Enforces exact _INSTRUCT_VALID_EN membership and mutually-exclusive categories
    so k2-fsa/OmniVoice._resolve_instruct never raises ValueError (e.g. rejects 'adult').
    """
    raw_items = [item.strip().lower() for item in re.split(r"\s*[,，]\s*", str(instruct or "")) if item.strip()]
    if not raw_items:
        raise ValueError("Empty OmniVoice instruct string.")
    seen_cats: set[int] = set()
    cleaned: list[str] = []
    for item in raw_items:
        if item not in VALID_INSTRUCT_EN:
            raise ValueError(
                f"Unsupported OmniVoice instruct item '{item}'. Valid items: {', '.join(sorted(VALID_INSTRUCT_EN))}"
            )
        for cat_idx, cat_set in enumerate(INSTRUCT_CATEGORIES):
            if item in cat_set:
                if cat_idx in seen_cats:
                    raise ValueError(f"Conflicting OmniVoice instruct category for '{item}' in '{instruct}'.")
                seen_cats.add(cat_idx)
                break
        cleaned.append(item)
    return ", ".join(cleaned)


def _build_instruct(gender: str, age: str = "young adult", pitch: str | None = None, whisper: bool = False) -> str:
    g = "male" if gender == "male" else "female"
    a = age if age in AGE_TAGS else "young adult"
    if pitch and pitch in PITCH_TAGS:
        p = pitch
    elif g == "male":
        p = "very low pitch" if a in {"middle-aged", "elderly"} else "low pitch"
    else:
        p = "low pitch" if a in {"middle-aged", "elderly"} else "moderate pitch"
    items = [g, a, p]
    if whisper:
        items.append("whisper")
    return validate_omnivoice_instruct(", ".join(items))


def _normalize_gender_token(value: str | None) -> str | None:
    tok = str(value or "").strip().lower()
    if tok in MALE_GENDER_TOKENS:
        return "male"
    if tok in FEMALE_GENDER_TOKENS:
        return "female"
    return None


def _tokenize_name(raw_name: str) -> list[str]:
    cleaned = str(raw_name or "").strip().lower()
    parts = [p for p in re.split(r"[-_.\s/()]+", cleaned) if p]
    tokens: list[str] = []
    for part in parts:
        stripped = re.sub(r"\d+$", "", part)
        if stripped:
            tokens.append(stripped)
    return tokens


def infer_bot_gender_and_voice(
    bot_name: str,
    *,
    persona_hint: str = "",
    custom_entry: Any = None,
) -> dict[str, Any]:
    """Resolve gender (male/female) and validated OmniVoice instruct from bot name, persona, or override."""
    raw = str(bot_name or "default").strip()
    norm = raw.lower()
    canonical_core = CORE_BOT_ALIASES.get(norm, norm)

    # 1. Explicit custom_entry from voice-role-map.json (string core role OR dict override)
    if isinstance(custom_entry, str):
        mapped = CORE_BOT_ALIASES.get(custom_entry.strip().lower(), custom_entry.strip().lower())
        if mapped in CORE_BOT_PROFILES:
            prof = CORE_BOT_PROFILES[mapped]
            return {
                "bot_name": raw,
                "matched_core_role": prof["role"],
                "gender": prof["gender"],
                "gender_label_id": prof["gender_label_id"],
                "gender_source": "voice_role_map_core_role",
                "age": prof["age"],
                "pitch": prof["pitch"],
                "whisper": prof["whisper"],
                "voice_instruct": validate_omnivoice_instruct(prof["voice_instruct"]),
            }
        explicit_g = _normalize_gender_token(custom_entry)
        if explicit_g:
            inst = _build_instruct(explicit_g)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": explicit_g,
                "gender_label_id": "laki-laki" if explicit_g == "male" else "perempuan",
                "gender_source": "voice_role_map_gender",
                "age": "young adult",
                "pitch": "low pitch" if explicit_g == "male" else "moderate pitch",
                "whisper": False,
                "voice_instruct": inst,
            }
    elif isinstance(custom_entry, dict):
        mapped_role = str(custom_entry.get("role") or "").strip().lower()
        mapped_role = CORE_BOT_ALIASES.get(mapped_role, mapped_role)
        explicit_g = _normalize_gender_token(custom_entry.get("gender"))
        explicit_age = str(custom_entry.get("age") or "").strip().lower()
        explicit_pitch = str(custom_entry.get("pitch") or "").strip().lower()
        explicit_whisper = bool(custom_entry.get("whisper", False))
        explicit_instruct = str(custom_entry.get("voice_instruct") or "").strip()
        if explicit_instruct:
            validated = validate_omnivoice_instruct(explicit_instruct)
            g = "male" if "male" in validated.split(", ") else "female"
            return {
                "bot_name": raw,
                "matched_core_role": mapped_role if mapped_role in CORE_BOT_PROFILES else None,
                "gender": g,
                "gender_label_id": "laki-laki" if g == "male" else "perempuan",
                "gender_source": "voice_role_map_dict_instruct",
                "age": explicit_age if explicit_age in AGE_TAGS else "young adult",
                "pitch": explicit_pitch if explicit_pitch in PITCH_TAGS else ("low pitch" if g == "male" else "moderate pitch"),
                "whisper": "whisper" in validated.split(", "),
                "voice_instruct": validated,
            }
        if explicit_g:
            age = explicit_age if explicit_age in AGE_TAGS else "young adult"
            pitch = explicit_pitch if explicit_pitch in PITCH_TAGS else ("low pitch" if explicit_g == "male" else "moderate pitch")
            inst = _build_instruct(explicit_g, age=age, pitch=pitch, whisper=explicit_whisper)
            return {
                "bot_name": raw,
                "matched_core_role": mapped_role if mapped_role in CORE_BOT_PROFILES else None,
                "gender": explicit_g,
                "gender_label_id": "laki-laki" if explicit_g == "male" else "perempuan",
                "gender_source": "voice_role_map_dict_override",
                "age": age,
                "pitch": pitch,
                "whisper": explicit_whisper,
                "voice_instruct": inst,
            }
        if mapped_role in CORE_BOT_PROFILES:
            prof = CORE_BOT_PROFILES[mapped_role]
            return {
                "bot_name": raw,
                "matched_core_role": prof["role"],
                "gender": prof["gender"],
                "gender_label_id": prof["gender_label_id"],
                "gender_source": "voice_role_map_dict_role",
                "age": prof["age"],
                "pitch": prof["pitch"],
                "whisper": prof["whisper"],
                "voice_instruct": validate_omnivoice_instruct(prof["voice_instruct"]),
            }

    # 2. Direct match to locked 5 MuZA Core Bots
    if canonical_core in CORE_BOT_PROFILES:
        prof = CORE_BOT_PROFILES[canonical_core]
        return {
            "bot_name": raw,
            "matched_core_role": prof["role"],
            "gender": prof["gender"],
            "gender_label_id": prof["gender_label_id"],
            "gender_source": "core_muza_persona",
            "age": prof["age"],
            "pitch": prof["pitch"],
            "whisper": prof["whisper"],
            "voice_instruct": validate_omnivoice_instruct(prof["voice_instruct"]),
        }

    # 3. Tokenize custom bot name (honorifics -> curated lexicons -> persona_hint -> suffixes)
    tokens = _tokenize_name(raw)
    inferred_age = "young adult"
    for tok in tokens:
        if tok in ELDERLY_HONORIFICS:
            inferred_age = "elderly"
            break
        if tok in MIDDLE_AGED_HONORIFICS:
            inferred_age = "middle-aged"
        elif tok in TEEN_HONORIFICS and inferred_age == "young adult":
            inferred_age = "teenager"

    # 3a. Honorifics
    for tok in tokens:
        if tok in MALE_HONORIFICS:
            inst = _build_instruct("male", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "male",
                "gender_label_id": "laki-laki",
                "gender_source": f"name_honorific:{tok}",
                "age": inferred_age,
                "pitch": "very low pitch" if inferred_age in {"middle-aged", "elderly"} else "low pitch",
                "whisper": False,
                "voice_instruct": inst,
            }
        if tok in FEMALE_HONORIFICS:
            inst = _build_instruct("female", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "female",
                "gender_label_id": "perempuan",
                "gender_source": f"name_honorific:{tok}",
                "age": inferred_age,
                "pitch": "low pitch" if inferred_age in {"middle-aged", "elderly"} else "moderate pitch",
                "whisper": False,
                "voice_instruct": inst,
            }

    # 3b. Curated given-name lexicons
    for tok in tokens:
        if tok in MALE_NAMES:
            inst = _build_instruct("male", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "male",
                "gender_label_id": "laki-laki",
                "gender_source": f"name_lexicon:{tok}",
                "age": inferred_age,
                "pitch": "very low pitch" if inferred_age in {"middle-aged", "elderly"} else "low pitch",
                "whisper": False,
                "voice_instruct": inst,
            }
        if tok in FEMALE_NAMES:
            inst = _build_instruct("female", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "female",
                "gender_label_id": "perempuan",
                "gender_source": f"name_lexicon:{tok}",
                "age": inferred_age,
                "pitch": "low pitch" if inferred_age in {"middle-aged", "elderly"} else "moderate pitch",
                "whisper": False,
                "voice_instruct": inst,
            }

    # 3c. Persona hint keywords
    if persona_hint:
        has_m = bool(_MALE_HINT_RE.search(persona_hint))
        has_f = bool(_FEMALE_HINT_RE.search(persona_hint))
        if has_m and not has_f:
            inst = _build_instruct("male", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "male",
                "gender_label_id": "laki-laki",
                "gender_source": "persona_hint",
                "age": inferred_age,
                "pitch": "low pitch",
                "whisper": False,
                "voice_instruct": inst,
            }
        if has_f and not has_m:
            inst = _build_instruct("female", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "female",
                "gender_label_id": "perempuan",
                "gender_source": "persona_hint",
                "age": inferred_age,
                "pitch": "moderate pitch",
                "whisper": False,
                "voice_instruct": inst,
            }

    # 3d. Morphological suffixes on name tokens (>= 5 chars)
    for tok in tokens:
        if len(tok) < 5:
            continue
        if any(tok.endswith(sfx) for sfx in MALE_SUFFIXES):
            inst = _build_instruct("male", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "male",
                "gender_label_id": "laki-laki",
                "gender_source": f"name_morphology:{tok}",
                "age": inferred_age,
                "pitch": "low pitch",
                "whisper": False,
                "voice_instruct": inst,
            }
        if any(tok.endswith(sfx) for sfx in FEMALE_SUFFIXES):
            inst = _build_instruct("female", age=inferred_age)
            return {
                "bot_name": raw,
                "matched_core_role": None,
                "gender": "female",
                "gender_label_id": "perempuan",
                "gender_source": f"name_morphology:{tok}",
                "age": inferred_age,
                "pitch": "moderate pitch",
                "whisper": False,
                "voice_instruct": inst,
            }

    # 3e. Safe neutral fallback (valid OmniVoice instruct, never 'adult')
    return {
        "bot_name": raw,
        "matched_core_role": None,
        "gender": "female",
        "gender_label_id": "perempuan",
        "gender_source": "neutral_default_fallback",
        "age": "young adult",
        "pitch": "moderate pitch",
        "whisper": False,
        "voice_instruct": validate_omnivoice_instruct("female, young adult, moderate pitch"),
    }


# ---------------------------------------------------------------------------
# 3. Opt-In Local WAV Acoustic Analyzer & 7-State Emotion Classifier
# ---------------------------------------------------------------------------

def analyze_wav_acoustics(wav_path: Path | str, *, consent_granted: bool = False) -> dict[str, Any]:
    """Opt-in on-device PCM WAV acoustic prosody analyzer (0 cloud calls, 0 ML weights).

    Strictly enforces explicit user consent (mirroring Agnentic-Voice-AI-SDK's
    emotionConsentRationale gate) before reading a single audio frame.
    """
    if not consent_granted:
        return {
            "analyzed": False,
            "consent_granted": False,
            "consent_required": True,
            "acoustic_emotion_hint": None,
            "detail": "Analisis emosi akustik dinonaktifkan sampai pengguna memberi izin eksplisit (--consent-emotion).",
        }

    path = Path(wav_path)
    if not path.is_file():
        raise FileNotFoundError(f"Audio sample WAV tidak ditemukan: {path}")

    with wave.open(str(path), "rb") as wf:
        nchannels = wf.getnchannels()
        sampwidth = wf.getsampwidth()
        framerate = wf.getframerate()
        nframes = wf.getnframes()
        if sampwidth not in (1, 2, 4) or framerate <= 0 or nchannels <= 0:
            raise ValueError(f"Format PCM WAV tidak didukung (width={sampwidth}, sr={framerate}, ch={nchannels}).")
        max_frames = min(nframes, framerate * 15)  # Cap at 15 s for 0-lag low-RAM safety
        raw = wf.readframes(max_frames)

    if not raw:
        return {
            "analyzed": True,
            "consent_granted": True,
            "consent_required": False,
            "duration_sec": 0.0,
            "rms_norm": 0.0,
            "rms_db": -96.0,
            "voiced_ratio": 0.0,
            "pause_ratio": 1.0,
            "zcr": 0.0,
            "acoustic_emotion_hint": "NEUTRAL",
            "detail": "Audio kosong; kembali ke NEUTRAL.",
        }

    total_samples = len(raw) // sampwidth
    if sampwidth == 1:
        unpacked = struct.unpack(f"<{total_samples}B", raw)
        mono_scale = 128.0
        samples = [((unpacked[i] - 128.0) / mono_scale) for i in range(0, total_samples, nchannels)]
    elif sampwidth == 2:
        unpacked = struct.unpack(f"<{total_samples}h", raw)
        mono_scale = 32768.0
        samples = [(unpacked[i] / mono_scale) for i in range(0, total_samples, nchannels)]
    else:
        unpacked = struct.unpack(f"<{total_samples}i", raw)
        mono_scale = 2147483648.0
        samples = [(unpacked[i] / mono_scale) for i in range(0, total_samples, nchannels)]

    n = len(samples)
    duration_sec = round(n / float(framerate), 3)
    mean_sq = sum(s * s for s in samples) / max(n, 1)
    rms_norm = math.sqrt(mean_sq)
    rms_db = round(20.0 * math.log10(max(rms_norm, 1e-6)), 2)

    # 20 ms energy windows for voiced vs pause ratio
    win_len = max(1, int(framerate * 0.02))
    voiced_wins = 0
    total_wins = 0
    for start in range(0, n, win_len):
        chunk = samples[start : start + win_len]
        if not chunk:
            continue
        total_wins += 1
        w_rms = math.sqrt(sum(x * x for x in chunk) / len(chunk))
        if w_rms >= 0.015:
            voiced_wins += 1
    voiced_ratio = round(voiced_wins / max(total_wins, 1), 3)
    pause_ratio = round(1.0 - voiced_ratio, 3)

    crossings = 0
    for idx in range(1, n):
        if (samples[idx - 1] >= 0.0) != (samples[idx] >= 0.0):
            crossings += 1
    zcr = round(crossings / max(n - 1, 1), 4)

    if rms_db >= -15.0 and voiced_ratio >= 0.65:
        hint = "EXCITED" if zcr >= 0.08 else "SERIOUS_FOCUSED"
    elif rms_db <= -30.0 and pause_ratio >= 0.45:
        hint = "TIRED"
    elif rms_db <= -24.0 and pause_ratio >= 0.35:
        hint = "SAD_EMPATHETIC"
    elif 0.30 <= voiced_ratio <= 0.70 and -26.0 < rms_db < -15.0:
        hint = "CALM_REASSURING"
    else:
        hint = "NEUTRAL"

    return {
        "analyzed": True,
        "consent_granted": True,
        "consent_required": False,
        "duration_sec": duration_sec,
        "rms_norm": round(rms_norm, 5),
        "rms_db": rms_db,
        "voiced_ratio": voiced_ratio,
        "pause_ratio": pause_ratio,
        "zcr": zcr,
        "acoustic_emotion_hint": hint,
        "detail": "Analisis akustik lokal selesai tanpa pengiriman audio ke cloud.",
    }


_SERIOUS_RE = re.compile(
    r"\b(?:darurat|urgent|kritis|error\s+parah|server\s+down|sistem\s+down|bug\s+kritis|"
    r"data\s+hilang|kehilangan\s+data|kebocoran|security\s+incident|deadline\s+mepet|"
    r"produksi\s+rusak|production\s+down|emergency|critical\s+bug)\b",
    re.I,
)
_TIRED_RE = re.compile(
    r"\b(?:capek|cape|lelah|ngantuk|mengantuk|burnout|begadang|pusing\s+banget|"
    r"energi\s+habis|exhausted|sleepy|drained|burnt\s+out)\b",
    re.I,
)
_SAD_EMPATHETIC_RE = re.compile(
    r"(?<!uji\s)(?<!test\s)\b(?:sedih|gagal|ditolak|bingung\s+banget|stres|stress|"
    r"cemas|khawatir|takut|kecewa|mentok|buntu|nangis|menangis|overwhelmed|"
    r"frustrated|frustrasi|patah\s+semangat|kewalahan)\b(?!\s+test)",
    re.I,
)
_EXCITED_RE = re.compile(
    r"\b(?:berhasil|tembus|hore|keren\s+banget|gila\s+keren|akhirnya\s+jalan|"
    r"lulus|acc\s+dosen|di-acc|diterima|juara|awesome|amazing|lets\s+go|let's\s+go|yeay|mantul)\b",
    re.I,
)
_HAPPY_RE = re.compile(
    r"\b(?:makasih|terima\s+kasih|thanks|thank\s+you|senang|mantap|asik|bagus|"
    r"alhamdulillah|syukurlah|oke\s+siap|suka\s+banget|terbantu|hebat)\b",
    re.I,
)
_CALM_RE = re.compile(
    r"\b(?:pelan-pelan|perlahan|santai|jelasin\s+pelan|tenang|langkah\s+demi\s+langkah|step\s+by\s+step)\b",
    re.I,
)


def _classify_text_emotion(text: str) -> tuple[str | None, list[str]]:
    clean = str(text or "").strip()
    if not clean:
        return None, []
    cues: list[str] = []
    if _SERIOUS_RE.search(clean):
        cues.append("serious_incident_keyword")
        return "SERIOUS_FOCUSED", cues
    if _TIRED_RE.search(clean):
        cues.append("fatigue_keyword")
        return "TIRED", cues
    if _SAD_EMPATHETIC_RE.search(clean):
        cues.append("empathetic_distress_keyword")
        return "SAD_EMPATHETIC", cues
    if _EXCITED_RE.search(clean):
        cues.append("celebration_excitement_keyword")
        return "EXCITED", cues
    if _HAPPY_RE.search(clean):
        cues.append("warm_positive_keyword")
        if clean.count("!") >= 2:
            cues.append("high_exclamation_energy")
            return "EXCITED", cues
        return "HAPPY", cues
    if _CALM_RE.search(clean):
        cues.append("calm_pacing_keyword")
        return "CALM_REASSURING", cues
    return None, cues


def detect_turn_emotion(
    utterance: str = "",
    reply_text: str = "",
    *,
    state: str = "normal",
    explicit_emotion: str | None = None,
    acoustics: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify the 7-state conversational emotion from explicit flag, voice state, text, and opt-in acoustics."""
    if explicit_emotion:
        norm_e = str(explicit_emotion).strip().upper()
        if norm_e not in EMOTIONS:
            raise ValueError(f"Unsupported emotion '{explicit_emotion}'. Expected one of: {', '.join(EMOTIONS)}")
        return {
            "emotion": norm_e,
            "source": "explicit_override",
            "confidence": 1.0,
            "cues": [f"explicit:{norm_e}"],
            "acoustic_used": False,
        }

    # Voice state 'incident' always locks SERIOUS_FOCUSED for operational discipline
    if state == "incident":
        return {
            "emotion": "SERIOUS_FOCUSED",
            "source": "voice_state_incident",
            "confidence": 0.95,
            "cues": ["state:incident"],
            "acoustic_used": False,
        }

    utt_emotion, utt_cues = _classify_text_emotion(utterance)
    if utt_emotion is not None:
        return {
            "emotion": utt_emotion,
            "source": "utterance_text",
            "confidence": 0.88,
            "cues": utt_cues,
            "acoustic_used": False,
        }

    if state == "tired":
        return {
            "emotion": "TIRED",
            "source": "voice_state_tired",
            "confidence": 0.9,
            "cues": ["state:tired"],
            "acoustic_used": False,
        }
    if state == "calm":
        return {
            "emotion": "CALM_REASSURING",
            "source": "voice_state_calm",
            "confidence": 0.85,
            "cues": ["state:calm"],
            "acoustic_used": False,
        }

    if isinstance(acoustics, dict) and acoustics.get("analyzed") and acoustics.get("acoustic_emotion_hint"):
        hint = str(acoustics["acoustic_emotion_hint"]).upper()
        if hint in EMOTIONS and hint != "NEUTRAL":
            return {
                "emotion": hint,
                "source": "on_device_acoustics_opt_in",
                "confidence": 0.78,
                "cues": [f"rms_db:{acoustics.get('rms_db')}", f"pause_ratio:{acoustics.get('pause_ratio')}"],
                "acoustic_used": True,
            }

    rep_emotion, rep_cues = _classify_text_emotion(reply_text)
    if rep_emotion is not None:
        return {
            "emotion": rep_emotion,
            "source": "reply_context",
            "confidence": 0.72,
            "cues": rep_cues,
            "acoustic_used": False,
        }

    return {
        "emotion": "NEUTRAL",
        "source": "default_neutral",
        "confidence": 0.65,
        "cues": [],
        "acoustic_used": bool(isinstance(acoustics, dict) and acoustics.get("analyzed")),
    }


# ---------------------------------------------------------------------------
# 4. Dessa-Inspired Human Cadence Composer & Work-Grounded Guardrail
# ---------------------------------------------------------------------------

def sanitize_and_canonicalize_nonverbal_tags(text: str, *, allow_nonverbal: bool = True) -> str:
    """Keep OmniVoice's 13 native non-verbal tags, canonicalize aliases, strip unknown stage tags."""
    def _replace(match: re.Match[str]) -> str:
        raw_inner = match.group(1).strip()
        low = raw_inner.lower()
        canonical = low if low in OMNIVOICE_NONVERBAL_TAGS else _NONVERBAL_ALIASES.get(low)
        if canonical is None:
            return ""
        if not allow_nonverbal:
            if canonical == "laughter" or canonical.startswith("surprise-"):
                return ""
        return f"[{canonical}]"

    cleaned = _BRACKET_TAG_RE.sub(_replace, str(text or ""))
    return re.sub(r"\s+", " ", cleaned).strip()


_WORK_TONE_HINTS: dict[str, str] = {
    "NEUTRAL": "Bicara natural, jelas, dan langsung pada inti pekerjaan sesuai peran bot.",
    "HAPPY": "Sambut singkat dengan hangat (maks. 1 kalimat), lalu segera lanjutkan eksekusi tugas secara rapi.",
    "EXCITED": "Ikut rayakan sejenak secara natural (maks. 1 kalimat), lalu arahkan ke langkah kerja berikutnya yang konkret.",
    "SAD_EMPATHETIC": "Validasi perasaan pengguna secara hangat dan singkat (maks. 1 kalimat), lalu langsung bantu memecahkan pekerjaan tahap demi tahap.",
    "CALM_REASSURING": "Gunakan ritme tenang dan jelas dengan jeda napas natural, tetap menjaga ketepatan teknis dan alur kerja.",
    "SERIOUS_FOCUSED": "Tanpa basa-basi atau tawa; langsung tenang, tegas, dan fokus penuh pada pemecahan masalah kritis.",
    "TIRED": "Gunakan nada lembut dan kalimat ringkas agar tidak melelahkan pengguna, sambil tetap menyelesaikan inti pekerjaan.",
}


def build_work_grounded_directive(role: str, gender: str, emotion: str) -> dict[str, Any]:
    """Structured discipline contract ensuring bots feel human while staying 100% anchored on their job."""
    emo = emotion if emotion in EMOTIONS else "NEUTRAL"
    gender_label = "laki-laki" if gender == "male" else "perempuan"
    return {
        "role": role,
        "gender": gender,
        "gender_label_id": gender_label,
        "emotion": emo,
        "work_focus_locked": True,
        "max_empathy_opening_sentences": 0 if emo in {"NEUTRAL", "SERIOUS_FOCUSED"} else 1,
        "task_drift_allowed": False,
        "allow_laughter_tag": emo in {"HAPPY", "EXCITED"},
        "allow_sigh_tag": emo in {"SAD_EMPATHETIC", "TIRED"},
        "system_hint_id": (
            f"Persona {role} ({gender_label}) · Emosi {emo}: {_WORK_TONE_HINTS[emo]} "
            "Beri maksimal 1 kalimat pembuka manusiawi sesuai emosi pengguna, lalu langsung eksekusi inti pekerjaan secara tajam, akurat, dan sesuai peran tanpa bertele-tele."
        ),
    }


_HUMAN_OPENERS: dict[str, dict[str, str]] = {
    "yukino": {
        "HAPPY": "Senang dengarnya.",
        "EXCITED": "Wah, bagus sekali hasilnya.",
        "SAD_EMPATHETIC": "[sigh] Tenang ya, kita rapikan pelan-pelan.",
        "CALM_REASSURING": "Kita jalan pelan-pelan saja ya.",
        "TIRED": "[sigh] Istirahat sebentar juga tidak apa-apa, ini aku ringkaskan intinya.",
    },
    "shizuka": {
        "HAPPY": "Syukurlah, progresmu bagus sekali.",
        "EXCITED": "Wah, kabar baik sekali ini! [laughter]",
        "SAD_EMPATHETIC": "[sigh] Tidak apa-apa, kita urai satu per satu ya.",
        "CALM_REASSURING": "Pelan-pelan saja, kita pastikan konsepnya benar-benar paham.",
        "TIRED": "[sigh] Kamu sudah bekerja keras, aku buat ringkas supaya ringan diikuti.",
    },
    "val": {
        "HAPPY": "Hasil yang rapi dan terukur.",
        "EXCITED": "Pencapaian yang sangat solid.",
        "SAD_EMPATHETIC": "Tenang, mari kita periksa sumber dan buktinya secara bertahap.",
        "CALM_REASSURING": "Mari kita telusuri poin utamanya dengan tenang dan runtut.",
        "TIRED": "Baik, saya sampaikan intinya saja yang paling terverifikasi.",
    },
    "kiki-chii": {
        "HAPPY": "Asik, arahnya makin kebayang! [laughter]",
        "EXCITED": "[surprise-oh] Wah, keren banget! [laughter]",
        "SAD_EMPATHETIC": "[sigh] Wajar kok kalau lagi buntu, yuk kita bongkar pelan-pelan.",
        "CALM_REASSURING": "Santai aja, kita susun visual dan ceritanya satu langkah dulu.",
        "TIRED": "[sigh] Oke, kita ambil poin kreatif paling ringan dulu ya.",
    },
    "shikaku": {
        "HAPPY": "Mantap, arahnya sudah tepat.",
        "EXCITED": "Bagus, target teknis tercapai.",
        "SAD_EMPATHETIC": "Tenang, kita bereskan masalahnya satu per satu.",
        "CALM_REASSURING": "Kita bedah arsitekturnya pelan dan terstruktur.",
        "TIRED": "Singkat saja supaya hemat tenaga, ini langkah intinya.",
    },
    "neutral_male": {
        "HAPPY": "Sip, kabar bagus.",
        "EXCITED": "Mantap, berhasil juga akhirnya!",
        "SAD_EMPATHETIC": "Tenang, kita selesaikan pelan-pelan satu per satu.",
        "CALM_REASSURING": "Santai saja, kita ikuti langkahnya secara runtut.",
        "TIRED": "Tenang, aku buat singkat dan jelas biar tidak makin capek.",
    },
    "neutral_female": {
        "HAPPY": "Senang mendengarnya!",
        "EXCITED": "[surprise-oh] Wah, keren sekali hasilnya! [laughter]",
        "SAD_EMPATHETIC": "[sigh] Tidak apa-apa, kita bereskan pelan-pelan ya.",
        "CALM_REASSURING": "Pelan-pelan saja ya, kita jalani satu tahap dulu.",
        "TIRED": "[sigh] Aku ringkas poin paling pentingnya saja ya supaya lebih ringan.",
    },
}

_ALREADY_CONVERSATIONAL_RE = re.compile(
    r"^(?:\[(?:laughter|sigh|surprise-[a-z]+|confirmation-en|dissatisfaction-hnn)\]|"
    r"(?:halo|hai|wah|tenang|mantap|bagus|syukurlah|tidak\s+apa-apa|santai|oke|baik|hmm|asik|senang)\b)",
    re.I,
)
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+")
_CLAUSE_SPLIT_RE = re.compile(r"(?<=[,;—:])\s+|\s+(?=(?:tapi|tetapi|namun|nah|jadi|soalnya)\b)", re.I)


def _modulate_voice_for_emotion(base_voice_instruct: str, emotion: str, *, is_opener: bool) -> str:
    """Apply subtle valid OmniVoice instruct shift (never changing gender or breaking validation)."""
    items = [x.strip().lower() for x in base_voice_instruct.split(",") if x.strip()]
    gender = next((x for x in items if x in GENDER_TAGS), "female")
    age = next((x for x in items if x in AGE_TAGS), "young adult")
    pitch = next((x for x in items if x in PITCH_TAGS), "low pitch" if gender == "male" else "moderate pitch")
    whisper = "whisper" in items

    if is_opener and emotion in {"SAD_EMPATHETIC", "TIRED"}:
        if gender == "female" and pitch in {"high pitch", "moderate pitch"}:
            pitch = "low pitch"
        if gender == "female" and age == "young adult" and emotion == "TIRED":
            whisper = True
    elif emotion == "SERIOUS_FOCUSED":
        whisper = False
    elif is_opener and emotion == "EXCITED":
        whisper = False
        if gender == "female" and pitch == "moderate pitch":
            pitch = "high pitch"

    return validate_omnivoice_instruct(_build_instruct(gender, age=age, pitch=pitch, whisper=whisper))


def _split_clause_beats(sentence: str) -> list[str]:
    clean = re.sub(r"\s+", " ", sentence).strip()
    if len(clean) < 42:
        return [clean] if clean else []
    raw_clauses = [c.strip() for c in _CLAUSE_SPLIT_RE.split(clean) if c.strip()]
    if len(raw_clauses) <= 1:
        return [clean]
    merged: list[str] = []
    for clause in raw_clauses:
        if merged and (len(merged[-1]) < 18 or len(clause) < 16):
            merged[-1] = f"{merged[-1]} {clause}"
        else:
            merged.append(clause)
    return merged


def compose_human_cadence(
    spoken_text: str,
    *,
    role: str,
    gender: str,
    base_voice_instruct: str,
    base_speed: float,
    base_pause_ms: int,
    emotion: str = "NEUTRAL",
    humanize: bool = True,
) -> dict[str, Any]:
    """Compose variable Dessa-like clause micro-pauses, native non-verbal cues, and work-anchored speed."""
    emo = emotion if emotion in EMOTIONS else "NEUTRAL"
    allow_nv = emo != "SERIOUS_FOCUSED"
    cleaned_body = sanitize_and_canonicalize_nonverbal_tags(spoken_text, allow_nonverbal=allow_nv)
    validated_base = validate_omnivoice_instruct(base_voice_instruct)

    # Calculate rhythm constants with strict invariant: comma_pause_ms < sentence_pause_ms <= reflective_pause_ms
    if emo in {"SAD_EMPATHETIC", "TIRED", "CALM_REASSURING"}:
        comma_pause_ms = max(165, min(230, int(round(base_pause_ms * 0.52))))
        sentence_pause_ms = max(comma_pause_ms + 130, min(460, int(round(base_pause_ms * 1.12))))
        reflective_pause_ms = max(sentence_pause_ms + 70, min(580, int(round(base_pause_ms * 1.38))))
        opener_speed = round(max(0.84, base_speed * 0.94), 3)
    elif emo == "EXCITED":
        comma_pause_ms = max(145, min(200, int(round(base_pause_ms * 0.45))))
        sentence_pause_ms = max(comma_pause_ms + 110, min(390, int(round(base_pause_ms * 0.92))))
        reflective_pause_ms = max(sentence_pause_ms + 40, min(460, int(round(base_pause_ms * 1.10))))
        opener_speed = round(min(1.06, base_speed * 1.04), 3)
    elif emo == "SERIOUS_FOCUSED":
        comma_pause_ms = max(140, min(190, int(round(base_pause_ms * 0.44))))
        sentence_pause_ms = max(comma_pause_ms + 100, min(360, int(round(base_pause_ms * 0.88))))
        reflective_pause_ms = sentence_pause_ms
        opener_speed = round(min(1.02, base_speed * 1.01), 3)
    else:
        comma_pause_ms = max(155, min(220, int(round(base_pause_ms * 0.48))))
        sentence_pause_ms = max(comma_pause_ms + 120, min(430, int(round(base_pause_ms))))
        reflective_pause_ms = max(sentence_pause_ms + 60, min(520, int(round(base_pause_ms * 1.24))))
        opener_speed = round(base_speed, 3)

    opener_text = ""
    if humanize and emo not in {"NEUTRAL", "SERIOUS_FOCUSED"} and cleaned_body:
        if not _ALREADY_CONVERSATIONAL_RE.match(cleaned_body):
            bucket = role if role in _HUMAN_OPENERS else ("neutral_male" if gender == "male" else "neutral_female")
            candidate = _HUMAN_OPENERS.get(bucket, {}).get(emo, "")
            opener_text = sanitize_and_canonicalize_nonverbal_tags(candidate, allow_nonverbal=allow_nv)

    sentences = [s.strip() for s in _SENTENCE_SPLIT_RE.split(cleaned_body) if s.strip()]
    merged_sentences: list[str] = []
    for part in sentences:
        if merged_sentences and len(merged_sentences[-1]) < 12:
            merged_sentences[-1] = f"{merged_sentences[-1]} {part}"
        else:
            merged_sentences.append(part)

    segments: list[dict[str, Any]] = []
    if opener_text:
        segments.append(
            {
                "text": opener_text,
                "kind": "opener",
                "pause_after_ms": reflective_pause_ms if merged_sentences else 0,
                "speed": opener_speed,
                "voice": "instruct:" + _modulate_voice_for_emotion(validated_base, emo, is_opener=True),
            }
        )

    for s_idx, sent in enumerate(merged_sentences):
        clauses = _split_clause_beats(sent) if humanize else [sent]
        is_last_sentence = s_idx + 1 == len(merged_sentences)
        for c_idx, clause in enumerate(clauses):
            is_last_clause_in_sent = c_idx + 1 == len(clauses)
            if is_last_sentence and is_last_clause_in_sent:
                pause_ms = 0
                kind = "sentence"
            elif is_last_clause_in_sent:
                pause_ms = sentence_pause_ms
                kind = "sentence"
            else:
                pause_ms = comma_pause_ms
                kind = "clause"
            # Core work explanation clauses stay anchored at crisp base_speed
            segments.append(
                {
                    "text": clause,
                    "kind": kind,
                    "pause_after_ms": pause_ms,
                    "speed": round(base_speed, 3),
                    "voice": "instruct:" + validated_base,
                }
            )

    composed_spoken = " ".join(seg["text"] for seg in segments).strip()
    return {
        "emotion": emo,
        "humanize_enabled": bool(humanize),
        "opener_injected": bool(opener_text),
        "opener_text": opener_text,
        "spoken_text": composed_spoken,
        "comma_pause_ms": comma_pause_ms,
        "sentence_pause_ms": sentence_pause_ms,
        "reflective_pause_ms": reflective_pause_ms,
        "segment_count": len(segments),
        "segments": segments,
    }


# ---------------------------------------------------------------------------
# 5. Local Indonesian & International Voice Transcript PII Redactor
# ---------------------------------------------------------------------------

_SECRET_TOKEN_RE = re.compile(
    r"(?<![\w-])(?:sk-[a-zA-Z0-9_-]{16,}|gh[pousr]_[a-zA-Z0-9]{20,}|"
    r"github_pat_[a-zA-Z0-9_]{20,}|AIza[a-zA-Z0-9_-]{28,})"
)
_EMAIL_RE = re.compile(r"\b[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}\b")
_CARD_GROUPED_RE = re.compile(r"(?<!\d)(?:\d{4}[-\s]){3}\d{4}(?!\d)")
_NIK_ID_RE = re.compile(r"(?<!\d)\d{16}(?!\d)")
_PHONE_ID_RE = re.compile(r"(?<!\d)(?:\+62|62|0)[\s-]?8\d{1,3}[\s-]?\d{3,4}[\s-]?\d{3,5}(?!\d)")


def _passes_luhn(digits: str) -> bool:
    if not digits.isdigit() or not (13 <= len(digits) <= 19):
        return False
    total = 0
    for idx, ch in enumerate(reversed(digits)):
        d = int(ch)
        if idx % 2 == 1:
            d *= 2
            if d > 9:
                d -= 9
        total += d
    return total % 10 == 0


def redact_voice_pii(text: str) -> dict[str, Any]:
    """Redact sensitive PII from voice transcripts locally before any external LLM send."""
    working = str(text or "")
    counts: dict[str, int] = {}

    def _sub(pattern: re.Pattern[str], label: str, category: str) -> None:
        nonlocal working
        working, n = pattern.subn(label, working)
        if n:
            counts[category] = counts.get(category, 0) + n

    _sub(_SECRET_TOKEN_RE, "[REDACTED_TOKEN]", "token")
    _sub(_EMAIL_RE, "[REDACTED_EMAIL]", "email")

    # Grouped 16-digit payment cards first
    def _card_repl(m: re.Match[str]) -> str:
        digits = re.sub(r"\D", "", m.group(0))
        if _passes_luhn(digits):
            counts["card"] = counts.get("card", 0) + 1
            return "[REDACTED_CARD]"
        return m.group(0)

    working = _CARD_GROUPED_RE.sub(_card_repl, working)

    # Bare 16-digit numbers: Visa (4)/Mastercard (51-55)/Discover (6011/65) Luhn-valid -> REDACTED_CARD;
    # otherwise (including Indonesian province-coded NIKs like 31-36...) -> REDACTED_NIK
    def _sixteen_repl(m: re.Match[str]) -> str:
        digits = m.group(0)
        is_card_iin = (
            digits.startswith("4")
            or digits[:2] in {"51", "52", "53", "54", "55"}
            or digits.startswith("6011")
            or digits.startswith("65")
        )
        prefix_ctx = working[max(0, m.start() - 12) : m.start()].lower()
        if is_card_iin and _passes_luhn(digits) and "nik" not in prefix_ctx:
            counts["card"] = counts.get("card", 0) + 1
            return "[REDACTED_CARD]"
        counts["nik"] = counts.get("nik", 0) + 1
        return "[REDACTED_NIK]"

    working = _NIK_ID_RE.sub(_sixteen_repl, working)
    _sub(_PHONE_ID_RE, "[REDACTED_PHONE]", "phone")

    return {
        "original_length": len(str(text or "")),
        "redacted_text": working,
        "redactions_count": sum(counts.values()),
        "categories_redacted": sorted(counts.keys()),
        "category_counts": counts,
    }
