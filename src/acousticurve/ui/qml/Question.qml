import QtQuick

// Something about the PC that only people know, and two answers while it is a question.
Rectangle {
    id: question

    required property var message
    // "ask", "yes", "no", or empty when there is nothing to answer.
    required property string answer
    property string no: "No"
    property string yes: "Yes"
    readonly property string words: [message.fact, message.text].filter(t => t).join(" ")

    signal answered(string answer)

    // For one that comes up after a press. Not on a button, where a stray key would be
    // an answer.
    function ask() {
        forceActiveFocus(Qt.OtherFocusReason);
        Accessible.announce(words, Accessible.Assertive);
    }

    Accessible.focusable: true
    // Else the statement in it says the same once more.
    Accessible.name: activeFocus ? words : ""
    Accessible.role: Accessible.Grouping
    activeFocusOnTab: activeFocus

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

        Flow {
            spacing: Theme.px(12)
            visible: question.answer === "ask"
            width: parent.width - x
            x: Theme.px(32) // below the words, not below their mark

            Push {
                text: question.no

                onClicked: question.answered("no")
            }

            Push {
                text: question.yes

                onClicked: question.answered("yes")
            }
        }

        LinkButton {
            text: "Change answer"
            visible: question.answer === "yes" || question.answer === "no"

            onClicked: question.answered("ask")
        }
    }
}
