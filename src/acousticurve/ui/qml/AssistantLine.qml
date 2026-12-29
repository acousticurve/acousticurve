import QtQuick

// Above every page: what an assistant asks for, or what became of it, and one button.
Rectangle {
    id: line

    required property var message
    required property string button

    signal pressed

    border.color: Theme.line
    border.width: Theme.contrast ? 1 : 0
    color: message.mark === "problem" ? Theme.humwash : Theme.wash
    implicitHeight: Math.max(words.height, push.height) + 2 * Theme.px(8)
    radius: Theme.panelRadius

    Statement {
        id: words

        anchors.left: parent.left
        anchors.leftMargin: Theme.px(16)
        anchors.right: push.left
        anchors.rightMargin: Theme.px(16)
        anchors.verticalCenter: parent.verticalCenter
        message: line.message
    }

    Push {
        id: push

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(8)
        anchors.verticalCenter: parent.verticalCenter
        text: line.button

        onClicked: line.pressed()
    }
}
