import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var microphone: shown.microphone

    note: "Changes are saved at once."
    opening: title

    Title {
        id: title

        text: "Settings"
    }

    Gap {}

    Heading {
        text: "Display"
    }

    Gap {
        size: 12
    }

    Panel {
        height: display.height
        width: parent.width

        Column {
            id: display

            width: parent.width

            SettingRow {
                first: true
                help: "Celsius, Fahrenheit, or whatever FanControl uses."
                name: "Temperatures"
                width: parent.width

                Choice {
                    Accessible.name: "Temperatures"
                    options: [
                        {
                            "value": "same",
                            "label": "Same as FanControl"
                        },
                        {
                            "value": "celsius",
                            "label": "Celsius"
                        },
                        {
                            "value": "fahrenheit",
                            "label": "Fahrenheit"
                        }
                    ]
                    value: page.shown.unit
                    width: Theme.px(200)

                    onChosen: value => page.actions.choose_unit(value)
                }
            }

            SettingRow {
                help: "Light, dark, or whatever Windows uses."
                name: "Colours"
                width: parent.width

                Choice {
                    Accessible.name: "Colours"
                    options: [
                        {
                            "value": "windows",
                            "label": "Same as Windows"
                        },
                        {
                            "value": "light",
                            "label": "Light"
                        },
                        {
                            "value": "dark",
                            "label": "Dark"
                        }
                    ]
                    value: page.shown.colours
                    width: Theme.px(200)

                    onChosen: value => page.actions.choose_colours(value)
                }
            }
        }
    }

    Gap {}

    Heading {
        text: "Measurement microphone"
    }

    Gap {
        size: 12
    }

    Panel {
        height: measurement.height
        width: parent.width

        Column {
            id: measurement

            width: parent.width

            SettingRow {
                first: true
                help: `${page.microphone.calibration ?? "None"}. It comes with the microphone, and makes its levels right at every pitch.`
                name: "Calibration file"
                width: parent.width

                CalibrationButton {
                    Accessible.name: "Choose calibration file"
                    text: "Choose file"

                    onChosen: file => page.actions.load_calibration(file)
                }
            }

            Rectangle {
                color: Theme.line
                height: 1
                width: parent.width
            }

            TickRow {
                Accessible.description: volume.text
                boxAtEnd: true
                inner: about.height + 2 * Theme.px(14)
                text: "The input volume is at 100 % in Windows"
                ticked: page.microphone.volume_confirmed
                width: parent.width

                onToggledTo: on => page.actions.confirm_volume(on)

                Column {
                    id: about

                    width: parent.width - Theme.px(76)
                    x: Theme.px(16)
                    y: Theme.px(14)

                    Words {
                        strong: true
                        text: "The input volume is at 100 % in Windows"
                        width: parent.width
                    }

                    Words {
                        id: volume

                        color: Theme.ink2
                        text: "Only then can levels be shown as estimated dB(A)."
                        width: parent.width
                    }
                }
            }
        }
    }

    Gap {}

    Heading {
        text: "Files"
    }

    Gap {
        size: 12
    }

    Panel {
        height: files.height
        width: parent.width

        Column {
            id: files

            width: parent.width

            SettingRow {
                first: true
                help: "In the folder of AcoustiCurve. Delete that folder and nothing is left behind."
                name: "Results and settings"
                width: parent.width

                Push {
                    text: "Show folder"

                    onClicked: page.desktop.show_folder()
                }
            }

            SettingRow {
                help: "One zip file for whoever helps you: the logs, and your latest result if there is one."
                name: "Something went wrong?"
                width: parent.width

                Push {
                    text: "Save a report"

                    onClicked: page.actions.open_report()
                }
            }

            SettingRow {
                help: "Free software under the GNU GPL. The window is drawn by Qt, under the GNU LGPL. Sound is never saved or sent."
                name: `AcoustiCurve ${page.shown.version}`
                width: parent.width

                Push {
                    text: "Licences"

                    onClicked: page.desktop.show_licences()
                }
            }
        }
    }
}
