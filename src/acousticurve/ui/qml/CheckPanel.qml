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
            "has_room": false,
            "position": null
        })
    readonly property var seen: check ?? nothing
    readonly property string spoken: seen.spoken
    readonly property var position: seen.position ?? null
    readonly property string advice: position?.advice ?? ""

    signal positioned

    onAdviceChanged: {
        if (visible && advice !== "")
            sentence.Accessible.announce(advice, Accessible.Polite);
    }

    onSpokenChanged: {
        if (visible && spoken !== "")
            found.Accessible.announce(spoken, Accessible.Polite);
    }

    Flow {
        spacing: Theme.px(24)
        width: parent.width

        Repeater {
            model: panel.seen.phases.length

            Row {
                id: phase

                required property int index
                readonly property var value: panel.seen.phases[index] ?? ({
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
    }

    Gap {
        size: 16
    }

    Column {
        objectName: "check.position"
        visible: panel.position ? true : false
        width: parent.width

        Item {
            id: advised

            readonly property bool wide: width - go.width >= Theme.type(300)
            readonly property real middle: Math.max(sentence.height, go.height) / 2

            height: wide ? 2 * middle : sentence.height + Theme.px(12) + go.height
            width: parent.width

            Words {
                id: sentence

                strong: true
                text: [panel.advice, panel.position?.hint, panel.position?.starts].filter(t => t).join(" ")
                width: parent.width - (advised.wide ? go.width + Theme.px(16) : 0)
                y: advised.wide ? advised.middle - height / 2 : 0
            }

            Push {
                id: go

                look: "primary"
                text: "Check this position"
                x: advised.wide ? parent.width - width : 0
                y: advised.wide ? advised.middle - height / 2 : sentence.height + Theme.px(12)

                onClicked: panel.positioned()
            }
        }

        Gap {
            size: 12
        }

        Track {
            Accessible.name: `Fan noise compared with background noise: ${panel.position?.at_least ? "at least " : ""}${Math.round(100 * filled)}%. Good from ${Math.round(100 * limit)}%.`
            Accessible.role: Accessible.Indicator
            filled: panel.position?.share ?? 0
            height: Theme.px(10)
            ink: panel.position?.good ? Theme.ok : Theme.data
            limit: panel.position?.good_from ?? 0
            width: parent.width
        }

        Gap {
            size: 6
        }

        Item {
            height: least.height
            width: parent.width

            Small {
                id: least

                Accessible.ignored: true
                text: "Fans: at least this much louder"
                width: (panel.position?.good_from ?? 1) * parent.width - Theme.px(12)
            }

            Small {
                Accessible.ignored: true
                text: "Good"
                x: (panel.position?.good_from ?? 0) * parent.width
            }
        }

        Gap {
            size: 16
        }
    }

    SoundChart {
        objectName: "check.spectrum"
        canClear: false
        first: "What the microphone hears now"
        // What the position takes comes off the chart.
        highest: Math.max(Theme.px(panel.position ? 160 : 200), Math.min(Theme.px(300), panel.spare - (panel.position ? Theme.px(92) : 0)))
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
        second: panel.seen.has_full ? "Fans at full speed" : ""
        third: panel.seen.has_room ? "Background" : ""
        width: parent.width
    }

    Gap {
        size: 16
    }

    Column {
        objectName: "check.findings"
        width: parent.width

        Item {
            height: found.height
            width: parent.width

            Heading {
                id: found

                text: panel.seen.done ? "What the check found" : "What it looks like so far"
                width: parent.width - remaining.width - Theme.px(16)
            }

            // Not in a row of its own: with wide fonts, the last line was below the window.
            Small {
                id: remaining

                anchors.right: parent.right
                text: panel.seen.time_left
                wrapMode: Text.NoWrap
                y: found.baselineOffset - baselineOffset
            }
        }

        Gap {
            size: 8
        }

        Repeater {
            model: panel.seen.lines.length

            Item {
                id: saying

                required property int index
                readonly property var value: panel.seen.lines[index] ?? ({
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
                    width: Theme.type(112)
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
