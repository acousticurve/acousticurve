pragma ComponentBehavior: Bound

import QtQuick

// The steps on the left, and below them who controls the fans.
Rectangle {
    id: rail

    required property var shown
    required property var actions
    required property var desktop
    readonly property var status: shown.status
    // On a very small screen, only the Start page and Settings say it.
    readonly property bool tellsOfUpdate: shown.updates.found !== "" && height >= Theme.px(600)
    // Such as 1366x768 at 150%: who controls the fans has to be in sight there too.
    readonly property bool low: height < Theme.px(tellsOfUpdate ? 690 : 600)

    color: Theme.rail

    Rectangle {
        anchors.right: parent.right
        color: Theme.line
        height: parent.height
        width: 1
    }

    Sheet {
        anchors.bottomMargin: Theme.px(12)
        anchors.fill: parent
        anchors.leftMargin: Theme.px(12)
        anchors.rightMargin: Theme.px(13)
        anchors.topMargin: Theme.px(rail.low ? 12 : 20)
        clip: scroll.contentHeight > scroll.height
        color: Theme.rail

        Flickable {
            id: scroll

            anchors.fill: parent
            boundsBehavior: Flickable.StopAtBounds
            contentHeight: Math.max(height, steps.implicitHeight + always.implicitHeight)

            Column {
                id: steps

                width: scroll.width

                Row {
                    bottomPadding: Theme.px(rail.low ? 10 : 22)
                    leftPadding: Theme.px(8)
                    spacing: Theme.px(10)

                    Logo {
                        anchors.verticalCenter: name.verticalCenter
                    }

                    Words {
                        id: name

                        size: 16
                        line: 24
                        strong: true
                        text: "AcoustiCurve"
                    }
                }

                Repeater {
                    model: rail.shown.rail.length

                    Column {
                        id: place

                        required property int index
                        readonly property var step: rail.shown.rail[index] ?? ({})
                        readonly property bool begins: step.group !== rail.shown.rail[index - 1]?.group

                        width: steps.width

                        Small {
                            bottomPadding: Theme.px(4)
                            color: Theme.ink3
                            leftPadding: Theme.px(8)
                            text: place.step.group ?? ""
                            topPadding: Theme.px(place.index === 0 ? 0 : rail.low ? 8 : 16)
                            visible: place.begins && text !== ""
                        }

                        NavItem {
                            current: place.step.state === "current"
                            done: place.step.state === "done"
                            enabled: place.step.enabled ?? false
                            low: rail.low
                            running: place.step.running ?? false
                            text: place.step.label ?? ""
                            width: place.width

                            onClicked: rail.actions.show(place.step.page)
                        }
                    }
                }
            }

            Column {
                id: always

                width: scroll.width
                y: scroll.contentHeight - height

                NavItem {
                    current: rail.shown.page === "live"
                    low: rail.low
                    sign: "wave"
                    text: "Live spectrum"
                    width: always.width

                    onClicked: rail.actions.show("live")
                }

                NavItem {
                    alert: rail.shown.recording_alert
                    current: rail.shown.page === "recording"
                    low: rail.low
                    sign: "clock"
                    text: "Record sensors"
                    width: always.width

                    onClicked: rail.actions.show("recording")
                }

                NavItem {
                    current: rail.shown.page === "saved"
                    enabled: !rail.shown.testing
                    low: rail.low
                    sign: "folder"
                    text: "Saved results"
                    width: always.width

                    onClicked: rail.actions.show("saved")
                }

                NavItem {
                    current: rail.shown.page === "settings"
                    enabled: !rail.shown.testing
                    low: rail.low
                    sign: "gear"
                    text: "Settings"
                    width: always.width

                    onClicked: rail.actions.show("settings")
                }

                Small {
                    bottomPadding: Theme.px(4)
                    leftPadding: Theme.px(8)
                    text: `Connected: ${rail.shown.assistants.connected}`
                    topPadding: Theme.px(rail.low ? 4 : 8)
                    visible: rail.shown.assistants.connected !== ""
                    width: always.width
                }

                Item {
                    height: Theme.px(rail.low ? 4 : 8)
                    visible: newer.visible
                    width: 1
                }

                UpdateLine {
                    id: newer

                    desktop: rail.desktop
                    small: true
                    updates: rail.shown.updates
                    visible: rail.tellsOfUpdate
                    width: always.width - 2 * Theme.px(8)
                    x: Theme.px(8)
                }

                Item {
                    height: Theme.px(12)
                    width: 1
                }

                Rectangle {
                    color: Theme.line
                    height: 1
                    width: always.width
                }

                Column {
                    Accessible.name: [heading.text, sentence.text, rail.status.detail, rail.status.too_warm].filter(t => t).join(". ")
                    Accessible.role: Accessible.StaticText
                    leftPadding: Theme.px(8)
                    spacing: Theme.px(2)
                    topPadding: Theme.px(12)
                    width: always.width

                    Small {
                        id: heading

                        Accessible.ignored: true
                        text: "Your fans"
                    }

                    Row {
                        spacing: Theme.px(8)

                        Rectangle {
                            id: lamp

                            readonly property bool test: rail.status.lamp === "test"

                            anchors.verticalCenter: sentence.verticalCenter
                            color: test ? Theme.accent : rail.status.lamp === "lost" ? Theme.danger : rail.status.lamp === "looking" ? Theme.control : Theme.ok
                            height: width
                            opacity: beat.low ? 0.35 : 1
                            radius: width / 2
                            width: Theme.px(8)

                            Beat {
                                id: beat

                                running: lamp.test && Theme.motion
                            }
                        }

                        Words {
                            id: sentence

                            Accessible.ignored: true
                            strong: true
                            text: rail.status.text
                            width: Math.min(implicitWidth, always.width - Theme.px(24))
                        }
                    }

                    Small {
                        Accessible.ignored: true
                        font.features: ({
                                "tnum": 1
                            })
                        text: rail.status.detail
                        visible: text !== ""
                        width: always.width - Theme.px(8)
                    }

                    Row {
                        spacing: Theme.px(6)
                        topPadding: Theme.px(2)
                        visible: rail.status.too_warm !== ""

                        Icon {
                            color: Theme.humtext
                            name: "heat"
                            size: 16
                            y: Theme.px(3)
                        }

                        Small {
                            Accessible.ignored: true
                            color: Theme.humtext
                            strong: true
                            text: rail.status.too_warm
                            width: Math.min(implicitWidth, always.width - Theme.px(30))
                        }
                    }
                }
            }
        }
    }
}
