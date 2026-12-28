import QtQuick

Rectangle {
    id: notice

    required property var message

    color: message.mark === "problem" ? Theme.humwash : Theme.wash
    border.color: Theme.line
    border.width: Theme.contrast ? 1 : 0
    implicitHeight: words.height + 2 * Theme.px(12)
    radius: Theme.panelRadius

    Statement {
        id: words

        message: notice.message
        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(12)
    }
}
