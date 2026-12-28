import QtQuick

// Helps to find a better place for the microphone while the fans run at full speed.
Panel {
    id: panel

    required property var place
    readonly property string advice: place?.advice ?? ""
    readonly property bool good: place?.good ?? false

    signal check
    signal goOn

    height: words.height + 2 * Theme.px(24)

    onAdviceChanged: {
        if (visible && advice !== "")
            now.Accessible.announce(advice, Accessible.Polite);
    }

    Column {
        id: words

        width: parent.width - 2 * Theme.px(24)
        x: Theme.px(24)
        y: Theme.px(24)

        Heading {
            id: now

            text: panel.advice
            width: parent.width
        }

        Gap {
            size: 20
        }

        Track {
            Accessible.name: `How far the fans stand out from the room: ${Math.round(100 * filled)} %. Good from ${Math.round(100 * limit)} %.`
            Accessible.role: Accessible.Indicator
            filled: panel.place?.share ?? 0
            height: Theme.px(10)
            ink: panel.good ? Theme.ok : Theme.data
            limit: panel.place?.good_from ?? 0
            width: parent.width
        }

        Gap {
            size: 12
        }

        Item {
            height: far.height
            width: parent.width

            Small {
                id: far

                Accessible.ignored: true
                text: "Your room hides the fans"
            }

            Small {
                Accessible.ignored: true
                text: "Good from here"
                x: (panel.place?.good_from ?? 0) * parent.width
            }
        }

        Gap {
            size: 20
        }

        Words {
            text: panel.good ? "Now press Check this place. The fans stop, and your room is recorded for 10 seconds. If they stand out enough, the test goes on by itself." : "Start about 30 cm from the case, beside it, and point the microphone at it. Not behind the fans that blow air out, and not in front of those that draw it in."
            width: parent.width
        }

        Gap {
            size: 8
            visible: hint.visible
        }

        Words {
            id: hint

            text: panel.place?.hint ?? ""
            visible: text !== ""
            width: parent.width
        }

        Gap {
            size: 8
            visible: other.visible
        }

        Words {
            id: other

            color: Theme.ink2
            text: "If you cannot move it, go on anyway. Quiet fans may then come out as \"Not clear\"."
            visible: !panel.good && (panel.place?.can_go_on ?? false)
            width: parent.width
        }

        Gap {
            size: 8
        }

        Words {
            color: Theme.ink2
            text: panel.place?.waits ?? ""
            width: parent.width
        }

        Gap {
            size: 20
        }

        Row {
            spacing: Theme.px(12)

            Push {
                anchors.verticalCenter: parent.verticalCenter
                look: "primary"
                text: "Check this place"

                onClicked: panel.check()
            }

            Push {
                anchors.verticalCenter: parent.verticalCenter
                text: "Go on anyway"
                visible: other.visible

                onClicked: panel.goOn()
            }
        }
    }
}
