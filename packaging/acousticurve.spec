"""What goes into the package. Run by build.ps1, on Windows."""

from pathlib import Path

HERE = Path(SPECPATH)
WINDOW, CLI = "entry_window", "entry_cli"

analysis = Analysis(
    [str(HERE / f"{WINDOW}.py"), str(HERE / f"{CLI}.py")],
    # The self check imports these by name, which PyInstaller cannot see.
    hiddenimports=["sounddevice", "dearpygui.dearpygui", "wgpu", "pythonnet", "clr"],
    # Leave numpy and scipy whole: scipy does not load without even numpy.f2py.
    excludes=["_pytest", "pip", "pytest", "setuptools", "tkinter"],
)
pyz = PYZ(analysis.pure)


def program(name, other, console):
    """other: the entry of the other program, which this one must not run."""
    scripts = [script for script in analysis.scripts if script[0] != other]
    return EXE(
        pyz,
        scripts,
        exclude_binaries=True,
        name=name,
        console=console,
        upx=False,
    )


COLLECT(
    program("AcoustiCurve", other=CLI, console=False),
    program("acousticurve-cli", other=WINDOW, console=True),
    analysis.binaries,
    analysis.datas,
    name="AcoustiCurve",
    upx=False,
)
