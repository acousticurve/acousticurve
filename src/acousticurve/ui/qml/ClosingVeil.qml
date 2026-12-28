import QtQuick

// Covers the window while a test gives the fans back.
Rectangle {
    id: veil

    color: Qt.alpha(Theme.rail, 0.72)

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

        Component.onCompleted: Accessible.announce(Accessible.name, Accessible.Assertive)

        Column {
            id: words

            width: parent.width - 2 * Theme.px(24)
            x: Theme.px(24)
            y: Theme.px(24)

            Heading {
                id: title

                text: "Giving your fans back"
            }

            Gap {
                size: 12
            }

            Words {
                id: text

                color: Theme.ink2
                text: "The window closes in a moment."
                width: parent.width
            }

            Gap {
                size: 16
            }

            Rectangle {
                clip: true
                color: Theme.line
                height: Theme.px(8)
                radius: height / 2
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
