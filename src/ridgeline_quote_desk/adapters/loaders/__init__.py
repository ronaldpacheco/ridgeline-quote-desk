from .base import LOADERS, DocumentLoader, LoadedDocument, detect_content_type
from . import excel, image, pdf, text  # noqa: F401  (register built-in loaders)

__all__ = ["LOADERS", "DocumentLoader", "LoadedDocument", "detect_content_type"]
