import QtQuick

// A name, a line of help, and the control on the right.
Item {
    id: row

    required property string name
    required property string help
    property bool first: false
    default property alias control: place.data

    implicitHeight: Math.max(Theme.px(64), Math.max(words.height, place.height) + 2 * Theme.px(14))

    Rectangle {
        color: Theme.line
        height: 1
        visible: !row.first
        width: parent.width
    }

    Column {
        id: words

        anchors.left: parent.left
        anchors.leftMargin: Theme.px(16)
        anchors.right: place.left
        anchors.rightMargin: Theme.px(24)
        anchors.verticalCenter: parent.verticalCenter

        Words {
            strong: true
            text: row.name
            width: parent.width
        }

        Words {
            color: Theme.ink2
            text: row.help
            width: parent.width
        }
    }

    Row {
        id: place

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter
    }
}
