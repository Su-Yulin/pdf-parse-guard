"""Profile configuration loader and one-click template generator."""
from __future__ import annotations

import sys
from copy import deepcopy
from dataclasses import dataclass, field
from importlib import resources
from pathlib import Path
from typing import Any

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

    def rule_params(self, rule_id: str) -> dict[str, Any]:
        return dict(((self.rules.get("params") or {}).get(rule_id)) or {})


def load_profile(config_path: str | Path | None = None) -> GuardProfile:
    """Load the bundled quality-first profile, optionally merged with a user TOML file."""
    base = tomllib.loads(default_profile_text())
    if config_path is None:
        return GuardProfile(raw=base)
    p = Path(config_path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"Profile config not found: {p}")
    user = tomllib.loads(p.read_text(encoding="utf-8"))
    return GuardProfile(raw=_deep_merge(base, user))


def write_profile_template(out_path: str | Path, overwrite: bool = False) -> Path:
    """Write an editable TOML profile copy for one-click user customization."""
    dst = Path(out_path).expanduser().resolve()
    if dst.exists() and not overwrite:
        raise FileExistsError(f"Refusing to overwrite existing file: {dst} (use --force)")
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(default_profile_text(), encoding="utf-8")
    return dst
