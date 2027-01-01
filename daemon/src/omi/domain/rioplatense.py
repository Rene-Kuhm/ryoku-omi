"""Rioplatense Spanish NLU normalization, phonetic ASR repair, and hotwords loader."""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_DEFAULT_KB_PATH = Path(__file__).resolve().parent.parent / "data" / "rioplatense_kb.json"


def default_custom_kb_path() -> Path:
    cfg_home = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(cfg_home) / "ryoku-omi" / "rioplatense_custom.json"


@dataclass(slots=True)
class RioplatenseKB:
    whisper_hotwords: list[str] = field(default_factory=list)
    asr_phonetic_fixes: dict[str, str] = field(default_factory=dict)
    filler_vocatives: list[str] = field(default_factory=list)
    voseo_verb_map: dict[str, str] = field(default_factory=dict)
    idiom_replacements: dict[str, str] = field(default_factory=dict)
    web_shortcuts: dict[str, tuple[str, str]] = field(default_factory=dict)
    llm_glossary: list[str] = field(default_factory=list)

    def hotwords_string(self) -> str:
        return ", ".join(self.whisper_hotwords)

    def glossary_prompt(self) -> str:
        return " | ".join(self.llm_glossary)


def _merge_dict(base: dict, extra: object) -> dict:
    if isinstance(extra, dict):
        merged = dict(base)
        merged.update(extra)
        return merged
    return dict(base)


@lru_cache(maxsize=4)
def load_rioplatense_kb(custom_path: Path | None = None) -> RioplatenseKB:
    raw = json.loads(_DEFAULT_KB_PATH.read_text(encoding="utf-8"))
    extra_file = custom_path or default_custom_kb_path()
    if extra_file.is_file():
        try:
            extra = json.loads(extra_file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            extra = {}
        if isinstance(extra, dict):
            for list_key in ("whisper_hotwords", "filler_vocatives", "llm_glossary"):
                if isinstance(extra.get(list_key), list):
                    raw[list_key] = list(dict.fromkeys([*raw.get(list_key, []), *extra[list_key]]))
            for dict_key in (
                "asr_phonetic_fixes",
                "voseo_verb_map",
                "idiom_replacements",
                "web_shortcuts",
            ):
                raw[dict_key] = _merge_dict(raw.get(dict_key, {}), extra.get(dict_key))

    shortcuts: dict[str, tuple[str, str]] = {}
    for k, v in (raw.get("web_shortcuts") or {}).items():
        if isinstance(v, list) and len(v) == 2:
            shortcuts[str(k)] = (str(v[0]), str(v[1]))

    return RioplatenseKB(
        whisper_hotwords=[str(x) for x in raw.get("whisper_hotwords", [])],
        asr_phonetic_fixes={str(k): str(v) for k, v in (raw.get("asr_phonetic_fixes") or {}).items()},
        filler_vocatives=[str(x) for x in raw.get("filler_vocatives", [])],
        voseo_verb_map={str(k): str(v) for k, v in (raw.get("voseo_verb_map") or {}).items()},
        idiom_replacements={str(k): str(v) for k, v in (raw.get("idiom_replacements") or {}).items()},
        web_shortcuts=shortcuts,
        llm_glossary=[str(x) for x in raw.get("llm_glossary", [])],
    )


def strip_accents_lower(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    without_accents = "".join(ch for ch in decomposed if unicodedata.category(ch) != "Mn")
    cleaned = re.sub(r"[^\w\s%]", " ", without_accents)
    return re.sub(r"\s+", " ", cleaned).strip()


def _replace_phrases(text: str, mapping: dict[str, str]) -> str:
    # Apply longest phrases first so multi-word fixes win over single-word ones.
    for src in sorted(mapping.keys(), key=len, reverse=True):
        dst = mapping[src]
        pattern = r"\b" + re.escape(src) + r"\b"
        text = re.sub(pattern, dst, text)
    return re.sub(r"\s+", " ", text).strip()


def repair_asr_rioplatense(text: str, kb: RioplatenseKB | None = None) -> str:
    """Repair common Rioplatense ASR phonetic confusions while keeping natural Spanish text."""
    if not text or not text.strip():
        return ""
    active_kb = kb or load_rioplatense_kb()
    out = text.strip()
    for src in sorted(active_kb.asr_phonetic_fixes.keys(), key=len, reverse=True):
        dst = active_kb.asr_phonetic_fixes[src]
        out = re.sub(r"\b" + re.escape(src) + r"\b", dst, out, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", out).strip()


def canonicalize_rioplatense(text: str, kb: RioplatenseKB | None = None) -> str:
    """Normalize Rioplatense speech (phonetic fixes, idioms, fillers, voseo) for intent matching."""
    active_kb = kb or load_rioplatense_kb()
    norm = strip_accents_lower(text)
    if not norm:
        return ""

    # 1. Phonetic ASR repairs (e.g. "show2" -> "youtube", "que dia soy" -> "que dia es hoy")
    norm = _replace_phrases(norm, active_kb.asr_phonetic_fixes)

    # 2. Idiom / lunfardo replacements (e.g. "la compu" -> "la pc", "el verde" -> "el dolar")
    norm = _replace_phrases(norm, active_kb.idiom_replacements)

    # 3. Strip leading/trailing Rioplatense filler vocatives iteratively ("ok che dale ...")
    sorted_fillers = sorted(active_kb.filler_vocatives, key=len, reverse=True)
    changed = True
    while changed and norm:
        changed = False
        for filler in sorted_fillers:
            updated = re.sub(r"^" + re.escape(filler) + r"\b\s*", "", norm)
            updated = re.sub(r"\s*\b" + re.escape(filler) + r"$", "", updated)
            if updated != norm:
                norm = updated.strip()
                changed = True

    # 4. Normalize Rioplatense voseo verbs + enclitic pronouns ("abrime" -> "abre", "buscame" -> "busca")
    words = norm.split()
    mapped = [active_kb.voseo_verb_map.get(w, w) for w in words]
    return " ".join(mapped).strip()
