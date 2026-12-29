import QtQuick

// How long the test still takes, in large figures.
Column {
    id: countdown

    required property string number
    required property string unit
    readonly property string spoken: `${number} ${unit}`

    Accessible.name: spoken
    Accessible.role: Accessible.StaticText

    Words {
        Accessible.ignored: true
        anchors.right: parent.right
        font.family: Theme.titleFont
        font.features: ({
                "tnum": 1
            })
        font.letterSpacing: -0.9
        line: 44
        size: 44
        strong: true
        text: countdown.number
    }

    Words {
        Accessible.ignored: true
        anchors.right: parent.right
        color: Theme.ink2
        text: countdown.unit
    }
}
