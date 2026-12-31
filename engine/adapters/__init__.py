"""Adapters around the existing projects (imported lazily where needed)."""
from engine.adapters.base import BaseOcrAdapter, BaseTranslationAdapter, BaseTtsAdapter

__all__ = ["BaseTranslationAdapter", "BaseTtsAdapter", "BaseOcrAdapter"]
