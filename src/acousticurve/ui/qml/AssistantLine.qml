import QtQuick

// Above a page: what an assistant asks for or what became of it, or that the page shows
// an earlier result. And one button.
Rectangle {
    id: line

    required property var message
    required property string button
    property bool canPress: true

    // Large letters leave no room beside the button.
    readonly property bool stacked: width - push.width < Theme.type(300)

    signal pressed

    border.color: Theme.line
    border.width: Theme.contrast ? 1 : 0
    color: message.mark === "problem" ? Theme.humwash : Theme.wash
    implicitHeight: (stacked ? words.height + push.height + Theme.px(8) : Math.max(words.height, push.height)) + 2 * Theme.px(8)
    radius: Theme.panelRadius

    Statement {
        id: words

        message: line.message
        width: line.width - 2 * Theme.px(16) - (line.stacked ? 0 : push.width)
        x: Theme.px(16)
        y: line.stacked ? Theme.px(8) : (line.height - height) / 2
    }

    Push {
        id: push

        anchors.right: parent.right
        anchors.rightMargin: Theme.px(8)
        anchors.bottom: parent.bottom
        anchors.bottomMargin: line.stacked ? Theme.px(8) : (line.height - height) / 2
        enabled: line.canPress
        text: line.button

        onClicked: line.pressed()
    }
}
