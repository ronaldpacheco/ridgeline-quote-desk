"""Fixed document templates."""

from __future__ import annotations

from importlib import resources
from string import Template


def load_template(name: str) -> Template:
    return Template(resources.files(__name__).joinpath(name).read_text(encoding="utf-8"))
