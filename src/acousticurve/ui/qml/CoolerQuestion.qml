import QtQuick

// What is known about the CPU's cooler, and two answers while that is a question.
Rectangle {
    id: question

    required property var message
    // "ask", "yes", "no", or empty when there is nothing to answer.
    required property string water

    signal answered(string water)

    border.color: Theme.line
    border.width: Theme.contrast ? 1 : 0
    color: Theme.wash
    implicitHeight: parts.height + 2 * Theme.px(12)
    radius: Theme.panelRadius

    Column {
        id: parts

        spacing: Theme.px(12)
        width: parent.width - 2 * Theme.px(16)
        x: Theme.px(16)
        y: Theme.px(12)

        Statement {
            message: question.message
            width: parent.width
        }

        Row {
            spacing: Theme.px(12)
            visible: question.water === "ask"
            x: Theme.px(32) // below the words, not below their mark

            Push {
                text: "No, with air"

                onClicked: question.answered("no")
            }

            Push {
                text: "Yes, with water"

                onClicked: question.answered("yes")
            }
        }

        LinkButton {
            text: "Change the answer"
            visible: question.water === "yes" || question.water === "no"

            onClicked: question.answered("ask")
        }
    }
}
