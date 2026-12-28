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
                "freqs": [],
                "now_db": [],
                "peak_freqs": [],
                "peak_db": [],
                "limits": [-100, 0],
                "tones": []
            })
        name: `Background noise and the fans at full speed, by frequency. ${heard.sound?.text ?? ""}`
        second: "Background noise, fans stopped"
        width: parent.width
    }
}
