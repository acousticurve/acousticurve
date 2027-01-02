pragma ComponentBehavior: Bound

import QtQuick

// What the check of the microphone's position does now, hears, and has found so far.
Column {
    id: panel

    required property var check
    required property var heard
    // What the page has left for the chart.
    required property real spare
    readonly property var nothing: ({
            "phases": [],
            "time_left": "",
            "lines": [],
            "done": false,
            "spoken": "",
            "has_full": false,
            "has_room": false
        })
    readonly property var now: check ?? nothing
    readonly property string spoken: now.spoken

    onSpokenChanged: {
        if (visible && spoken !== "")
            found.Accessible.announce(spoken, Accessible.Polite);
    }

    Flow {
        spacing: Theme.px(24)
        width: parent.width

        Repeater {
            model: panel.now.phases.length

            Row {
                id: phase

                required property int index
                readonly property var value: panel.now.phases[index] ?? ({
                        "name": "",
                        "text": "",
                        "state": "next"
                    })
                readonly property string stage: value.state

                Accessible.name: `${value.name}, ${({
                        "done": "done",
                        "now": "now",
                        "next": "next"
                    })[stage]}. ${value.text}`
                Accessible.role: Accessible.StaticText
                spacing: Theme.px(8)

                Rectangle {
                    border.color: phase.stage === "next" ? Theme.control : phase.stage === "now" ? Theme.accent : Theme.ok
                    border.width: 2
                    color: phase.stage === "now" ? Theme.accent : "transparent"
                    height: Theme.px(18)
                    radius: height / 2
                    width: height
                    y: Theme.px(2)

                    Icon {
                        anchors.centerIn: parent
                        color: Theme.ok
                        name: "tick"
                        size: 14
                        visible: phase.stage === "done"
                    }
                }

                Column {
                    Words {
                        Accessible.ignored: true
                        color: phase.stage === "now" ? Theme.ink : Theme.ink2
                        strong: phase.stage === "now"
                        text: phase.value.name
                        wrapMode: Text.NoWrap
                    }

                    Small {
                        Accessible.ignored: true
                        text: phase.value.text
                        wrapMode: Text.NoWrap
                    }
                }
            }
        }

        Small {
            text: panel.now.time_left
            visible: text !== ""
            wrapMode: Text.NoWrap
        }
    }

    Gap {
        size: 16
    }

    SoundChart {
        objectName: "check.spectrum"
        canClear: false
        first: "What the microphone hears now"
        highest: Math.max(Theme.px(200), Math.min(Theme.px(300), panel.spare))
        live: panel.heard ?? ({
                "now": {
                    "line": [],
                    "area": []
                },
                "peaks": {
                    "line": []
                },
                "room": {
                    "line": []
                },
                "tones": []
            })
        name: "What the microphone hears."
        second: panel.now.has_full ? "Fans at full speed" : ""
        third: panel.now.has_room ? "Background" : ""
        width: parent.width
    }

    Gap {
        size: 16
    }

    Column {
        objectName: "check.findings"
        width: parent.width

        Heading {
            id: found

            text: panel.now.done ? "What the check found" : "What it looks like so far"
        }

        Gap {
            size: 8
        }

        Repeater {
            model: panel.now.lines.length

            Item {
                id: saying

                required property int index
                readonly property var value: panel.now.lines[index] ?? ({
                        "name": "",
                        "text": ""
                    })

                Accessible.name: `${value.name}: ${value.text}`
                Accessible.role: Accessible.StaticText
                height: Math.max(name.height, text.height) + Theme.px(8)
                width: panel.width

                Words {
                    id: name

                    Accessible.ignored: true
                    strong: true
                    text: saying.value.name
                    width: Theme.type(104)
                    wrapMode: Text.NoWrap
                }

                Words {
                    id: text

                    Accessible.ignored: true
                    anchors.left: name.right
                    anchors.right: parent.right
                    text: saying.value.text
                }
            }
        }
    }
}
