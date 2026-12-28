import QtQuick

// The colours of a picture to share, which can be the other set than the window's.
QtObject {
    property bool dark: true

    readonly property color canvas: dark ? "#12181A" : "#F5F8F8"
    readonly property color line: dark ? "#2B373B" : "#D5DEE0"
    readonly property color control: dark ? "#6B7D84" : "#7A8A90"
    readonly property color ink: dark ? "#EDF2F3" : "#132024"
    readonly property color ink2: dark ? "#A8B6BB" : "#4A5A60"
    readonly property color data: dark ? "#2FA3B5" : "#008A9E"
    readonly property color hum: dark ? "#D08614" : "#C47A00"
    readonly property color humtext: dark ? "#F5BC62" : "#8A4F00"
    readonly property color humwash: dark ? "#2ED08614" : "#2BE8960A"
    readonly property color ok: dark ? "#6CCB8E" : "#1B7440"
    readonly property color stripe: Qt.tint(canvas, Qt.alpha(hum, 0.58))
}
