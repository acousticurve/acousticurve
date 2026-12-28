import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var microphone: shown.microphone

    note: "Changes are saved automatically."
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
                help: "Celsius, Fahrenheit, or the same as FanControl."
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
                help: "Light, dark, or the same as Windows."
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
                help: `${page.microphone.calibration ?? "None"}. This file comes with the microphone and corrects its levels at every frequency.`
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
                text: "The input volume in Windows is set to 100%"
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
                        text: "The input volume in Windows is set to 100%"
                        width: parent.width
                    }

                    Words {
                        id: volume

                        color: Theme.ink2
                        text: "Needed to show estimated dB(A) levels."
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
                help: "Stored in the AcoustiCurve folder. Deleting that folder removes everything."
                name: "Results and settings"
                width: parent.width

                Push {
                    text: "Show folder"

                    onClicked: page.desktop.show_folder()
                }
            }

            SettingRow {
                help: "Creates one zip file for whoever is helping you, with the logs and your latest result, if there is one."
                name: "Something went wrong?"
                width: parent.width

                Push {
                    text: "Save a report"

                    onClicked: page.actions.open_report()
                }
            }

            SettingRow {
                help: "Free software under the GNU GPL. The interface uses Qt, under the GNU LGPL. Audio is never saved or sent."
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
