import QtQuick

Column {
    id: promise

    required property string sign
    required property string title
    required property string text

    spacing: Theme.px(4)

    Row {
        spacing: Theme.px(8)

        Icon {
            color: Theme.accent
            name: promise.sign
        }

        Words {
            strong: true
            text: promise.title
            width: promise.width - Theme.px(28)
        }
    }

    Words {
        color: Theme.ink2
        text: promise.text
        width: parent.width
    }
}
