"""Reading JSON files that may be damaged or from another version."""

from collections.abc import Callable, Mapping
from pathlib import Path


def unreadable(path: Path, error: Exception) -> ValueError:
    """What to tell people about a result that cannot be read."""
    return ValueError(
        f"cannot read {path.name}: {error}. An earlier version of AcoustiCurve may "
        "have saved it. You can run the test again."
    )


class JsonObject:
    """A JSON object whose values are checked as they are read."""

    def __init__(self, value: object) -> None:
        if not isinstance(value, dict):
            raise TypeError("expected an object")
        self._values: dict[object, object] = dict(value)

    def filled(self, defaults: Mapping[str, object]) -> JsonObject:
        """With these where the file has nothing, because it is from before them."""
        return JsonObject({**defaults, **self._values})

    def has(self, key: str) -> bool:
        return key in self._values

    def _get(self, key: str) -> object:
        if key not in self._values:
            raise ValueError(f"{key} is missing")
        return self._values[key]

    def text(self, key: str) -> str:
        value = self._get(key)
        if not isinstance(value, str):
            raise TypeError(f"{key} is not text")
        return value

    def optional_text(self, key: str) -> str | None:
        return None if self._get(key) is None else self.text(key)

    def flag(self, key: str) -> bool:
        value = self._get(key)
        if not isinstance(value, bool):
            raise TypeError(f"{key} is not true or false")
        return value

    def number(self, key: str) -> float:
        value = self._get(key)
        if isinstance(value, bool) or not isinstance(value, int | float):
            raise TypeError(f"{key} is not a number")
        return value

    def optional_number(self, key: str) -> float | None:
        return None if self._get(key) is None else self.number(key)

    def integer(self, key: str) -> int:
        value = self.number(key)
        if not isinstance(value, int):
            raise TypeError(f"{key} is not a whole number")
        return value

    def items(self, key: str) -> list[object]:
        value = self._get(key)
        if not isinstance(value, list):
            raise TypeError(f"{key} is not a list")
        return list(value)

    def texts(self, key: str) -> list[str]:
        found = [item for item in self.items(key) if isinstance(item, str)]
        if len(found) != len(self.items(key)):
            raise TypeError(f"{key} has something else than text")
        return found

    def named[T](self, key: str, read: Callable[[JsonObject], T]) -> dict[str, T]:
        """An object of objects, whose keys are names."""
        inner = JsonObject(self._get(key))
        return {str(k): read(JsonObject(v)) for k, v in inner._values.items()}

    def named_texts(self, key: str) -> dict[str, str]:
        """An object of texts, whose keys are names."""
        inner = JsonObject(self._get(key))
        return {str(k): inner.text(str(k)) for k in inner._values}

    def inner[T](self, key: str, read: Callable[[JsonObject], T]) -> T:
        return read(JsonObject(self._get(key)))

    def optional[T](self, key: str, read: Callable[[JsonObject], T]) -> T | None:
        return None if self._get(key) is None else self.inner(key, read)

    def many[T](self, key: str, read: Callable[[JsonObject], T]) -> list[T]:
        return [read(JsonObject(item)) for item in self.items(key)]
