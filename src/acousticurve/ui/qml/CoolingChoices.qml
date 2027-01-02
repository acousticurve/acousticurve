pragma ComponentBehavior: Bound

import QtQuick

// What people choose before a cooling test, and what will happen in it.
Column {
    id: choices

    required property var cooling
    required property var actions
    required property var desktop
    // The motherboard's sensors come after all other parts.
    readonly property int boardFrom: cooling.limits.filter(row => !row.on_board).length

    Column {
        visible: choices.cooling.tests.length > 0
        width: parent.width

        Gap {}

        OptionCards {
            name: "Kind of test"
            options: choices.cooling.tests
            width: parent.width

            onChosen: key => choices.actions.choose_cooling_test(key)
        }
    }

    Column {
        objectName: "cooling.levels"
        visible: choices.cooling.levels.length > 0
        width: parent.width

        Gap {}

        Heading {
            text: "How warm may your PC get?"
        }

        Gap {
            size: 4
        }

        Words {
            color: Theme.ink2
            text: "This sets the limits of your CPU and GPU. RAM and drives have the same limits in all three."
            width: parent.width
        }

        Gap {
            size: 12
        }

        OptionCards {
            name: "How warm your PC may get"
            options: choices.cooling.levels
            width: parent.width

            onChosen: key => choices.actions.choose_level(key)
        }

        Repeater {
            model: choices.cooling.maximums.length

            Column {
                id: unknown

                required property int index
                readonly property var asked: choices.cooling.maximums[index] ?? ({
                        "part": "",
                        "message": {
                            "mark": "none",
                            "fact": "",
                            "text": ""
                        },
                        "lowest": 0,
                        "highest": 0,
                        "entered_c": null,
                        "maker": "",
                        "page": ""
                    })

                width: choices.width

                Gap {
                    size: 12
                }

                MaximumQuestion {
                    asked: unknown.asked
                    width: parent.width

                    onEntersMaximum: degrees => choices.actions.enter_maximum(unknown.asked.part, degrees)
                    onOpensPage: choices.desktop.show_maximums(unknown.asked.page)
                }
            }
        }
    }

    Column {
        visible: choices.cooling.limits.length > 0
        width: parent.width

        Gap {}

        Heading {
            text: "Temperature limits"
        }

        Gap {
            size: 4
        }

        Words {
            color: Theme.ink2
            text: "Under full load, parts can get as warm as their limits. Above a limit, the fans that cool this part speed up to 100%. If that is not enough, all fans do."
            width: parent.width
        }

        Gap {
            size: 12
        }

        LimitRows {
            from: 0
            to: choices.boardFrom
            width: parent.width
        }

        Gap {
            size: 16
            visible: board.visible
        }

        Words {
            strong: true
            text: "Sensors of your motherboard"
            visible: board.visible
            width: parent.width
        }

        Gap {
            size: 4
            visible: board.visible
        }

        Words {
            color: Theme.ink2
            text: "The test measures all of these, with or without a limit. Fans only speed up for the ones with a limit."
            visible: board.visible
            width: parent.width
        }

        Gap {
            size: 12
            visible: board.visible
        }

        LimitRows {
            id: board

            from: choices.boardFrom
            to: choices.cooling.limits.length
            visible: to > from
            width: parent.width
        }

        Gap {
            size: 16
            visible: records.visible
        }

        Panel {
            id: records

            height: everyday.height
            visible: choices.cooling.tests.length > 0
            width: parent.width

            TickRow {
                id: everyday

                Accessible.description: help.text
                inner: about.height + 2 * Theme.px(12)
                text: title.text
                ticked: choices.cooling.everyday
                width: parent.width

                onToggledTo: on => choices.actions.record_everyday(on)

                Column {
                    id: about

                    width: parent.width - x - Theme.px(16)
                    x: Theme.px(52)
                    y: Theme.px(12)

                    Words {
                        id: title

                        Accessible.ignored: true
                        strong: true
                        text: "Record normal use first (30 minutes)"
                        width: parent.width
                    }

                    Words {
                        id: help

                        Accessible.ignored: true
                        color: Theme.ink2
                        text: "Use your PC as usual. Your curves can then ignore short temperature spikes."
                        width: parent.width
                    }
                }
            }
        }
    }

    Column {
        visible: choices.cooling.steps.length > 0
        width: parent.width

        Gap {}

        Heading {
            text: choices.cooling.steps_title
        }

        Gap {
            size: 12
        }

        Repeater {
            model: choices.cooling.steps.length

            TestStep {
                required property int index

                last: index === choices.cooling.steps.length - 1
                number: index + 1
                step: choices.cooling.steps[index] ?? ({})
                width: choices.width
            }
        }

        Words {
            color: Theme.ink2
            text: choices.cooling.fans_text
            visible: text !== ""
            width: parent.width
        }

        LinkButton {
            sign: "right"
            text: "More about FanControl's settings"
            visible: choices.cooling.explained_in !== ""

            onClicked: choices.desktop.show_help(choices.cooling.explained_in)
        }
    }

    Column {
        visible: choices.cooling.sensors.length > 0
        width: parent.width

        Gap {}

        Heading {
            text: "Which sensor shows your GPU temperature?"
        }

        Gap {
            size: 4
        }

        Words {
            color: Theme.ink2
            text: "For PCs where another program or a FanControl plugin reads the GPU. The cooling test first checks it with a short GPU load."
            width: parent.width
        }

        Gap {
            size: 12
        }

        OptionCards {
            name: "GPU sensor"
            options: choices.cooling.sensors
            width: parent.width

            onChosen: key => choices.actions.choose_gpu_sensor(key)
        }
    }

    component LimitRows: Panel {
        id: list

        required property int from
        required property int to

        height: rows.height

        Column {
            id: rows

            width: parent.width

            Repeater {
                model: Math.max(0, list.to - list.from)

                SettingRow {
                    id: row

                    required property int index
                    readonly property var limit: choices.cooling.limits[list.from + index] ?? ({
                            "part": "",
                            "degrees": 0,
                            "lowest": 0,
                            "highest": 0,
                            "text": "",
                            "reading": "",
                            "can_be_removed": false,
                            "first": 0
                        })

                    first: index === 0
                    help: limit.reading
                    name: limit.part
                    width: rows.width

                    Row {
                        spacing: Theme.px(16)

                        LinkButton {
                            Accessible.name: `${text}: ${row.limit.part}`
                            anchors.verticalCenter: parent.verticalCenter
                            text: row.limit.degrees ? "Remove the limit" : "Set a limit"
                            visible: row.limit.can_be_removed || !row.limit.degrees

                            onClicked: choices.actions.set_limit(row.limit.part, row.limit.degrees ? 0 : row.limit.first)
                        }

                        Stepper {
                            degrees: row.limit.degrees
                            from: row.limit.lowest
                            name: `${row.limit.part} limit`
                            shown: row.limit.text
                            to: row.limit.highest
                            visible: row.limit.degrees > 0

                            onChangedTo: degrees => choices.actions.set_limit(row.limit.part, degrees)
                        }
                    }
                }
            }
        }
    }
}
