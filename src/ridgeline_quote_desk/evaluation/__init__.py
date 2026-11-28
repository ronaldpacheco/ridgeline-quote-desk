"""Evaluation harness: score outputs/ against data/answer_key/ (see harness.py for metric definitions)."""

from .alignment import align
from .harness import evaluate
from .report import render_report

__all__ = ["align", "evaluate", "render_report"]
