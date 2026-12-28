pragma ComponentBehavior: Bound

import QtQuick

// What will happen, and while the test runs, what happens now.
PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var test: shown.test
    readonly property int minutes: test.minutes_left ?? -1

    goBack: test.running ? null : () => actions.back()
    note: test.running ? "You can stop at any time. Your fans then go back to your own settings." : test.next.note
    opening: test.running ? now : before

    onMinutesChanged: {
        // At most once a minute, so that a screen reader is not talking all the time.
        if (test.running && minutes >= 0)
            now.Accessible.announce(`${test.title}. ${countdown.spoken}`, Accessible.Polite);
    }

    footer: Row {
        spacing: Theme.px(16)

        Push {
            text: page.test.again
            visible: !page.test.running && page.test.again !== ""

            onClicked: {
                page.actions.start_test();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Push {
            enabled: page.test.next.enabled
            look: "primary"
            text: page.test.next.label
            visible: !page.test.running

            onClicked: {
                page.actions.show_next();
                // Not on Stop, where a stray key would end the test.
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Push {
            enabled: !page.test.stopping
            look: "stop"
            sign: "stop"
            text: "Stop the test"
            visible: page.test.running

            onClicked: {
                page.actions.stop_test();
                page.opening.forceActiveFocus(Qt.OtherFocusReason);
            }
        }
    }

    Column {
        visible: !page.test.running
        width: parent.width

        Notice {
            message: page.test.message ?? page.nothing
            visible: page.test.message && !page.test.ended ? true : false
            width: parent.width
        }

        Gap {
            visible: page.test.message && !page.test.ended ? true : false
        }

        Title {
            id: before

            text: page.test.title
        }

        Gap {
            size: page.test.ended ? 16 : 8
        }

        Notice {
            message: page.test.message ?? page.nothing
            visible: page.test.message && page.test.ended ? true : false
            width: parent.width
        }

        Lead {
            text: page.test.text
            visible: !page.test.ended
        }

        Gap {}

        Repeater {
            model: page.test.steps.length

            TestStep {
                required property int index

                last: index === page.test.steps.length - 1
                number: index + 1
                step: page.test.steps[index] ?? ({})
                width: page.columnWidth
            }
        }

        Notice {
            message: page.test.warning ?? page.nothing
            visible: page.test.warning ? true : false
            width: parent.width
        }

        Gap {
            size: 12
            visible: page.test.warning ? true : false
        }

        Notice {
            message: ({
                    "mark": "problem",
                    "fact": "Did you change something in FanControl?",
                    "text": "Save it there first. Unsaved changes are lost when the test starts."
                })
            visible: !page.test.ended
            width: parent.width
        }

        Gap {
            size: 16
        }

        Words {
            color: Theme.ink2
            text: "Stay quiet and leave the PC alone until it is done. Windows tells you when it is."
            visible: !page.test.ended
            width: parent.width
        }
    }

    readonly property var nothing: ({
            "mark": "none",
            "fact": "",
            "text": ""
        })

    Column {
        visible: page.test.running
        width: parent.width

        Item {
            height: Math.max(happening.height, countdown.height)
            width: parent.width

            Column {
                id: happening

                anchors.bottom: parent.bottom
                spacing: Theme.px(8)
                width: parent.width - countdown.width - Theme.px(24)

                Title {
                    id: now

                    text: page.test.running ? page.test.title : ""
                }

                Lead {
                    text: page.test.text
                }
            }

            Column {
                id: countdown

                readonly property string spoken: `${page.minutes} ${unit.text}`

                Accessible.name: spoken
                Accessible.role: Accessible.StaticText
                anchors.bottom: parent.bottom
                anchors.right: parent.right
                visible: page.minutes >= 0

                Words {
                    Accessible.ignored: true
                    anchors.right: parent.right
                    font.family: Theme.titleFont
                    font.features: ({
                            "tnum": 1
                        })
                    font.letterSpacing: -0.9
                    line: 44
                    size: 44
                    strong: true
                    text: page.minutes
                }

                Words {
                    id: unit

                    Accessible.ignored: true
                    anchors.right: parent.right
                    color: Theme.ink2
                    text: page.minutes === 1 ? "minute left" : "minutes left"
                }
            }
        }

        Gap {}

        PartBar {
            parts: page.test.parts
            width: parent.width
        }

        Gap {}

        Panel {
            height: fans.height
            width: parent.width

            Column {
                id: fans

                width: parent.width

                Repeater {
                    model: page.test.fans.length

                    Item {
                        id: row

                        required property int index
                        readonly property var fan: page.test.fans[index]

                        height: Math.max(words.height, bars.height) + Theme.px(22)
                        width: fans.width

                        Rectangle {
                            color: Theme.line
                            height: 1
                            visible: row.index > 0
                            width: parent.width
                        }

                        Column {
                            id: words

                            anchors.verticalCenter: parent.verticalCenter
                            spacing: Theme.px(2)
                            width: Theme.px(page.width < 780 ? 160 : 192)
                            x: Theme.px(16)

                            Words {
                                strong: true
                                text: row.fan?.name ?? ""
                                width: parent.width
                            }

                            Statement {
                                ink: Theme.ink2
                                message: row.fan?.message ?? page.nothing
                                small: true
                                width: parent.width
                            }
                        }

                        Strip {
                            id: bars

                            anchors.left: words.right
                            anchors.leftMargin: Theme.px(24)
                            anchors.right: parent.right
                            anchors.rightMargin: Theme.px(24)
                            value: row.fan?.strip ?? ({
                                    "bars": [],
                                    "spoken": ""
                                })
                            y: Theme.px(14)
                        }
                    }
                }
            }
        }

        Gap {
            size: 16
        }

        Small {
            text: "Each bar is one speed; the taller, the louder. Whether a fan hums is known once all its speeds are measured."
            width: parent.width
        }
    }
}
