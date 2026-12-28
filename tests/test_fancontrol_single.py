import subprocess
import sys

import pytest

_COPY = """
from acousticurve.fancontrol.single import claim
print(claim("AcoustiCurve test"), flush=True)
input()
"""


def start_copy() -> subprocess.Popen[str]:
    return subprocess.Popen(
        [sys.executable, "-c", _COPY],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
    )


def answer(copy: subprocess.Popen[str]) -> str:
    assert copy.stdout is not None
    return copy.stdout.readline().strip()


@pytest.mark.skipif(sys.platform != "win32", reason="uses Windows' named mutexes")
def test_only_one_copy_until_it_ends() -> None:
    with start_copy() as first:
        assert answer(first) == "True"
        with start_copy() as second:
            assert answer(second) == "False"
        first.kill()
    with start_copy() as third:
        assert answer(third) == "True"
