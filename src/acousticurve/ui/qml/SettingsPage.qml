import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    required property var desktop
    readonly property var microphone: shown.microphone
    readonly property bool assistants: shown.assistants_allowed
    readonly property var updates: shown.updates
    // What came of copying the setup.
    property var copied: null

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

            SwitchRow {
                help: "Needed to show estimated dB(A) levels."
                text: "The input volume in Windows is set to 100%"
                ticked: page.microphone.volume_confirmed
                width: parent.width

                onToggledTo: on => page.actions.confirm_volume(on)
            }
        }
    }

    Gap {}

    Heading {
        text: "AI assistants"
    }

    Gap {
        size: 12
    }

    Panel {
        height: helpers.height
        width: parent.width

        Column {
            id: helpers

            width: parent.width

            SwitchRow {
                help: "For assistants on this PC, such as Claude Code. They can read your results, fans and temperatures, and stop a test. They can ask to start a test or to save and switch curves, but you have to accept that here. What they read is sent to the company behind the assistant."
                text: "Let AI assistants connect (MCP)"
                ticked: page.assistants
                width: parent.width

                onToggledTo: on => page.actions.choose_assistants(on)
            }

            SettingRow {
                help: "Copies a command. Run it in PowerShell, then restart Claude Code. For Claude Code in WSL, see Help."
                name: "Claude Code"
                visible: page.assistants
                width: parent.width

                Push {
                    Accessible.name: "Copy setup for Claude Code"
                    text: "Copy setup"

                    onClicked: page.copied = page.desktop.copy_setup("claude-code")
                }
            }

            SettingRow {
                help: "Copies the JSON for the assistant's MCP settings, such as in Claude Desktop or Cursor."
                name: "Other assistants"
                visible: page.assistants
                width: parent.width

                Push {
                    Accessible.name: "Copy setup for other assistants"
                    text: "Copy setup"

                    onClicked: page.copied = page.desktop.copy_setup("others")
                }
            }

            SettingRow {
                help: "How to set up each assistant, and what it can and cannot do."
                name: "Help"
                width: parent.width

                Push {
                    Accessible.name: "Help for AI assistants"
                    text: "Open"

                    onClicked: page.desktop.show_help("mcp")
                }
            }
        }
    }

    Gap {
        size: 12
        visible: page.assistants && page.copied !== null
    }

    Notice {
        message: page.copied ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        visible: page.assistants && page.copied !== null
        width: parent.width
    }

    Gap {}

    Heading {
        text: "Updates"
    }

    Gap {
        size: 12
    }

    Panel {
        height: newer.height
        width: parent.width

        Column {
            id: newer

            width: parent.width

            SwitchRow {
                help: "Asks GitHub for the list of releases. Your results and sensor data are never sent. As with every website, GitHub sees the IP address of your PC."
                text: "Check for new versions once a day"
                ticked: page.updates.allowed
                width: parent.width

                onToggledTo: on => page.actions.allow_updates(on)
            }

            SettingRow {
                help: "Download it from its page on GitHub."
                name: page.updates.found
                visible: page.updates.found !== ""
                width: parent.width

                Push {
                    Accessible.description: page.updates.found
                    text: "See what's new"

                    onClicked: page.desktop.show_release(page.updates.url)
                }
            }

            SettingRow {
                help: page.updates.last
                name: `This is version ${page.shown.version}`
                width: parent.width

                // What came of it is read out, as the button stays where it is.
                onHelpChanged: Accessible.announce(help, Accessible.Polite)

                Push {
                    enabled: page.updates.can_check
                    text: "Check now"

                    onClicked: page.actions.check_for_update()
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
