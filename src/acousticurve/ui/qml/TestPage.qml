pragma ComponentBehavior: Bound

import QtQuick

// What will happen, and while the test runs, what happens now.
PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var test: shown.test
    readonly property int minutes: test.minutes_left ?? -1
    // A better place for the microphone.
    readonly property bool finding: test.place ? true : false
    // Whether the microphone is still in the same place.
    readonly property bool hears: shown.check ? true : false
    readonly property bool asks: test.same_place ? true : false
    // The fans stay in sight where they can, and the chart gets what they leave. All but
    // these two takes 304 at most.
    readonly property real spare: viewHeight - Theme.px(304) - fans.height

    goBack: test.running ? null : () => actions.back()
    note: test.running ? "You can stop at any time. Your fan settings are then restored." : test.next.note
    opening: test.running ? now : before

    onFindingChanged: {
        if (finding)
            now.Accessible.announce(`${test.title}. ${test.text}`, Accessible.Assertive);
    }
    onMinutesChanged: {
        // At most once a minute, so that a screen reader is not talking all the time.
        if (test.running && minutes >= 0)
            now.Accessible.announce(`${test.title}. ${countdown.spoken}`, Accessible.Polite);
    }

    footer: [
        Push {
            enabled: page.test.next.enabled
            look: "primary"
            text: page.test.next.label
            visible: !page.test.running

            onClicked: {
                page.actions.show_next();
                if (page.asks) {
                    asked.ask();
                    page.reveal(asked);
                    return;
                }
                // Not on Stop, where a stray key would end the test.
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        },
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
        },
        Push {
            text: "Skip this part"
            visible: page.test.can_skip

            onClicked: {
                page.actions.skip_pairs();
                page.opening.forceActiveFocus(Qt.OtherFocusReason);
            }
        }
    ]

    Column {
        visible: !page.test.running
        width: parent.width

        Title {
            id: before

            text: page.test.title
        }

        Gap {
            size: 8
        }

        Lead {
            text: page.test.text
        }

        Gap {}

        Question {
            id: asked

            answer: "ask"
            message: page.test.same_place ?? page.nothing
            no: "No, check it again"
            visible: page.asks
            width: parent.width
            yes: "Yes, start the test"

            // It has its place only after the press, and its height after that.
            onHeightChanged: {
                if (activeFocus)
                    page.reveal(asked);
            }
            onYChanged: {
                if (activeFocus)
                    page.reveal(asked);
            }
            onAnswered: answer => {
                page.actions.answer_same_place(answer === "yes");
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Gap {
            visible: page.asks
        }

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
                    "fact": "Have you changed anything in FanControl?",
                    "text": "Save it in FanControl first. Unsaved changes are lost when the test starts."
                })
            width: parent.width
        }

        Gap {
            size: 16
        }

        Words {
            color: Theme.ink2
            text: "Stay quiet and leave the PC alone until the test is done. You will get a Windows notification."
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
                width: parent.width - (countdown.visible ? countdown.width + Theme.px(24) : 0)

                Title {
                    id: now

                    text: page.test.running ? page.test.title : ""
                }

                Lead {
                    id: doing

                    text: page.test.text
                }
            }

            Countdown {
                id: countdown

                anchors.bottom: parent.bottom
                anchors.right: parent.right
                number: page.minutes
                unit: page.minutes === 1 ? "minute left" : "minutes left"
                visible: page.minutes >= 0
            }
        }

        Gap {}

        PartBar {
            name: "Sound test"
            parts: page.test.parts
            width: parent.width
        }

        Gap {
            size: 16
        }

        CheckPanel {
            check: page.shown.check ?? null
            heard: page.shown.heard ?? null
            spare: page.viewHeight - Theme.px(446) - doing.height
            visible: page.hears
            width: parent.width

            onPositioned: {
                page.actions.check_place();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Gap {
            visible: page.hears
        }

        HeatNow {
            spare: page.spare
            temperatures: page.shown.temperatures ?? null
            visible: !page.finding
            width: parent.width
        }

        Gap {
            size: page.finding ? 8 : 16
        }

        PlacePanel {
            place: page.test.place ?? null
            visible: page.finding
            width: parent.width

            onCheck: {
                page.actions.check_place();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
            onGoOn: {
                page.actions.go_on_anyway();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Panel {
            height: fans.height
            visible: !page.finding && !page.hears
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

                        height: Math.max(words.height, bars.height) + Theme.px(16)
                        width: fans.width

                        Rectangle {
                            color: Theme.line
                            height: 1
                            visible: row.index > 0
                            width: parent.width
                        }

                        Column {
                            id: words

                            spacing: Theme.px(2)
                            width: Theme.px(page.width < 780 ? 160 : 192)
                            x: Theme.px(16)
                            y: Theme.px(7)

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
                            highest: Theme.px(40)
                            named: row.index === page.test.fans.length - 1
                            value: row.fan?.strip ?? ({
                                    "bars": [],
                                    "lines": [],
                                    "spoken": ""
                                })
                            y: Theme.px(8)
                        }
                    }
                }
            }
        }

        Gap {
            size: 16
        }

        Small {
            visible: !page.finding && !page.hears
            text: "Each bar is one speed. Each line up is 10 dB more, which sounds about twice as loud. Hums are only identified once all speeds of a fan are measured."
            width: parent.width
        }
    }
}
