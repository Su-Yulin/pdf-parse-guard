"""Profile configuration loader, taxonomy accessors, and safe user TOML patcher."""
from __future__ import annotations

import json
import re
import sys
from copy import deepcopy
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

from .taxonomy import genre_lineage as _genre_lineage
from .taxonomy import validate_taxonomy

if sys.version_info >= (3, 11):
    import tomllib
else:  # pragma: no cover
    import tomli as tomllib


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = deepcopy(v)
    return out


def bundled_profiles_dir() -> Path:
    """Return the resolved path of the bundled profiles directory inside the package."""
    return Path(str(resources.files("pdf_parse_guard").joinpath("profiles"))).resolve()


def default_profile_text() -> str:
    """Return the raw TOML text of the bundled quality-first profile."""
    return (
        resources.files("pdf_parse_guard")
        .joinpath("profiles", "quality_first.toml")
        .read_text(encoding="utf-8")
    )


@dataclass
class GuardProfile:
    """Resolved profile dictionary with typed convenience accessors."""

    raw: dict[str, Any] = field(default_factory=dict)

    @property
    def name(self) -> str:
        return str(self.raw.get("name", "quality-first"))

    @property
    def probe(self) -> dict[str, Any]:
        return dict(self.raw.get("probe") or {})

    @property
    def sampling(self) -> dict[str, Any]:
        return dict(self.raw.get("sampling") or {})

    @property
    def genres(self) -> dict[str, dict[str, Any]]:
        raw_genres = self.raw.get("genres") or {}
        return {str(k): dict(v) for k, v in raw_genres.items() if isinstance(v, dict)}

    @property
    def iteration(self) -> dict[str, Any]:
        return self.resolve_iteration()

    def resolve_iteration(self, mode: str | None = None) -> dict[str, Any]:
        """Resolve [iteration] defaults using mode preset (`light` | `balanced` | `thorough`).

        Any flat key placed directly under [iteration] overrides the selected mode.
        """
        raw_iter = self.raw.get("iteration") or {}
        modes = raw_iter.get("modes") if isinstance(raw_iter.get("modes"), dict) else {}
        chosen = str(mode if mode is not None else raw_iter.get("mode", "balanced")).strip().lower()
        if modes:
            if chosen not in modes:
                valid = ", ".join(sorted(str(k) for k in modes))
                raise ValueError(f"Unknown iteration mode '{chosen}'; expected one of: {valid}.")
            resolved = dict(modes[chosen])
        else:
            resolved = {}
        for k, v in raw_iter.items():
            if k in ("mode", "modes") or isinstance(v, dict):
                continue
            resolved[k] = deepcopy(v)
        resolved["mode"] = chosen
        return resolved

    @property
    def governance(self) -> dict[str, Any]:
        return dict(self.raw.get("governance") or {})

    @property
    def docling(self) -> dict[str, Any]:
        return dict(self.raw.get("docling") or {})

    @property
    def mineru(self) -> dict[str, Any]:
        return dict(self.raw.get("mineru") or {})

    @property
    def fallback_crop(self) -> dict[str, Any]:
        return dict(self.raw.get("fallback_crop") or {})

    @property
    def rules(self) -> dict[str, Any]:
        return dict(self.raw.get("rules") or {})

    @property
    def disabled_rules(self) -> set[str]:
        return set(self.rules.get("disabled") or [])

    @property
    def severity_overrides(self) -> dict[str, str]:
        return {
            str(k): str(v).lower()
            for k, v in (self.rules.get("severity_overrides") or {}).items()
        }

    def known_genres(self) -> list[str]:
        """Return all registered genres across taxonomy, sampling, and engine matrices."""
        names: list[str] = []
        seen: set[str] = set()
        sources = (
            self.genres,
            (self.sampling.get("genre_priority") or {}),
            (self.docling.get("genres") or {}),
            (self.mineru.get("genres") or {}),
        )
        for src in sources:
            if not isinstance(src, dict):
                continue
            for k in src:
                ks = str(k)
                if ks not in seen:
                    seen.add(ks)
                    names.append(ks)
        return names

    def genre_lineage(self, genre: str) -> list[str]:
        """Return root-to-leaf inheritance lineage for a genre."""
        return _genre_lineage(self.genres, genre)

    def sampling_priority_for(self, genre: str) -> list[str]:
        """Resolve sampling category priority leaf-to-root across genre_priority and [genres.*]."""
        priority_map = self.sampling.get("genre_priority") or {}
        genres_cfg = self.genres
        for g in reversed(self.genre_lineage(genre)):
            if g in priority_map and priority_map[g]:
                return list(priority_map[g])
            spec = genres_cfg.get(g) or {}
            if spec.get("sampling_priority"):
                return list(spec["sampling_priority"])
        if "stem_textbook" in priority_map and priority_map["stem_textbook"]:
            return list(priority_map["stem_textbook"])
        return ["toc", "text"]

    def disabled_rules_for_genre(self, genre: str) -> set[str]:
        """Resolve disabled rule IDs combining global [rules].disabled and inherited genre overrides."""
        blocked = set(self.disabled_rules)
        genre_disabled = self.rules.get("genre_disabled") or {}
        genre_enabled = self.rules.get("genre_enabled") or {}
        for g in self.genre_lineage(genre):
            for rid in genre_disabled.get(g) or ():
                blocked.add(str(rid))
            for rid in genre_enabled.get(g) or ():
                blocked.discard(str(rid))
        return blocked

    def rule_params(self, rule_id: str) -> dict[str, Any]:
        return dict(((self.rules.get("params") or {}).get(rule_id)) or {})


