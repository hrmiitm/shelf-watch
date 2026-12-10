"""Prompt files: prompts/{engine}_{mode}.md, split into `## section` blocks, `$name` placeholders."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from string import Template

from core.config import ROOT, ConfigError

PROMPTS_DIR = ROOT / "prompts"


@dataclass(frozen=True)
class Prompt:
    path: Path
    sha256: str
    sections: dict[str, str]

    def render(self, section: str, **values: str) -> str:
        if section not in self.sections:
            raise ConfigError(f"{self.path.name} has no '## {section}' section")
        try:
            return Template(self.sections[section]).substitute(values)
        except (KeyError, ValueError) as e:
            raise ConfigError(f"{self.path.name} section {section!r}: bad placeholder {e}") from None


def parse_sections(text: str) -> dict[str, str]:
    """Split on lines '## name'. Text before the first section is a comment for humans."""
    sections: dict[str, list[str]] = {}
    current: list[str] | None = None
    for line in text.splitlines():
        if line.startswith("## "):
            current = sections.setdefault(line[3:].strip().lower(), [])
        elif current is not None:
            current.append(line)
    return {k: "\n".join(v).strip() for k, v in sections.items()}


def load_prompt(engine: str, mode: str, required: tuple[str, ...], directory: Path = PROMPTS_DIR) -> Prompt:
    path = directory / f"{engine}_{mode}.md"
    if not path.exists():
        raise ConfigError(f"prompt file missing: {path}")
    raw = path.read_bytes()
    sections = parse_sections(raw.decode("utf-8"))
    missing = [s for s in required if s not in sections]
    if missing:
        raise ConfigError(f"{path.name} is missing sections: {', '.join('## ' + m for m in missing)}")
    return Prompt(path, hashlib.sha256(raw).hexdigest(), sections)
