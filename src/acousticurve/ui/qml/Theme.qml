pragma Singleton

import QtQuick

// Every colour, size and font of the window. The values are in section 5 of the design.
QtObject {
    id: theme

    // What Windows says about looks. The window sets these two.
    property var look: ({})
    property bool large: false

    readonly property bool dark: look.dark ?? false
    readonly property bool contrast: look.contrast ?? false
    readonly property bool motion: look.motion ?? true
    readonly property real textScale: look.text_scale ?? 1
    readonly property string textFont: look.text_font ?? "Segoe UI"
    readonly property string strongFont: look.strong_font ?? "Segoe UI"
    readonly property string titleFont: look.title_font ?? "Segoe UI"

    readonly property SystemPalette system: SystemPalette {}

    readonly property color ink: pick("#EDF2F3", "#132024", system.windowText)
    readonly property color ink2: pick("#A8B6BB", "#4A5A60", system.windowText)
    readonly property color ink3: pick("#8E9DA3", "#5A696F", system.windowText)
    readonly property color accent: pick("#52C2D1", "#0B6675", system.highlight)
    readonly property color onaccent: pick("#05262C", "#FFFFFF", system.highlightedText)
    readonly property color data: pick("#2FA3B5", "#008A9E", system.windowText)
    readonly property color hum: pick("#D08614", "#C47A00", system.highlight)
    readonly property color humtext: pick("#F5BC62", "#8A4F00", system.windowText)
    readonly property color danger: pick("#FF8578", "#B42318", system.windowText)
    readonly property color ok: pick("#6CCB8E", "#1B7440", system.windowText)
    readonly property color control: pick("#6B7D84", "#7A8A90", system.windowText)
    readonly property color line: pick("#2B373B", "#D5DEE0", system.windowText)
    readonly property color rail: pick("#0C1012", "#E8EEEE", system.window)
    readonly property color canvas: pick("#12181A", "#F5F8F8", system.window)
    readonly property color surface: pick("#1A2225", "#FFFFFF", system.window)
    readonly property color raised: pick("#242E32", "#EDF2F2", system.window)
    readonly property color wash: pick("#1F52C2D1", "#1A0B6675", system.window)
    readonly property color humwash: pick("#2ED08614", "#2BE8960A", system.window)
    readonly property color dangerwash: pick("#1AFF8578", "#14B42318", system.window)
    readonly property color stripe: Qt.tint(surface, Qt.alpha(hum, 0.62))

    readonly property int radius: px(6)
    readonly property int panelRadius: px(10)

    function pick(night: color, day: color, high: color): color {
        return contrast ? high : dark ? night : day;
    }

    // For a styled text: what a name has in it is shown as it is.
    function plain(text: string): string {
        return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
    }

    // Keeps a number and its unit on one line.
    function whole(text: string): string {
        return text.replace(/(\d) (?=%|dB)/g, "$1\u00a0");
    }

    // A length at 100 %, as it is in this window.
    function px(length: real): int {
        return Math.round(length * (large ? 1.125 : 1));
    }

    // The same for letters, which also follow Windows' text size.
    function type(size: real): int {
        return Math.round(size * (large ? 1.125 : 1) * textScale);
    }
}