def load_profile(config_path: str | Path | None = None) -> GuardProfile:
    """Load the bundled quality-first profile, optionally merged with a user TOML file."""
    base = tomllib.loads(default_profile_text())
    if config_path is None:
        validate_taxonomy(base.get("genres") or {})
        return GuardProfile(raw=base)
    p = Path(config_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Profile config not found: {p}")
    user = tomllib.loads(p.read_text(encoding="utf-8"))
    merged = _deep_merge(base, user)
    validate_taxonomy(merged.get("genres") or {})
    return GuardProfile(raw=merged)


def write_profile_template(out_path: str | Path, overwrite: bool = False) -> Path:
    """Write an editable TOML profile copy for one-click user customization."""
    dst = Path(out_path).expanduser().resolve()
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing file: {dst} (use --force)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(default_profile_text(), encoding="utf-8")
    return dst


def _format_toml_value(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return str(val)
    if isinstance(val, float):
        return repr(val)
    if isinstance(val, str):
        return json.dumps(val, ensure_ascii=False)
    if isinstance(val, (list, tuple)):
        return "[" + ", ".join(_format_toml_value(x) for x in val) + "]"
    raise TypeError(f"Unsupported TOML value type: {type(val).__name__}")


def _is_inside_dir(target: Path, parent: Path) -> bool:
    try:
        target.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def apply_toml_patch_to_user_file(
    config_path: str | Path,
    section_updates: dict[str, dict[str, Any]],
) -> Path:
    """Safely upsert TOML table key/value updates into a user-owned TOML file.

    Refuses to modify any file inside the package's bundled `profiles/` directory.
    Validates the resulting TOML with `tomllib.loads` before writing to disk.
    """
    dst = Path(config_path).expanduser().resolve()
    if _is_inside_dir(dst, bundled_profiles_dir()):
        raise PermissionError(f"Refusing to modify bundled default profile: {dst}")

    if dst.exists():
        text = dst.read_text(encoding="utf-8")
    else:
        dst.parent.mkdir(parents=True, exist_ok=True)
        text = ""

    lines = text.splitlines()
    for section, kv in section_updates.items():
        if not kv:
            continue
        header_re = re.compile(rf"^\s*\[{re.escape(section)}\]\s*(?:#.*)?$")
        any_header_re = re.compile(r"^\s*\[.+\]\s*(?:#.*)?$")

        start_idx: int | None = None
        end_idx: int = len(lines)
        for i, ln in enumerate(lines):
            if start_idx is None:
                if header_re.match(ln):
                    start_idx = i
            elif any_header_re.match(ln):
                end_idx = i
                break

        if start_idx is None:
            if lines and lines[-1].strip():
                lines.append("")
            lines.append(f"[{section}]")
            for k, v in kv.items():
                lines.append(f"{k} = {_format_toml_value(v)}")
        else:
            body = lines[start_idx + 1 : end_idx]
            remaining = dict(kv)
            new_body: list[str] = []
            for ln in body:
                m = re.match(r"^(\s*)([A-Za-z0-9_-]+)(\s*=\s*)", ln)
                if m and m.group(2) in remaining:
                    k = m.group(2)
                    new_body.append(f"{m.group(1)}{k} = {_format_toml_value(remaining.pop(k))}")
                else:
                    new_body.append(ln)
            if remaining:
                # Insert before trailing blank lines inside this section
                insert_at = len(new_body)
                while insert_at > 0 and not new_body[insert_at - 1].strip():
                    insert_at -= 1
                add_lines = [f"{k} = {_format_toml_value(v)}" for k, v in remaining.items()]
                new_body[insert_at:insert_at] = add_lines
            lines = lines[: start_idx + 1] + new_body + lines[end_idx:]

    updated = "\n".join(lines).rstrip() + "\n"
    # Validate syntax before touching disk
    tomllib.loads(updated)
    dst.write_text(updated, encoding="utf-8")
    return dst
