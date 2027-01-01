import QtQuick

// A row of the settings that can be switched on and off: its name and a line of help.
TickRow {
    id: row

    required property string help

    Accessible.description: help
    boxAtEnd: true
    inner: words.height + 2 * Theme.px(14)

    Column {
        id: words

        width: parent.width - Theme.px(76)
        x: Theme.px(16)
        y: Theme.px(14)

        Words {
            strong: true
            text: row.text
            width: parent.width
        }

        Words {
            color: Theme.ink2
            text: row.help
            width: parent.width
        }
    }
}
