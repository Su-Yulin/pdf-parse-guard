"""Hierarchical, data-driven material taxonomy (genres) with parent-child inheritance."""
from __future__ import annotations

from typing import Any


def validate_taxonomy(genres_cfg: dict[str, Any]) -> None:
    """Validate genre definitions for unknown parents and circular `extends` chains."""
    if not genres_cfg:
        return
    for name, spec in genres_cfg.items():
        if not isinstance(spec, dict):
            raise ValueError(f"Genre definition for '{name}' must be a table/dict.")
        parent = spec.get("extends")
        if parent is None:
            continue
        parent_s = str(parent).strip()
        if not parent_s:
            continue
        if parent_s == name:
            raise ValueError(f"Circular genre inheritance detected: '{name}' extends itself.")
        if parent_s not in genres_cfg:
            raise ValueError(f"Genre '{name}' extends unknown parent genre '{parent_s}'.")

    # Cycle detection across full chains
    for name in genres_cfg:
        seen: list[str] = []
        cur: str | None = name
        while cur is not None:
            if cur in seen:
                chain = " -> ".join(seen + [cur])
                raise ValueError(f"Circular genre inheritance detected: {chain}")
            seen.append(cur)
            spec = genres_cfg.get(cur) or {}
            parent = spec.get("extends")
            cur = str(parent).strip() if parent else None


def genre_lineage(genres_cfg: dict[str, Any], genre: str) -> list[str]:
    """Return inheritance lineage from root ancestor to leaf: [root, ..., parent, genre].

    If `genre` is not registered in `genres_cfg`, returns [genre].
    """
    if not genre:
        return []
    if genre not in genres_cfg:
        return [genre]
    chain: list[str] = []
    seen: set[str] = set()
    cur: str | None = genre
    while cur is not None and cur not in seen:
        seen.add(cur)
        chain.append(cur)
        spec = genres_cfg.get(cur) or {}
        parent = spec.get("extends")
        cur = str(parent).strip() if parent and str(parent).strip() in genres_cfg else None
    chain.reverse()
    return chain


def genre_depth(genres_cfg: dict[str, Any], genre: str) -> int:
    """Return 0 for root genres, 1 for direct children, etc."""
    return max(0, len(genre_lineage(genres_cfg, genre)) - 1)


def resolve_genre_spec(genres_cfg: dict[str, Any], genre: str) -> dict[str, Any]:
    """Merge genre metadata from root ancestor to leaf child."""
    merged: dict[str, Any] = {}
    for g in genre_lineage(genres_cfg, genre):
        spec = genres_cfg.get(g)
        if not isinstance(spec, dict):
            continue
        for k, v in spec.items():
            if k == "extends":
                merged["extends"] = v
            elif k == "filename_keywords":
                # Child overrides or extends? Keep child keywords if explicitly set,
                # so split children do not accidentally shadow parent with broader words.
                merged[k] = list(v) if isinstance(v, (list, tuple)) else []
            elif k == "langs":
                merged[k] = list(v) if isinstance(v, (list, tuple)) else []
            elif k == "sampling_priority":
                merged[k] = list(v) if isinstance(v, (list, tuple)) else []
            else:
                merged[k] = v
    return merged


def resolve_inherited_section(
    section_map: dict[str, Any],
    genres_cfg: dict[str, Any],
    genre: str,
    fallback: str = "stem_textbook",
) -> dict[str, Any]:
    """Merge per-genre dicts along the inheritance lineage (root -> leaf).

    Falls back to `section_map[fallback]` if no lineage member is present in `section_map`.
    """
    if not isinstance(section_map, dict):
        return {}
    lineage = genre_lineage(genres_cfg, genre)
    merged: dict[str, Any] = {}
    matched = False
    for g in lineage:
        entry = section_map.get(g)
        if isinstance(entry, dict):
            merged.update(entry)
            matched = True
    if not matched:
        fb = section_map.get(fallback)
        if isinstance(fb, dict):
            merged.update(fb)
    return merged


_BUILTIN_DEFAULT_GENRES = (
    "dictionary",
    "eng_handbook",
    "slides",
    "code_book",
    "stem_textbook",
    "general",
)


def detect_genre_from_taxonomy(
    filename_low: str,
    lang: str,
    is_landscape: bool,
    genres_cfg: dict[str, Any],
) -> str:
    """Detect genre using taxonomy rules (child/custom genres checked before built-in defaults)."""
    candidates = [g for g in genres_cfg if g not in _BUILTIN_DEFAULT_GENRES]
    # Check deepest (most specific) custom/child genres first.
    candidates.sort(key=lambda g: (-genre_depth(genres_cfg, g), g))

    for g in candidates:
        spec = resolve_genre_spec(genres_cfg, g)
        raw_spec = genres_cfg.get(g) or {}
        langs = spec.get("langs") or raw_spec.get("langs") or []
        if langs and lang not in langs:
            continue
        prefer_land = bool(raw_spec.get("prefer_landscape", False))
        raw_kws = [str(k).lower() for k in (raw_spec.get("filename_keywords") or []) if str(k).strip()]
        kw_hit = any(k in filename_low for k in raw_kws) if raw_kws else False
        land_hit = prefer_land and is_landscape

        if raw_kws and prefer_land:
            if kw_hit or land_hit:
                return g
        elif raw_kws:
            if kw_hit:
                return g
        elif prefer_land:
            if land_hit:
                return g
        elif langs and raw_spec.get("extends"):
            # Pure language-based split child (e.g. slides_de with extends="slides", langs=["de"])
            parent = str(raw_spec["extends"]).strip()
            if _matches_builtin_genre(parent, filename_low, is_landscape, genres_cfg):
                return g

    # Built-in default heuristics (kept identical to v0.1 ordering & behavior)
    if _matches_builtin_genre("dictionary", filename_low, is_landscape, genres_cfg):
        return "dictionary"
    if _matches_builtin_genre("eng_handbook", filename_low, is_landscape, genres_cfg):
        return "eng_handbook"
    if _matches_builtin_genre("slides", filename_low, is_landscape, genres_cfg):
        return "slides"
    if _matches_builtin_genre("code_book", filename_low, is_landscape, genres_cfg):
        return "code_book"
    return "stem_textbook"


def _matches_builtin_genre(genre: str, filename_low: str, is_landscape: bool, genres_cfg: dict[str, Any]) -> bool:
    root = genre_lineage(genres_cfg, genre)[0] if genre in genres_cfg else genre
    defaults = {
        "dictionary": ("dictionary", "wörterbuch", "vocabulary", "词典"),
        "eng_handbook": ("handbook", "handbuch", "taschenbuch", "manual", "datasheet", "手册"),
        "slides": ("slides", "slide", "deck", "课件"),
        "code_book": ("python", "rust", "java", "javascript", "programming", "algorithm", "编程", "算法"),
    }
    spec = genres_cfg.get(root) or {}
    kws = tuple(str(k).lower() for k in (spec.get("filename_keywords") or defaults.get(root, ())))
    prefer_land = bool(spec.get("prefer_landscape", root == "slides"))
    if prefer_land and is_landscape:
        return True
    return any(k in filename_low for k in kws)
