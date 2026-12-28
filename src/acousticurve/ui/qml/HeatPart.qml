import QtQuick
import QtQuick.Controls.Basic

Column {
    id: part

    required property var value

    Accessible.description: value.full_names
    Accessible.name: `${value.name}: ${value.reading}. ${value.limit_text}`
    Accessible.role: Accessible.StaticText
    ToolTip.delay: 500
    ToolTip.text: value.full_names
    ToolTip.visible: over.hovered && value.full_names !== ""

    HoverHandler {
        id: over
    }

    Item {
        height: name.height
        width: parent.width

        Words {
            id: name

            Accessible.ignored: true
            strong: true
            text: part.value.name
            width: parent.width - reading.width - Theme.px(8)
        }

        Words {
            id: reading

            Accessible.ignored: true
            anchors.right: parent.right
            color: part.value.warm ? Theme.humtext : Theme.ink
            font.features: ({
                    "tnum": 1
                })
            text: part.value.reading
        }
    }

    Gap {
        size: 8
    }

    Track {
        filled: part.value.filled
        ink: part.value.warm ? Theme.hum : Theme.data
        limit: part.value.limit
        width: parent.width
    }

    Gap {
        size: 12
    }

    Small {
        Accessible.ignored: true
        text: part.value.limit_text
        width: parent.width
    }
}
