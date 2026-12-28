import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var microphone: shown.microphone
    readonly property real windowHeight: Window.height
    readonly property bool noneReal: microphone.real.length === 0 && microphone.state !== "busy"

    goBack: () => actions.back()
    note: microphone.next.note
    opening: title

    footer: Push {
        enabled: page.microphone.next.enabled
        look: "primary"
        text: page.microphone.next.label

        onClicked: page.actions.show_next()
    }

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

                height: Math.min((width / 400) * 190, page.windowHeight * 0.26)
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
            }
        }
    }

    Gap {
        size: 16
    }

    Panel {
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
}
