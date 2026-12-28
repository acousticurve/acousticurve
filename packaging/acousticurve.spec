"""What goes into the package. Run by build.ps1, on Windows."""

from pathlib import Path, PurePath

from PyInstaller.utils.hooks import copy_metadata

HERE = Path(SPECPATH)
UI = HERE.parent / "src" / "acousticurve" / "ui"
ICON = UI / "acousticurve.ico"
WINDOW, CLI = "entry_window", "entry_cli"

# PyInstaller takes all of Qt that is installed. These are the parts the window uses.
QT_LIBRARIES = {
    "Qt6Core",
    "Qt6Gui",
    "Qt6LabsFolderListModel",
    "Qt6Network",
    "Qt6OpenGL",
    "Qt6Qml",
    "Qt6QmlMeta",
    "Qt6QmlModels",
    "Qt6QmlWorkerScript",
    "Qt6Quick",
    "Qt6QuickControls2",
    "Qt6QuickControls2Basic",
    "Qt6QuickControls2BasicStyleImpl",
    "Qt6QuickControls2Impl",
    "Qt6QuickDialogs2",
    "Qt6QuickDialogs2QuickImpl",
    "Qt6QuickDialogs2Utils",
    "Qt6QuickLayouts",
    "Qt6QuickShapes",
    "Qt6QuickTemplates2",
}
QT_PLUGINS = {"imageformats/qico.dll", "platforms/qwindows.dll"}
QML_MODULES = {
    "Qt/labs/folderlistmodel",
    "QtQml",
    "QtQml/Base",
    "QtQml/Models",
    "QtQml/WorkerScript",
    "QtQuick",
    "QtQuick/Controls",
    "QtQuick/Controls/Basic",
    "QtQuick/Controls/Basic/impl",
    "QtQuick/Controls/impl",
    "QtQuick/Dialogs",
    "QtQuick/Dialogs/quickimpl",
    "QtQuick/Layouts",
    "QtQuick/Shapes",
    "QtQuick/Templates",
    "QtQuick/Window",
}

# Written by uv, about the PC that the package is built on.
OF_THIS_PC = {"direct_url.json", "uv_cache.json"}


def is_used(entry):
    path = PurePath(entry[0].replace("\\", "/"))
    if path.name in OF_THIS_PC:
        return False
    if path.parts[0] != "PySide6":
        return True
    inside = path.relative_to("PySide6")
    match inside.parts[0]:
        case "plugins":
            return inside.relative_to("plugins").as_posix() in QT_PLUGINS
        case "qml":
            folder = inside.relative_to("qml").parent.as_posix()
            return folder in QML_MODULES and inside.suffix in {".dll", ".qml", ""}
        case "translations":
            return False
        case "opengl32sw.dll":
            return False  # Qt draws with Direct3D, which Windows can do without a card
    return not inside.name.startswith("Qt6") or inside.stem in QT_LIBRARIES


analysis = Analysis(
    [str(HERE / f"{WINDOW}.py"), str(HERE / f"{CLI}.py")],
    datas=[
        (str(UI / "qml"), "acousticurve/ui/qml"),
        (str(ICON), "acousticurve/ui"),
        *copy_metadata("acousticurve"),
    ],
    # The self check imports these by name, which PyInstaller cannot see.
    hiddenimports=["sounddevice", "wgpu", "pythonnet", "clr"],
    # Leave numpy and scipy whole: scipy does not load without even numpy.f2py.
    excludes=["_pytest", "pip", "pytest", "setuptools", "tkinter"],
)
analysis.binaries = [entry for entry in analysis.binaries if is_used(entry)]
analysis.datas = [entry for entry in analysis.datas if is_used(entry)]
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
        icon=str(ICON),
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
