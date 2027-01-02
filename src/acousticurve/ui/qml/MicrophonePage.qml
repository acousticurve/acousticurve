pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var microphone: shown.microphone
    readonly property real windowHeight: Window.height
    readonly property bool noneReal: microphone.real.length === 0 && microphone.state !== "busy"

    goBack: checking ? null : () => actions.back()
    note: checking ? "You can stop at any time. Your fan settings are then restored." : microphone.next.note
    opening: checking ? now : title

    footer: [
        Push {
            enabled: page.microphone.next.enabled
            look: "primary"
            text: page.microphone.next.label
            visible: !page.checking

            onClicked: page.actions.show_next()
        },
        Push {
            enabled: !page.check.stopping
            look: "stop"
            sign: "stop"
            text: "Stop the check"
            visible: page.checking

            onClicked: {
                page.actions.stop_test();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }
    ]

    readonly property var check: microphone.check
    readonly property bool checking: check.running
    readonly property bool hears: shown.check ? true : false
    readonly property var nothing: ({
            "mark": "none",
            "fact": "",
            "text": ""
        })

    onCheckingChanged: {
        if (checking) {
            // Not on Stop, where a stray key would end the check.
            now.forceActiveFocus(Qt.OtherFocusReason);
            return;
        }
        laidOut.start();
    }

    Component.onCompleted: {
        // It ended while another page was open. The title gets the keyboard first.
        if (check.fresh)
            laidOut.start();
    }

    Timer {
        id: laidOut

        interval: 50

        onTriggered: page.showFound()
    }

    // What was found is below what can be chosen.
    function showFound() {
        heading.forceActiveFocus(Qt.OtherFocusReason);
        reveal(position);
        const said = check.messages.map(m => `${m.fact} ${m.text}`.trim()).join(" ");
        heading.Accessible.announce(said, Accessible.Assertive);
    }

    Column {
        visible: !page.checking
        width: parent.width

        Title {
            id: title

            text: page.noneReal ? "No real microphone found" : "Which microphone do you want to use?"
        }

        Gap {
            size: 8
        }

        Lead {
            text: page.noneReal ? "Only virtual microphones were found, which are created by other programs. They can filter out the hum you are looking for." : "Any real microphone will do. The closer to the PC, the better."
            visible: !page.noneReal || page.microphone.virtual.length > 0
        }

        Gap {}

        Item {
            height: Math.max(list.implicitHeight, picture.height + ask.height + 2 * Theme.px(16))
            width: parent.width

            MicrophoneList {
                id: list

                height: parent.height
                microphones: page.microphone
                width: Math.round((parent.width - Theme.px(16)) / 2.15)

                onChosen: index => page.actions.choose_device(index)
            }

            Panel {
                anchors.left: list.right
                anchors.leftMargin: Theme.px(16)
                anchors.right: parent.right
                height: parent.height

                Scene {
                    id: picture

                    height: Math.min((width / 400) * 190, page.windowHeight * 0.22)
                    kind: page.microphone.kind ?? "unknown"
                    topLeftRadius: Theme.panelRadius - 1
                    topRightRadius: Theme.panelRadius - 1
                    width: parent.width - 2
                    x: 1
                    y: 1
                }

                Column {
                    id: ask

                    spacing: Theme.px(12)
                    width: parent.width - 2 * Theme.px(16)
                    x: Theme.px(16)
                    y: picture.y + picture.height + Theme.px(16)

                    Item {
                        height: kind.height
                        visible: !page.noneReal
                        width: parent.width

                        Words {
                            id: question

                            anchors.verticalCenter: parent.verticalCenter
                            strong: true
                            text: "What type is it?"
                            wrapMode: Text.NoWrap
                        }

                        Choice {
                            id: kind

                            Accessible.name: "Microphone type"
                            anchors.right: parent.right
                            options: page.shown.kinds
                            placeholder: "Choose, if you know"
                            value: page.microphone.kind ?? ""
                            width: Math.min(Theme.px(272), parent.width - question.width - Theme.px(16))

                            onChosen: value => page.actions.choose_kind(value)
                        }
                    }

                    Words {
                        text: page.microphone.advice
                        width: parent.width
                    }

                    LinkButton {
                        Accessible.description: "Opens the help: where to put each type of microphone."
                        text: "Placement guide"

                        onClicked: page.desktop.show_help("microphone")
                    }
                }
            }
        }

        Gap {
            size: 16
        }

        Panel {
            objectName: "microphone.level"
            height: hearing.height + 2 * Theme.px(16)
            width: parent.width

            Column {
                id: hearing

                spacing: Theme.px(12)
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)
                y: Theme.px(16)

                Item {
                    height: Math.max(says.height, buttons.height)
                    width: parent.width

                    Statement {
                        id: says

                        anchors.left: parent.left
                        anchors.right: buttons.left
                        anchors.rightMargin: Theme.px(16)
                        anchors.verticalCenter: parent.verticalCenter
                        message: page.microphone.message
                    }

                    Row {
                        id: buttons

                        anchors.right: parent.right
                        spacing: Theme.px(4)

                        Push {
                            enabled: page.microphone.state !== "busy"
                            look: "plain"
                            text: "Refresh"

                            onClicked: page.actions.refresh_microphones()
                        }

                        Push {
                            readonly property bool on: page.microphone.state === "on"

                            enabled: page.microphone.state !== "busy"
                            text: on ? "Stop listening" : page.microphone.can_retry ? "Try again" : "Start listening"
                            visible: !page.noneReal || page.microphone.virtual.some(m => m.chosen)

                            onClicked: on ? page.actions.stop_microphone() : page.actions.start_microphone()
                        }
                    }
                }

                Statement {
                    message: ({
                            "mark": "unknown",
                            "fact": "",
                            "text": page.microphone.hint
                        })
                    small: true
                    visible: page.microphone.hint !== ""
                    width: parent.width
                }

                LevelBar {
                    highest: page.microphone.highest ?? -1
                    level: page.microphone.level ?? 0
                    width: parent.width
                }

                Row {
                    spacing: Theme.px(16)
                    visible: page.microphone.kind === "measurement"
                    width: parent.width

                    CalibrationButton {
                        id: choose

                        onChosen: file => page.actions.load_calibration(file)
                    }

                    Small {
                        anchors.verticalCenter: choose.verticalCenter
                        text: page.microphone.calibration ? `In use: ${page.microphone.calibration}` : "This file comes with the microphone and corrects its levels at every frequency."
                        width: parent.width - choose.width - parent.spacing
                    }
                }

                TickRow {
                    text: "The input volume in Windows is set to 100%"
                    ticked: page.microphone.volume_confirmed
                    visible: page.microphone.kind === "measurement"
                    width: parent.width
                    x: -Theme.px(16)

                    onToggledTo: on => page.actions.confirm_volume(on)

                    Words {
                        anchors.verticalCenter: parent.verticalCenter
                        text: "The input volume in Windows is set to 100%"
                        x: Theme.px(52)
                    }
                }
            }
        }

        Gap {
            size: 16
        }

        Panel {
            id: position

            // With large text, the button goes below the words.
            readonly property bool narrow: width < 3 * press.width

            height: (narrow ? place.height + Theme.px(12) + press.height : Math.max(place.height, press.height)) + 2 * Theme.px(14)
            visible: !page.noneReal
            width: parent.width

            Column {
                id: place

                spacing: Theme.px(6)
                width: parent.width - 2 * Theme.px(16) - (position.narrow ? 0 : press.width + Theme.px(16))
                x: Theme.px(16)
                y: Theme.px(14)

                Words {
                    id: heading

                    Accessible.focusable: true
                    Accessible.role: Accessible.Heading
                    activeFocusOnTab: activeFocus
                    strong: true
                    text: "Check the position (optional)"
                    width: parent.width
                }

                Repeater {
                    model: page.check.messages.length

                    Statement {
                        required property int index

                        message: page.check.messages[index] ?? page.nothing
                        width: place.width
                    }
                }

                // First, as the end of the panel can be below the window.
                Statement {
                    message: ({
                            "mark": "unknown",
                            "fact": "",
                            "text": page.check.next.note
                        })
                    visible: page.check.next.note !== ""
                    width: parent.width
                }

                Words {
                    color: Theme.ink2
                    text: page.check.text
                    visible: text !== ""
                    width: parent.width
                }
            }

            Push {
                id: press

                Accessible.description: [page.check.text, page.check.next.note].filter(t => t).join(" ")
                anchors.right: parent.right
                anchors.rightMargin: Theme.px(16)
                enabled: page.check.next.enabled
                text: page.check.next.label
                y: Theme.px(14) + (position.narrow ? place.height + Theme.px(12) : 0)

                onClicked: page.actions.check_position()
            }
        }
    }

    Column {
        visible: page.checking
        width: parent.width

        Title {
            id: now

            text: page.checking ? page.check.title : ""
        }

        Gap {
            size: 8
        }

        Lead {
            id: doing

            text: page.checking ? page.check.text : ""
        }

        Gap {}

        PlacePanel {
            alone: true
            place: page.check.place ?? null
            visible: page.check.place ? true : false
            width: parent.width

            onCheck: {
                page.actions.check_place();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        CheckPanel {
            check: page.shown.check ?? null
            heard: page.shown.heard ?? null
            spare: page.viewHeight - Theme.px(396) - doing.height
            visible: page.hears
            width: parent.width

            onPositioned: {
                page.actions.check_place();
                now.forceActiveFocus(Qt.OtherFocusReason);
            }
        }

        Panel {
            height: level.height + 2 * Theme.px(16)
            visible: !page.check.place && !page.hears
            width: parent.width

            LevelBar {
                id: level

                highest: page.microphone.highest ?? -1
                level: page.microphone.level ?? 0
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)
                y: Theme.px(16)
            }
        }
    }
}
