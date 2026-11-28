from __future__ import annotations

from pathlib import Path

from ...prompts import load_prompt
from .base import LOADERS, DocumentLoader, LoadedDocument

_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "Verbatim transcription, line by line"},
        "legibility_issues": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["text", "legibility_issues"],
}


@LOADERS.register("png", "jpg", "jpeg", "gif", "webp", "image")
class ImageLoader(DocumentLoader):
    """Photos/scans of handwritten or printed RFQs, transcribed by the configured vision model."""

    content_type = "image"

    def load(self, path: Path) -> LoadedDocument:
        if self.services is None:
            raise RuntimeError("ImageLoader needs services (an LLM provider) to transcribe images")
        settings = self.services.settings
        result = self.services.llm.complete_json(
            model=settings.model_for("vision"),
            system=load_prompt("transcribe_image"),
            prompt="Transcribe the attached RFQ image.",
            schema=_SCHEMA,
            images=[path],
        )
        text = (result.get("text") or "").strip()
        if not text:
            raise ValueError("Vision model returned an empty transcription")
        return LoadedDocument(
            text=text,
            metadata={"transcribed_by": settings.model_for("vision"), "legibility_issues": result.get("legibility_issues", [])},
        )
