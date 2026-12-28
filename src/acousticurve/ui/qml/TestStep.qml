import QtQuick

Item {
    id: row

    required property var step
    required property int number
    property bool last: false

    implicitHeight: words.height + Theme.px(22)

    Rectangle {
        id: circle

        border.color: Theme.control
        border.pixelAligned: false
        border.width: 1.5
        color: "transparent"
        height: width
        radius: width / 2
        width: Theme.px(28)

        Words {
            Accessible.ignored: true
            anchors.centerIn: parent
            size: 14
            line: 20
            strong: true
            text: row.number
        }
    }

    Rectangle {
        color: Theme.line
        height: parent.height - circle.height - Theme.px(8)
        visible: !row.last
        width: 1.5
        x: (circle.width - width) / 2
        y: circle.height + Theme.px(4)
    }

    Column {
        id: words

        anchors.left: circle.right
        anchors.leftMargin: Theme.px(16)
        anchors.right: time.left
        anchors.rightMargin: Theme.px(16)

        Words {
            strong: true
            text: row.step.title ?? ""
            width: parent.width
        }

        Words {
            color: Theme.ink2
            text: row.step.text ?? ""
            width: parent.width
        }
    }

    Small {
        id: time

        anchors.right: parent.right
        text: row.step.time ?? ""
        wrapMode: Text.NoWrap
        y: Theme.px(2)
    }
}
