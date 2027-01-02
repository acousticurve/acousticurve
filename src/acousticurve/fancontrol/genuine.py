"""Whether a file is from whom it should be, before any of its code runs in this app.

FanControl's author signs its program since V251 and its library since V273, with a new
certificate every few days. So what counts is the name in it, which Microsoft has
checked, and not the certificate.
"""

import ctypes
import hashlib
import os
import sys
from ctypes import wintypes
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID


@dataclass(frozen=True)
class Signer:
    name: str
    country: str


FANCONTROL = Signer("Rémi Mercier", "CA")
GOOGLE = Signer("Google LLC", "US")


class NotGenuineError(Exception):
    """It was changed, or is from somebody else. The text is for the log."""


class UnknownFileError(NotGenuineError):
    """One that nobody signs, and that is not the file we know."""


def read_signed(path: Path, signer: Signer) -> bytes:
    """What is in it, if this signer has signed exactly that."""
    content, found = _read(path)
    if found != signer:
        raise NotGenuineError(f"{path.name} is signed by {found}, not by {signer}")
    return content


def read_known(path: Path, sha256: str) -> bytes:
    """The same for a file that nobody signs."""
    content = path.read_bytes()
    found = hashlib.sha256(content).hexdigest()
    if found != sha256:
        raise UnknownFileError(f"{path.name} is an unknown file, with SHA-256 {found}")
    return content


def is_signed(path: Path, signer: Signer) -> bool:
    try:
        read_signed(path, signer)
    except NotGenuineError, OSError:
        return False
    return True


def file_version(path: Path) -> int | None:
    """The first number of it, such as 291. None if it has none. Runs nothing of it."""
    if sys.platform != "win32":
        return None
    windows = ctypes.WinDLL("version")
    size = windows.GetFileVersionInfoSizeW(str(path), None)
    if not size:
        return None
    content = ctypes.create_string_buffer(size)
    found, length = ctypes.c_void_p(), wintypes.UINT()
    if not (
        windows.GetFileVersionInfoW(str(path), 0, size, content)
        and windows.VerQueryValueW(
            content, "\\", ctypes.byref(found), ctypes.byref(length)
        )
        and found.value
    ):
        return None
    # VS_FIXEDFILEINFO: its signature, its own version, then that of the file.
    return wintypes.DWORD.from_address(found.value + 8).value >> 16


class _File(ctypes.Structure):
    """WINTRUST_FILE_INFO"""

    _fields_ = [
        ("size", wintypes.DWORD),
        ("path", wintypes.LPCWSTR),
        ("handle", wintypes.HANDLE),
        ("known_subject", ctypes.c_void_p),
    ]


class _Question(ctypes.Structure):
    """WINTRUST_DATA"""

    _fields_ = [
        ("size", wintypes.DWORD),
        ("policy_data", ctypes.c_void_p),
        ("sip_data", ctypes.c_void_p),
        ("ui", wintypes.DWORD),
        ("revocation", wintypes.DWORD),
        ("kind", wintypes.DWORD),
        ("file", ctypes.POINTER(_File)),
        ("action", wintypes.DWORD),
        ("state", wintypes.HANDLE),
        ("url", wintypes.LPCWSTR),
        ("flags", wintypes.DWORD),
        ("context", wintypes.DWORD),
        ("settings", ctypes.c_void_p),
    ]


class _Certificate(ctypes.Structure):
    """The start of CRYPT_PROVIDER_CERT"""

    _fields_ = [("size", wintypes.DWORD), ("certificate", ctypes.c_void_p)]


_VERIFY = UUID("00aac56b-cd44-11d0-8cc2-00c04fc295ee").bytes_le
_NO_UI, _A_FILE, _OPEN, _CLOSE = 2, 1, 1, 2
_NO_REVOCATION_CHECK = 0x10  # it needs the internet, which a test must not wait for
_READ, _SHARE_READ_DELETE, _EXISTING = 0x80000000, 0x1 | 0x4, 3
_ATTRIBUTE, _COMMON_NAME, _COUNTRY = 3, b"2.5.4.3", b"2.5.4.6"


def _read(path: Path) -> tuple[bytes, Signer | None]:
    """Nobody can write to the file between the check and the reading."""
    if sys.platform != "win32":
        raise NotGenuineError("Only Windows can check a signature")
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.restype = ctypes.c_void_p
    handle = kernel.CreateFileW(
        str(path), _READ, _SHARE_READ_DELETE, None, _EXISTING, 0, None
    )
    if handle is None or handle == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    with open(msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY), "rb") as file:
        signer = _signer(path, handle)
        file.seek(0)
        return file.read(), signer


def _signer(path: Path, handle: int) -> Signer | None:
    """None if Windows does not trust the signature, or there is none."""
    if sys.platform != "win32":
        return None
    trust = ctypes.WinDLL("wintrust")
    file = _File(ctypes.sizeof(_File), str(path), handle, None)
    question = _Question(
        size=ctypes.sizeof(_Question),
        ui=_NO_UI,
        kind=_A_FILE,
        file=ctypes.pointer(file),
        action=_OPEN,
        flags=_NO_REVOCATION_CHECK,
    )
    nobody = ctypes.c_void_p(-1)  # no window for questions
    trusted = trust.WinVerifyTrust(nobody, _VERIFY, ctypes.byref(question)) == 0
    try:
        return _named(trust, question) if trusted else None
    finally:
        question.action = _CLOSE
        trust.WinVerifyTrust(nobody, _VERIFY, ctypes.byref(question))


def _named(trust: ctypes.CDLL, question: _Question) -> Signer | None:
    for name in (
        "WTHelperProvDataFromStateData",
        "WTHelperGetProvSignerFromChain",
        "WTHelperGetProvCertFromChain",
    ):
        getattr(trust, name).restype = ctypes.c_void_p
    data = trust.WTHelperProvDataFromStateData(ctypes.c_void_p(question.state))
    first = trust.WTHelperGetProvSignerFromChain(ctypes.c_void_p(data), 0, False, 0)
    found = trust.WTHelperGetProvCertFromChain(ctypes.c_void_p(first), 0)
    if not found:
        return None
    certificate = _Certificate.from_address(found).certificate
    return Signer(_said(certificate, _COMMON_NAME), _said(certificate, _COUNTRY))


def _said(certificate: int, what: bytes) -> str:
    if sys.platform != "win32":
        return ""
    text = ctypes.create_unicode_buffer(256)
    ctypes.WinDLL("crypt32").CertGetNameStringW(
        ctypes.c_void_p(certificate), _ATTRIBUTE, 0, what, text, len(text)
    )
    return str(text.value)
