pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Dialogs

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var recording: shown.recording
    readonly property var nothing: ({
            "mark": "none",
            "fact": "",
            "text": ""
        })

    note: "The switch is remembered. Recording never changes a fan speed."
    opening: title

    Title {
        id: title

        text: "Record sensors"
    }

    Gap {
        size: 8
    }

    Lead {
        text: "Look up later how hot your PC was, how fast the fans were running and how much power it used."
    }

    Gap {}

    Panel {
        height: onOff.height
        width: parent.width

        TickRow {
            id: onOff

            Accessible.description: about.text
            boxAtEnd: true
            inner: what.height + 2 * Theme.px(14)
            text: "Record all sensors"
            ticked: page.recording.on
            width: parent.width

            onToggledTo: on => page.actions.record_sensors(on)

            Column {
                id: what

                width: parent.width - Theme.px(76)
                x: Theme.px(16)
                y: Theme.px(14)

                Words {
                    strong: true
                    text: "Record all sensors"
                    width: parent.width
                }

                Words {
                    id: about

                    color: Theme.ink2
                    text: "Every sensor that FanControl shows, once a second: temperatures, fan speeds, power, load and more. Also the power of each CPU core and the load of each thread, if Windows shows them."
                    width: parent.width
                }
            }
        }
    }

    Gap {
        size: 12
        visible: page.recording.message ? true : false
    }

    Notice {
        message: page.recording.message ?? page.nothing
        visible: page.recording.message ? true : false
        width: parent.width
    }

    Gap {
        size: 20
    }

    Remarks {
        notes: ["It stays on this PC, in the AcoustiCurve folder. It is never sent.", "It only records while AcoustiCurve is open. You can minimise the window.", "100 sensors take about 4 to 8 MB in 24 hours. After 10 days, only the average, lowest and highest value of every 5 minutes are kept."]
        width: parent.width
    }

    Gap {}

    Heading {
        text: "Your recording"
    }

    Gap {
        size: 12
    }

    Panel {
        height: kept.height
        width: parent.width

        Column {
            id: kept

            width: parent.width

            SettingRow {
                first: true
                help: page.recording.kept
                name: "Space on your disk"
                width: parent.width

                Push {
                    text: "Show folder"

                    onClicked: page.desktop.show_folder()
                }
            }

            SettingRow {
                help: page.recording.waits || "For Excel and other programs. One column per sensor, in your local time."
                name: "Export as CSV"
                width: parent.width

                Row {
                    spacing: Theme.px(12)

                    Choice {
                        Accessible.name: "What to export"
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: page.recording.can_change
                        options: [
                            {
                                "value": "hour",
                                "label": "Last hour"
                            },
                            {
                                "value": "day",
                                "label": "Last 24 hours"
                            },
                            {
                                "value": "readings",
                                "label": "Every reading"
                            },
                            {
                                "value": "averages",
                                "label": "5-minute averages"
                            }
                        ]
                        value: page.recording.period
                        width: Theme.px(190)

                        onChosen: value => page.actions.choose_period(value)
                    }

                    Push {
                        anchors.verticalCenter: parent.verticalCenter
                        enabled: page.recording.can_change || page.recording.exporting
                        text: page.recording.exporting ? "Stop" : "Export"

                        onClicked: {
                            if (page.recording.exporting)
                                page.actions.stop_export();
                            else
                                files.active = true;
                        }
                    }
                }
            }

            SettingRow {
                help: page.recording.point ? "Numbers like 45.3, with a comma between the columns, for programs that expect that. Excel on this PC can misread them." : page.recording.numbers
                name: "Numbers in the file"
                visible: page.recording.numbers !== ""
                width: parent.width

                Choice {
                    Accessible.name: "Numbers in the file"
                    options: [
                        {
                            "value": "windows",
                            "label": "As in Windows"
                        },
                        {
                            "value": "point",
                            "label": "Point and comma"
                        }
                    ]
                    value: page.recording.point ? "point" : "windows"
                    width: Theme.px(190)

                    onChosen: value => page.actions.choose_point(value === "point")
                }
            }

            SettingRow {
                help: page.recording.asks_delete ? "Delete everything that was recorded? You can't undo this." : "Your results and settings are kept."
                name: "Delete the recording"
                width: parent.width

                Row {
                    spacing: Theme.px(12)

                    Push {
                        text: "Keep"
                        visible: page.recording.asks_delete

                        onClicked: page.actions.ask_to_delete(false)
                    }

                    Push {
                        Accessible.description: page.recording.asks_delete ? "You can't undo this." : ""
                        enabled: page.recording.can_change
                        look: page.recording.asks_delete ? "stop" : ""
                        text: page.recording.asks_delete ? "Delete everything" : "Delete"

                        onClicked: {
                            if (page.recording.asks_delete)
                                page.actions.delete_sensors();
                            else
                                page.actions.ask_to_delete(true);
                        }
                    }
                }
            }
        }
    }

    Gap {
        size: 12
        visible: page.recording.exporting || (page.recording.news ? true : false)
    }

    Notice {
        message: page.recording.exporting ? ({
                "mark": "unknown",
                "fact": "",
                "text": "Exporting. Several days can take a few minutes."
            }) : page.recording.news ?? page.nothing
        visible: page.recording.exporting || (page.recording.news ? true : false)
        width: parent.width
    }

    Gap {
        size: 12
        visible: page.recording.file !== ""
    }

    Push {
        text: "Show the file"
        visible: page.recording.file !== ""

        onClicked: page.desktop.show_file(page.recording.file)
    }

    Loader {
        id: files

        active: false

        sourceComponent: FileDialog {
            defaultSuffix: "csv"
            fileMode: FileDialog.SaveFile
            nameFilters: ["CSV files (*.csv)"]
            selectedFile: page.desktop.in_downloads(page.recording.file_name)
            title: "Export the recorded sensors"

            Component.onCompleted: open()
            onAccepted: {
                page.actions.export_sensors(selectedFile);
                files.active = false;
            }
            onRejected: files.active = false
        }
    }
}
