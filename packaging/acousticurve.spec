"""What goes into the package. Run by build.ps1, on Windows."""

from pathlib import Path, PurePath

from PyInstaller.utils.hooks import copy_metadata

from acousticurve.fancontrol.watchdog import HELPER as HELPER_NAME

HERE = Path(SPECPATH)
UI = HERE.parent / "src" / "acousticurve" / "ui"
ASSISTANT = UI.parent / "assistant"
FANCONTROL = UI.parent / "fancontrol"
ICON = UI / "acousticurve.ico"
WINDOW, CLI, HELPER = ENTRIES = "entry_window", "entry_cli", "entry_helper"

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
    [str(HERE / f"{entry}.py") for entry in ENTRIES],
    datas=[
        (str(UI / "qml"), "acousticurve/ui/qml"),
        (str(ICON), "acousticurve/ui"),
        (str(FANCONTROL / "maximums.json"), "acousticurve/fancontrol"),
        (str(FANCONTROL / "dotnet.runtimeconfig.json"), "acousticurve/fancontrol"),
        *copy_metadata("acousticurve"),
        (str(ASSISTANT / "skills"), "acousticurve/assistant/skills"),
        # Its libraries look up their own versions and plugins.
        *copy_metadata("mcp", recursive=True),
    ],
    # The self check imports the first ones by name, which PyInstaller cannot see. The
    # MCP server picks the last one while it runs.
    hiddenimports=[
        "sounddevice",
        "wgpu",
        "pythonnet",
        "clr",
        "anyio._backends._asyncio",
    ],
    # Leave numpy and scipy whole: scipy does not load without even numpy.f2py.
    # comtypes.client would write into the app's folder. Nobody uses it here, or psutil.
    excludes=[
        "_pytest",
        "comtypes.client",
        "comtypes.gen",
        "pip",
        "psutil",
        "pytest",
        "setuptools",
        "tkinter",
    ],
)
analysis.binaries = [entry for entry in analysis.binaries if is_used(entry)]
analysis.datas = [entry for entry in analysis.datas if is_used(entry)]
pyz = PYZ(analysis.pure)


def program(name, entry, console=False):
    others = {*ENTRIES} - {entry}  # it must not run those
    scripts = [script for script in analysis.scripts if script[0] not in others]
    return EXE(
        pyz,
        scripts,
        exclude_binaries=True,
        name=name,
        console=console,
        # Nobody is there to close a message of the helper's.
        disable_windowed_traceback=entry == HELPER,
        icon=str(ICON),
        upx=False,
    )


COLLECT(
    program("AcoustiCurve", WINDOW),
    program("internal-cli", CLI, console=True),
    program(HELPER_NAME, HELPER),
    analysis.binaries,
    analysis.datas,
    name="AcoustiCurve",
    upx=False,
)
