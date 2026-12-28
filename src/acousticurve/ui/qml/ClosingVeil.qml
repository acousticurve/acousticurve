import QtQuick

// Covers the window while a test gives the fans back, and when they did not come back.
Rectangle {
    id: veil

    required property var actions
    // What to say when the fans did not come back.
    required property var fansLeft
    readonly property bool stuck: fansLeft !== null
    readonly property string spoken: visible ? dialog.Accessible.name : ""

    color: Qt.alpha(Theme.rail, 0.72)

    onSpokenChanged: {
        if (spoken === "")
            return;
        dialog.Accessible.announce(spoken, Accessible.Assertive);
        if (stuck)
            close.forceActiveFocus(Qt.OtherFocusReason);
    }

    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
    }

    Panel {
        id: dialog

        Accessible.name: `${title.text}. ${text.text}`
        Accessible.role: Accessible.AlertMessage
        anchors.centerIn: parent
        height: words.height + 2 * Theme.px(24)
        width: Theme.px(432)

        Column {
            id: words

            width: parent.width - 2 * Theme.px(24)
            x: Theme.px(24)
            y: Theme.px(24)

            Heading {
                id: title

                color: veil.stuck ? Theme.humtext : Theme.ink
                text: veil.stuck ? "Your fan settings are not restored yet" : "Restoring your fan settings"
                width: parent.width
            }

            Gap {
                size: 12
            }

            Words {
                id: text

                color: Theme.ink2
                text: veil.stuck ? `${veil.fansLeft.fact} ${veil.fansLeft.text}` : "The window closes in about 15 seconds."
                width: parent.width
            }

            Gap {
                size: 16
            }

            Push {
                id: close

                look: "primary"
                text: "Close AcoustiCurve"
                visible: veil.stuck

                onClicked: veil.actions.ask_to_close()
            }

            Rectangle {
                clip: true
                color: Theme.line
                height: Theme.px(8)
                radius: height / 2
                visible: !veil.stuck
                width: parent.width

                Rectangle {
                    color: Theme.accent
                    height: parent.height
                    radius: height / 2
                    width: parent.width * 0.4

                    SequentialAnimation on x {
                        loops: Animation.Infinite
                        running: Theme.motion && veil.visible

                        NumberAnimation {
                            duration: 1200
                            easing.type: Easing.InOutSine
                            to: dialog.width * 0.5
                        }
                        NumberAnimation {
                            duration: 1200
                            easing.type: Easing.InOutSine
                            to: 0
                        }
                    }
                }
            }
        }
    }
}
