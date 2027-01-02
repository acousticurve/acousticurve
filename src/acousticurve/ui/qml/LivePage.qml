import QtQuick

PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var live: shown.live
    readonly property bool on: live.state === "on"

    note: "For information only. The sound test does not need this page."
    opening: title

    Title {
        id: title

        text: "Live microphone spectrum"
    }

    Gap {
        size: 8
    }

    Lead {
        text: "A humming fan shows up as a tall, narrow peak that moves when the fan changes speed."
    }

    Notice {
        message: page.live.message ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        visible: page.live.message ? true : false
        width: parent.width
    }

    Gap {}

    SoundChart {
        objectName: "live.spectrum"
        live: page.live
        visible: page.on
        width: parent.width

        onCleared: page.actions.reset_peaks()
    }

    Panel {
        height: off.height + 2 * Theme.px(48)
        visible: !page.on
        width: parent.width

        Column {
            id: off

            spacing: Theme.px(12)
            width: parent.width - 2 * Theme.px(24)
            x: Theme.px(24)
            y: Theme.px(48)

            Heading {
                text: page.live.state === "busy" ? "Starting or stopping the microphone" : "The microphone is off"
            }

            Words {
                color: Theme.ink2
                text: "Start listening to see the live spectrum. Other programs may not be able to use the microphone in the meantime."
                width: parent.width
            }

            Push {
                enabled: page.live.state === "off"
                text: "Start listening"

                onClicked: page.actions.start_microphone()
            }
        }
    }
}
