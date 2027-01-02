import QtQuick

// Helps to find a better place for the microphone while the fans run at full speed.
Column {
    id: panel

    required property var place
    // Nothing comes after it, unlike in the sound test.
    property bool alone: false
    readonly property string whenGood: alone ? "If the position is good enough, the check ends and your fan settings are restored." : "If the fans are loud enough in comparison, the test continues automatically."
    readonly property string advice: place?.advice ?? ""
    readonly property bool good: place?.good ?? false

    signal check
    signal goOn

    onAdviceChanged: {
        if (visible && advice !== "")
            now.Accessible.announce(advice, Accessible.Polite);
    }

    // Apart from what was found, or people think that the app hangs.
    Notice {
        message: ({
                "mark": "unknown",
                "fact": "",
                "text": panel.place?.waits ?? ""
            })
        width: parent.width
    }

    Gap {
        size: 16
    }

    Panel {
        height: words.height + 2 * Theme.px(24)
        width: parent.width

        Column {
            id: words

            width: parent.width - 2 * Theme.px(24)
            x: Theme.px(24)
            y: Theme.px(24)

            Heading {
                id: now

                text: panel.advice
                width: parent.width
            }

            Gap {
                size: 20
            }

            Track {
                Accessible.name: `Fan noise compared with background noise: ${Math.round(100 * filled)}%. Good from ${Math.round(100 * limit)}%.`
                Accessible.role: Accessible.Indicator
                filled: panel.place?.share ?? 0
                height: Theme.px(10)
                ink: panel.good ? Theme.ok : Theme.data
                limit: panel.place?.good_from ?? 0
                width: parent.width
            }

            Gap {
                size: 12
            }

            Item {
                height: far.height
                width: parent.width

                Small {
                    id: far

                    Accessible.ignored: true
                    text: "Background noise too loud"
                    width: (panel.place?.good_from ?? 1) * parent.width - Theme.px(12)
                }

                Small {
                    Accessible.ignored: true
                    text: "Good"
                    x: (panel.place?.good_from ?? 0) * parent.width
                }
            }

            Gap {
                size: 20
            }

            Words {
                text: panel.good ? `${panel.place?.starts ?? ""} Then the fans stop while the background noise is recorded for 10 seconds. ${panel.whenGood}`.trim() : (panel.place?.starts || "Start about 30 cm to the side of the case and point the microphone at it. Keep it out of the airflow of the intake and exhaust fans.")
                width: parent.width
            }

            Gap {
                size: 8
                visible: hint.visible
            }

            Words {
                id: hint

                text: panel.place?.hint ?? ""
                visible: text !== ""
                width: parent.width
            }

            Gap {
                size: 8
                visible: other.visible
            }

            Words {
                id: other

                color: Theme.ink2
                text: "If you cannot move it, continue anyway. Quieter fans may then come out as \"Inconclusive\"."
                visible: !panel.good && (panel.place?.can_go_on ?? false)
                width: parent.width
            }

            Gap {
                size: 8
                visible: panel.alone
            }

            Words {
                color: Theme.ink2
                text: "If you cannot find a better position, press Stop the check. The sound test tells you if a position is not good enough."
                visible: panel.alone
                width: parent.width
            }

            Gap {
                size: 20
            }

            Row {
                spacing: Theme.px(12)

                Push {
                    anchors.verticalCenter: parent.verticalCenter
                    look: "primary"
                    text: "Check this position"

                    onClicked: panel.check()
                }

                Push {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Continue anyway"
                    visible: other.visible

                    onClicked: panel.goOn()
                }
            }
        }
    }
}
