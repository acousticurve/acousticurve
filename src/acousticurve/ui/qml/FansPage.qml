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
    readonly property var groups: [...new Set(fans.heat.map(part => part.group))]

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

        text: "Which fans should be tested?"
    }

    Gap {
        size: 8
    }

    Lead {
        text: "The ticked fans stand still for minutes at a time, while one after the other runs from slow to fast."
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

    Notice {
        message: page.fans.pump_note ?? page.nothing
        visible: page.fans.pump_note ? true : false
        width: parent.width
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
                text: "No fans to show. FanControl lists the fans that it can control."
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
                    text: "Could be pumps"
                }

                Small {
                    text: "A pump has to keep running, so these are left out. Tick one only if you know it is a fan."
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

    Gap {
        visible: page.fans.heat.length > 0
    }

    Heading {
        text: "Protection against heat"
        visible: page.fans.heat.length > 0
    }

    Gap {
        size: 12
        visible: page.fans.heat.length > 0
    }

    Panel {
        height: heat.height + 2 * Theme.px(16)
        visible: page.fans.heat.length > 0
        width: parent.width

        Column {
            id: heat

            spacing: Theme.px(16)
            width: parent.width - 2 * Theme.px(16)
            x: Theme.px(16)
            y: Theme.px(16)

            Repeater {
                model: page.groups.length

                Column {
                    id: group

                    required property int index
                    readonly property string kind: page.groups[index] ?? ""
                    readonly property var parts: page.fans.heat.filter(part => part.group === kind)

                    spacing: Theme.px(12)
                    width: heat.width

                    Words {
                        strong: true
                        text: group.kind
                        visible: text !== ""
                        width: parent.width
                    }

                    Grid {
                        id: grid

                        columnSpacing: Theme.px(32)
                        columns: 3
                        rowSpacing: Theme.px(16)
                        width: parent.width

                        Repeater {
                            model: group.parts.length

                            HeatPart {
                                required property int index

                                value: group.parts[index] ?? ({})
                                width: (grid.width - 2 * grid.columnSpacing) / 3
                            }
                        }
                    }
                }
            }
        }
    }
}
