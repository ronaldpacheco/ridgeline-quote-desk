"""A tiny generic registry used by every adapter family.

Adapters register themselves under a key with a decorator; the pipeline asks
the registry for the key named in config.yaml (or detected from the incoming
file). Adding a new file format or provider means writing one class and
registering it, with no edits to the pipeline.
"""

from __future__ import annotations

from typing import Any, Callable, Generic, TypeVar

T = TypeVar("T")


class RegistryError(KeyError):
    pass


class Registry(Generic[T]):
    def __init__(self, kind: str) -> None:
        self.kind = kind
        self._items: dict[str, type[T]] = {}

    def register(self, *keys: str) -> Callable[[type[T]], type[T]]:
        if not keys:
            raise ValueError("register() needs at least one key")

        def decorator(cls: type[T]) -> type[T]:
            for key in keys:
                norm = self._norm(key)
                if norm in self._items and self._items[norm] is not cls:
                    raise RegistryError(f"{self.kind} adapter '{key}' is already registered")
                self._items[norm] = cls
            return cls

        return decorator

    def get(self, key: str) -> type[T]:
        try:
            return self._items[self._norm(key)]
        except KeyError:
            raise RegistryError(
                f"No {self.kind} adapter registered for '{key}'. Known: {sorted(self._items)}"
            ) from None

    def create(self, key: str, /, **kwargs: Any) -> T:
        return self.get(key)(**kwargs)

    def __contains__(self, key: str) -> bool:
        return self._norm(key) in self._items

    def keys(self) -> list[str]:
        return sorted(self._items)

    @staticmethod
    def _norm(key: str) -> str:
        return key.strip().lower().lstrip(".")
