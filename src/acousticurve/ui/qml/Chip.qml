import QtQuick

// A word or two about a row, such as "In use".
Rectangle {
    id: chip

    required property string text
    property bool warns: false

    border.color: warns ? Theme.hum : Theme.accent
    border.width: 1
    color: warns ? Theme.humwash : Theme.wash
    implicitHeight: word.height + 2 * Theme.px(2)
    implicitWidth: word.implicitWidth + 2 * Theme.px(8)
    radius: Theme.px(6)

    Small {
        id: word

        Accessible.ignored: true
        color: chip.warns ? Theme.humtext : Theme.ink
        text: chip.text
        wrapMode: Text.NoWrap
        x: Theme.px(8)
        y: Theme.px(2)
    }
}
