pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var start: shown.start
    // Made up, to explain the picture of a fan.
    readonly property var example: ({
            "lines": [],
            "spoken": "Example of a fan's loudness from 20 to 100% speed. It hums at 45 to 55%.",
            "bars": [0.041, 0.055, 0.086, 0.127, 0.191, 0.573, 0.7, 0.595, 0.405, 0.464, 0.527, 0.586, 0.641, 0.695, 0.745, 0.795, 0.841].map((height, i) => ({
                        "percent": 20 + 5 * i,
                        "height": height,
                        "state": i < 4 ? "hidden" : i > 4 && i < 8 ? "hums" : "measured"
                    }))
        })

    note: start.next.note
    noteAtButton: true
    opening: title

    footer: Push {
        enabled: page.start.next.enabled
        look: "primary"
        text: page.start.next.label

        onClicked: page.actions.show_next()
    }

    Item {
        height: Math.max(intro.height, figure.height)
        width: parent.width

        Column {
            id: intro

            anchors.bottom: parent.bottom
            anchors.left: parent.left
            anchors.right: figure.left
            anchors.rightMargin: Theme.px(40)
            spacing: Theme.px(8)

            Title {
                id: title

                text: "Find out which fan speeds hum, and how loud each fan is"
            }

            Lead {
                text: "AcoustiCurve runs each fan from slow to fast and records it with your microphone. It shows you which speeds hum and how loud the fan is at each speed."
            }
        }

        Column {
            id: figure

            anchors.bottom: parent.bottom
            anchors.right: parent.right
            bottomPadding: Theme.px(4)
            spacing: Theme.px(8)
            width: Theme.px(page.width < 780 ? 240 : 320)

            Strip {
                value: page.example
                tagged: true
                width: parent.width
            }

            Small {
                text: "Example: taller bars are louder. This fan hums at 45 to 55%."
                width: parent.width
            }
        }
    }

    Gap {
        size: 32
    }

    Heading {
        text: "What you need"
    }

    Gap {
        size: 12
    }

    Panel {
        height: needs.height
        width: parent.width

        Column {
            id: needs

            width: parent.width

            Repeater {
                model: page.start.needs.length

                NeedRow {
                    required property int index

                    first: index === 0
                    need: page.start.needs[index]
                    width: needs.width

                    onPressed: need.button === "get-fancontrol" ? page.desktop.get_fancontrol() : page.actions.connect_fancontrol()
                    onRetried: page.actions.connect_fancontrol()
                }
            }
        }
    }

    Gap {
        size: 32
    }

    Row {
        id: promises

        readonly property real cell: (width - 2 * spacing) / 3

        spacing: Theme.px(28)
        width: parent.width

        Promise {
            sign: "own"
            text: "AcoustiCurve never changes your FanControl config."
            title: "Your settings are safe"
            width: promises.cell
        }

        Promise {
            sign: "stop"
            text: "Your fan settings are restored within seconds."
            title: "Stop at any time"
            width: promises.cell
        }

        Promise {
            sign: "heat"
            text: "If a part gets too hot, the fans speed up automatically."
            title: "Overheat protection"
            width: promises.cell
        }
    }
}
