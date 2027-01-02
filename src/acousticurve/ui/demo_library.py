"""What is saved in the demo: kept in memory, and gone with it."""

import os
from collections.abc import Collection, Mapping, Sequence
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from .cooling_results import is_whole
from .fit import FanKey, SameFan
from .library import Kind, SavedEntry
from .services import SavedCooling, SavedResult


class DemoLibrary:
    """Satisfies Library."""

    def __init__(self) -> None:
        self._entries: dict[str, SavedEntry] = {}
        self.sounds: dict[str, SavedResult] = {}
        self.coolings: dict[str, SavedCooling] = {}
        self.left_out: Sequence[Kind] = ()
        """Files that cannot be read, for tests."""
        self._opened = ("", "")
        self._same: dict[FanKey, SameFan] = {}

    def add_sound(self, saved: SavedResult, made: datetime, name: str = "") -> str:
        """One that is there already keeps its time and name."""
        key, profile = saved.path.name, saved.result.profile
        self.sounds[key] = saved
        before = self._entries.get(key)
        self._entries[key] = SavedEntry(
            key,
            "sound",
            before.made if before else made,
            before.name if before else name,
            tuple((fan.identifier or "", fan.name) for fan in profile.fans),
            {},
            finished=bool(profile.fans) and not profile.remaining,
            checked=False,
        )
        return key

    def add_cooling(
        self, saved: SavedCooling, made: datetime, sound: str = "", name: str = ""
    ) -> str:
        """The same."""
        key, result = saved.path.name, saved.result
        self.coolings[key] = saved
        before = self._entries.get(key)
        self._entries[key] = SavedEntry(
            key,
            "cooling",
            before.made if before else made,
            before.name if before else name,
            tuple(result.fans.items()),
            result.limits,
            finished=is_whole(result),
            checked=bool(result.checked),
            sound=before.sound if before else sound,
        )
        return key

    def add_curves(
        self, config: Path, made: datetime, cooling: str = "", name: str = ""
    ) -> str:
        """cooling: the key of the test that they are made from."""
        fans: tuple[tuple[str, str], ...] = ()
        limits: Mapping[str, float] = {}
        sound = ""
        if (test := self._entries.get(cooling)) is not None:
            fans, limits, sound = test.fans, test.limits, test.sound
        self._entries[str(config)] = SavedEntry(
            str(config),
            "curves",
            made,
            name,
            fans,
            limits,
            finished=True,
            checked=True,
            sound=sound,
            cooling=cooling,
        )
        return str(config)

    def change(self, key: str) -> None:
        """As if somebody had edited the config in FanControl."""
        self._entries[key] = replace(self._entries[key], changed=True, checked=False)

    def free(self, folder: Path, name: str) -> Path:
        """As the app names its files: one for each test."""
        path, number = folder / f"{name}.json", 1
        while path.name in self._entries or str(path) in self._entries:
            number += 1
            path = folder / f"{name} ({number}).json"
        return path

    def entries(self) -> Sequence[SavedEntry]:
        return [*self._entries.values()]

    def unreadable(self) -> Sequence[Kind]:
        return self.left_out

    def open_sound(self, key: str) -> SavedResult:
        return self._there(self.sounds, key)

    def open_cooling(self, key: str) -> SavedCooling:
        return self._there(self.coolings, key)

    def rename(self, key: str, name: str) -> None:
        self._entries[key] = replace(self._there(self._entries, key), name=name)

    def opened(self) -> tuple[str, str]:
        return self._opened

    def remember_opened(self, sound: str, cooling: str) -> None:
        self._opened = sound, cooling

    def same_fans(self) -> Mapping[FanKey, SameFan]:
        return dict(self._same)

    def remember_same_fans(self, fans: Collection[FanKey], result: datetime) -> None:
        self._same |= dict.fromkeys(fans, SameFan(result, datetime.now()))

    def forget_same_fans(self, fans: Collection[FanKey]) -> None:
        self._same = {fan: one for fan, one in self._same.items() if fan not in fans}

    def _there[T](self, those: Mapping[str, T], key: str) -> T:
        if key not in those:
            raise FileNotFoundError(f"{os.path.basename(key)} is not there any more.")
        return those[key]
