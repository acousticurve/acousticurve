"""Who may open a pipe, asked of Windows."""

import subprocess

_SCRIPT = """
$ErrorActionPreference = 'Stop'
$pipe = New-Object System.IO.Pipes.NamedPipeClientStream(
    '.', '{name}',
    [System.IO.Pipes.PipeAccessRights]'ReadWrite, ReadPermissions',
    [System.IO.Pipes.PipeOptions]::None,
    [System.Security.Principal.TokenImpersonationLevel]::Anonymous,
    [System.IO.HandleInheritability]::None)
$pipe.Connect(5000)
$rules = $pipe.GetAccessControl().GetAccessRules(
    $true, $true, [System.Security.Principal.SecurityIdentifier])
[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$rules | ForEach-Object {{ "$($_.AccessControlType) $($_.IdentityReference.Value)" }}
$pipe.Dispose()
"""


def owner_and_allowed(path: str) -> tuple[str, list[str]]:
    """The user that asks, and everybody in the access list, as SIDs."""
    name = path.rpartition("\\")[2]
    said = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", _SCRIPT.format(name=name)],
        check=True,
        capture_output=True,
        text=True,
        timeout=60,
    ).stdout.split("\n")
    lines = [line.strip() for line in said if line.strip()]
    return lines[0], [line.removeprefix("Allow ") for line in lines[1:]]
