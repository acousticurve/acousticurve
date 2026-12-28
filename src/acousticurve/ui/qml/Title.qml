import QtQuick

Words {
    property real room: parent.width

    size: 28
    line: 34
    strong: true
    font.family: Theme.titleFont
    font.letterSpacing: -0.3
    // Two lines are about equally long, rather than one word being left over.
    width: implicitWidth > room ? Math.min(room, implicitWidth / Math.ceil(implicitWidth / room) * 1.15) : room
    // Tab goes on from the title when a page has just opened, and never stops at it.
    activeFocusOnTab: activeFocus
    Accessible.focusable: true
    Accessible.role: Accessible.Heading
}
