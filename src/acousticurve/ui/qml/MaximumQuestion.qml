import QtQuick
import QtQuick.Controls.Basic

// How hot a CPU or GPU may get, where only people can find out.
Rectangle {
    id: question

    required property var asked
    readonly property bool entered: (asked.entered_c ?? null) !== null
    readonly property int degrees: parseInt(field.text) || 0
    readonly property bool sensible: degrees >= asked.lowest && degrees <= asked.highest

    signal entersMaximum(int degrees)
    signal opensPage

    function enter() {
        if (sensible)
            entersMaximum(degrees);
        else
            wrong.visible = true;
    }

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
            message: question.asked.message
            width: parent.width
        }

        Flow {
            spacing: Theme.px(12)
            visible: !question.entered
            width: parent.width - x
            x: Theme.px(32) // below the words, not below their mark

            Row {
                spacing: Theme.px(8)

                TextField {
                    id: field

                    Accessible.description: wrong.visible ? wrong.text : ""
                    Accessible.name: `Maximum temperature of your ${question.asked.part} in °C`
                    color: Theme.ink
                    font: unit.font
                    height: Math.max(Theme.px(36), unit.implicitHeight + Theme.px(8))
                    horizontalAlignment: TextInput.AlignRight
                    inputMethodHints: Qt.ImhDigitsOnly
                    maximumLength: 3
                    selectByMouse: true
                    selectedTextColor: Theme.surface
                    selectionColor: Theme.accent
                    width: Theme.type(64)

                    background: Rectangle {
                        border.color: field.activeFocus ? Theme.accent : Theme.control
                        border.width: field.activeFocus ? 2 : 1
                        color: Theme.surface
                        radius: Theme.radius
                    }
                    validator: RegularExpressionValidator {
                        regularExpression: /\d{0,3}/
                    }

                    onAccepted: question.enter()
                    onTextEdited: wrong.visible = false
                }

                Words {
                    id: unit

                    Accessible.ignored: true
                    anchors.verticalCenter: field.verticalCenter
                    text: "°C"
                }
            }

            Push {
                enabled: field.text !== ""
                text: "Use this maximum"

                onClicked: question.enter()
            }

            Push {
                text: `Open ${question.asked.maker}'s page`
                visible: question.asked.page !== ""

                onClicked: question.opensPage()
            }
        }

        Words {
            id: wrong

            text: `Enter a number from ${question.asked.lowest} to ${question.asked.highest}.`
            visible: false
            width: parent.width - x
            x: Theme.px(32)

            onVisibleChanged: {
                if (visible)
                    Accessible.announce(text, Accessible.Assertive);
            }
        }

        LinkButton {
            text: "Change"
            visible: question.entered

            onClicked: question.entersMaximum(0)
        }
    }
}
