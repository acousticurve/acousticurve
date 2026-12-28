import QtQuick

// Only the picture of it; the row around it is what people press.
Rectangle {
    id: box

    property bool on: false

    border.color: on ? Theme.accent : Theme.control
    border.pixelAligned: false
    border.width: 1.5
    color: on ? Theme.accent : Theme.surface
    implicitHeight: Theme.px(20)
    implicitWidth: Theme.px(20)
    radius: Theme.px(4)

    Icon {
        anchors.centerIn: parent
        color: Theme.onaccent
        name: "tick"
        size: 18
        visible: box.on
    }
}
