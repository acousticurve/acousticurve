"""What Windows starts when the user signs in."""

import sys
from contextlib import suppress
from typing import Protocol

LONGEST_COMMAND = 260
"""Windows' own limit, in characters."""
_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_NAME = "AcoustiCurve restore"


class Startup(Protocol):
    """One command of ours. Both methods may raise OSError."""

    def add(self, command: str) -> None: ...

    def remove(self) -> None:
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
        if sys.platform == "win32":
            import winreg

            with (
                suppress(FileNotFoundError),
                winreg.OpenKey(
                    winreg.HKEY_CURRENT_USER, _KEY, 0, winreg.KEY_SET_VALUE
                ) as key,
            ):
                winreg.DeleteValue(key, _NAME)
