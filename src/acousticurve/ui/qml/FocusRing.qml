import QtQuick

// Where the keyboard is. Fills the control it is in, two pixels away.
Rectangle {
    property bool shown: false

    anchors.fill: parent
    anchors.margins: -4
    border.color: Theme.accent
    border.width: 2
    color: "transparent"
    radius: Theme.radius + 4
    visible: shown
}
