import QtQuick

// A thin bar filled from the left, with a mark where the limit is.
Rectangle {
    id: track

    property real filled: 0
    property real limit: -1
    property color ink: Theme.data

    border.color: Theme.line
    border.width: Theme.contrast ? 1 : 0
    color: Theme.contrast ? Theme.surface : Theme.line
    implicitHeight: Theme.px(6)
    radius: height / 2

    Rectangle {
        color: track.ink
        height: parent.height
        radius: height / 2
        width: Math.max(0, Math.min(1, track.filled)) * parent.width
    }

    Rectangle {
        color: Theme.ink2
        height: Theme.px(14)
        visible: track.limit >= 0
        width: 2
        x: track.limit * parent.width
        y: (parent.height - height) / 2
    }
}
