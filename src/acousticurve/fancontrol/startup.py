"""What the app keeps in the registry while a test runs."""

import sys
from contextlib import suppress
from typing import Protocol

LONGEST_COMMAND = 260
"""Windows' own limit, in characters."""
_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "AcoustiCurve restore"
_CONFIGS = r"Software\AcoustiCurve"


class Startup(Protocol):
    """One command of ours that Windows starts when the user signs in, and the user's
    own config for each test that is not over. Every method may raise OSError."""

    def add(self, command: str) -> None: ...

    def remove(self) -> None:
        """Also when there is none."""
        ...

    def keep_config(self, test: str, config: str) -> None: ...

    def kept_config(self, test: str) -> str | None: ...

    def drop_config(self, test: str) -> None:
        """Also when there is none."""
        ...


class RunKey:
    """The user's own list, which needs no administrator rights.

    Not RunOnce: Windows ignores that one for standard accounts, and removes the
    command before it has done its work.
    https://learn.microsoft.com/troubleshoot/windows-client/shell-experience/standard-user-cannot-run-commnad-via-runonce
    """

    def add(self, command: str) -> None:
        if sys.platform != "win32":
            raise OSError("There is no such list on this system.")
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _KEY) as key:
            winreg.SetValueEx(key, _NAME, 0, winreg.REG_SZ, command)
            winreg.FlushKey(key)  # the power may go at any time

    def remove(self) -> None:
        _delete(_KEY, _NAME)

    def keep_config(self, test: str, config: str) -> None:
        if sys.platform != "win32":
            raise OSError("There is no registry on this system.")
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _CONFIGS) as key:
            winreg.SetValueEx(key, test, 0, winreg.REG_SZ, config)
            winreg.FlushKey(key)

    def kept_config(self, test: str) -> str | None:
        if sys.platform != "win32":
            return None
        import winreg

        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _CONFIGS) as key:
                config: object = winreg.QueryValueEx(key, test)[0]
        except FileNotFoundError:
            return None
        return config if isinstance(config, str) else None

    def drop_config(self, test: str) -> None:
        _delete(_CONFIGS, test)


def _delete(folder: str, name: str) -> None:
    if sys.platform == "win32":
        import winreg

        with (
            suppress(FileNotFoundError),
            winreg.OpenKey(
                winreg.HKEY_CURRENT_USER, folder, 0, winreg.KEY_SET_VALUE
            ) as key,
        ):
            winreg.DeleteValue(key, name)
