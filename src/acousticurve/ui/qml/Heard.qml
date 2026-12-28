import QtQuick

// The room and the fans at full speed, as the test heard them.
Column {
    id: heard

    required property var sound

    Gap {}

    Heading {
        text: "What the microphone heard"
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
        first: "Ticked fans at full speed"
        live: heard.sound ?? ({
                "freqs": [],
                "now_db": [],
                "peak_freqs": [],
                "peak_db": [],
                "limits": [-100, 0],
                "tones": []
            })
        name: `The room and the fans at full speed, by pitch. ${heard.sound?.text ?? ""}`
        second: "Your room, with them off"
        width: parent.width
    }
}
