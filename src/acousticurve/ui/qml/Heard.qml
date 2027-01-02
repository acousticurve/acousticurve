import QtQuick

// The room and the fans at full speed, as the test heard them.
Column {
    id: heard

    required property var sound

    Gap {}

    Heading {
        text: "Frequency spectrum"
    }

    Gap {
        size: 4
    }

    Words {
        color: Theme.ink2
        text: heard.sound?.text ?? ""
        width: parent.width
    }

    Gap {
        size: 12
    }

    SoundChart {
        canClear: false
        first: "Selected fans at full speed"
        live: heard.sound ?? ({
                "now": {
                    "line": [],
                    "area": []
                },
                "peaks": {
                    "line": [],
                    "area": []
                },
                "tones": []
            })
        name: `Background noise and the fans at full speed, by frequency. ${heard.sound?.text ?? ""}`
        rows: 0
        second: "Background noise, fans stopped"
        width: parent.width
    }
}
