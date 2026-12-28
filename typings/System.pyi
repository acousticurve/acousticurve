"""The parts of .NET that AcoustiCurve uses."""

import builtins
from collections.abc import Callable
from typing import ClassVar

class Exception(builtins.Exception): ...

class DateTime:
    UtcNow: ClassVar[DateTime]
    AddSeconds: Callable[[float], DateTime]
