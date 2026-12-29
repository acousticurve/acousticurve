pragma ComponentBehavior: Bound

import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var fans: shown.fans
    readonly property var nothing: ({
            "mark": "none",
            "fact": "",
            "text": ""
        })

    goBack: () => actions.back()
    note: fans.next.note
    opening: title

    footer: Push {
        enabled: page.fans.next.enabled
        look: "primary"
        text: page.fans.next.label

        onClicked: page.actions.show_next()
    }

    Title {
        id: title

        text: "Which fans do you want to test?"
    }

    Gap {
        size: 8
    }

    Lead {
        text: "The selected fans stop for minutes at a time while each one is tested from slow to fast."
    }

    Gap {
        size: page.fans.warning ? 16 : 24
    }

    Notice {
        message: page.fans.warning ?? page.nothing
        visible: page.fans.warning ? true : false
        width: parent.width
    }

    Gap {
        size: 16
        visible: page.fans.warning ? true : false
    }

    Question {
        answer: page.fans.water
        message: page.fans.pump_note ?? page.nothing
        no: "No, air-cooled"
        visible: page.fans.pump_note ? true : false
        width: parent.width
        yes: "Yes, water-cooled"

        onAnswered: answer => page.actions.answer_water(answer)
    }

    Gap {
        size: 16
        visible: page.fans.pump_note ? true : false
    }

    Panel {
        height: rows.height + 2
        width: parent.width

        Column {
            id: rows

            width: parent.width - 2
            x: 1
            y: 1

            Words {
                bottomPadding: Theme.px(16)
                color: Theme.ink2
                text: "No fans to show. FanControl lists the fans it can control."
                topPadding: Theme.px(16)
                visible: page.fans.fans.length + page.fans.maybe_pumps.length === 0
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)
            }

            Repeater {
                model: page.fans.fans.length

                FanChoice {
                    required property int index

                    fan: page.fans.fans[index] ?? ({})
                    width: rows.width

                    onToggledTo: on => page.actions.tick_fan(fan.identifier, on)
                }
            }

            Rectangle {
                color: Theme.line
                height: 1
                visible: page.fans.fans.length > 0 && page.fans.maybe_pumps.length > 0
                width: parent.width
            }

            Column {
                bottomPadding: Theme.px(8)
                topPadding: Theme.px(12)
                visible: page.fans.maybe_pumps.length > 0
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)

                Words {
                    color: Theme.humtext
                    strong: true
                    text: "Possible pumps"
                }

                Small {
                    text: "A pump must keep running, so these are not selected. Only select one if you are sure it is a fan."
                    width: parent.width
                }
            }

            Repeater {
                model: page.fans.maybe_pumps.length

                FanChoice {
                    required property int index

                    fan: page.fans.maybe_pumps[index] ?? ({})
                    width: rows.width

                    onToggledTo: on => page.actions.tick_fan(fan.identifier, on)
                }
            }

            Rectangle {
                color: Theme.line
                height: 1
                visible: page.fans.unused !== ""
                width: parent.width
            }

            Column {
                bottomPadding: Theme.px(10)
                spacing: Theme.px(4)
                topPadding: Theme.px(10)
                visible: page.fans.unused !== ""
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)

                Small {
                    text: page.fans.unused
                    width: parent.width
                }

                LinkButton {
                    sign: "right"
                    text: "What this means"
                    visible: page.fans.explained_in !== ""

                    onClicked: page.desktop.show_help(page.fans.explained_in)
                }
            }
        }
    }

    HeatPanel {
        heat: page.fans.heat
        title: "Overheat protection"
        visible: page.fans.heat.length > 0
        width: parent.width
    }
}
