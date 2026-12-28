pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var fans: shown.fans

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
        text: "The ones that are certainly fans are ticked."
    }

    Gap {
        size: page.fans.warning ? 16 : 24
    }

    Notice {
        message: page.fans.warning ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        visible: page.fans.warning ? true : false
        width: parent.width
    }

    Gap {
        size: 16
        visible: page.fans.warning ? true : false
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

            Small {
                bottomPadding: Theme.px(10)
                text: page.fans.unused
                topPadding: Theme.px(10)
                visible: text !== ""
                width: parent.width - 2 * Theme.px(16)
                x: Theme.px(16)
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

        Grid {
            id: heat

            columnSpacing: Theme.px(32)
            columns: 3
            rowSpacing: Theme.px(16)
            width: parent.width - 2 * Theme.px(16)
            x: Theme.px(16)
            y: Theme.px(16)

            Repeater {
                model: page.fans.heat.length

                Column {
                    id: part

                    required property int index
                    readonly property var value: page.fans.heat[index] ?? ({
                            "name": "",
                            "reading": "",
                            "filled": 0,
                            "limit": 0,
                            "limit_text": "",
                            "full_names": "",
                            "warm": false
                        })

                    Accessible.description: value.full_names
                    Accessible.name: `${value.name}: ${value.reading}. ${value.limit_text}`
                    Accessible.role: Accessible.StaticText
                    ToolTip.delay: 500
                    ToolTip.text: value.full_names
                    ToolTip.visible: over.hovered && value.full_names !== ""
                    width: (heat.width - 2 * heat.columnSpacing) / 3

                    HoverHandler {
                        id: over
                    }

                    Item {
                        height: name.height
                        width: parent.width

                        Words {
                            id: name

                            Accessible.ignored: true
                            strong: true
                            text: part.value.name
                            width: parent.width - reading.width - Theme.px(8)
                        }

                        Words {
                            id: reading

                            Accessible.ignored: true
                            anchors.right: parent.right
                            color: part.value.warm ? Theme.humtext : Theme.ink
                            font.features: ({
                                    "tnum": 1
                                })
                            text: part.value.reading
                        }
                    }

                    Gap {
                        size: 8
                    }

                    Track {
                        filled: part.value.filled
                        ink: part.value.warm ? Theme.hum : Theme.data
                        limit: part.value.limit
                        width: parent.width
                    }

                    Gap {
                        size: 12
                    }

                    Small {
                        Accessible.ignored: true
                        text: part.value.limit_text
                        width: parent.width
                    }
                }
            }
        }
    }
}
