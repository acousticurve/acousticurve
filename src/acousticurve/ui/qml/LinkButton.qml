import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: link

    // An arrow after the words, or before them for "back".
    property string sign: ""
    property bool small: false

    Accessible.name: text
    Accessible.role: Accessible.Button
    implicitHeight: words.implicitHeight
    implicitWidth: row.implicitWidth

    contentItem: Item {
        Row {
            id: row

            layoutDirection: link.sign === "back" ? Qt.RightToLeft : Qt.LeftToRight
            spacing: Theme.px(4)

            Words {
                id: words

                color: Theme.accent
                font.underline: link.hovered
                line: link.small ? 19 : 22
                size: link.small ? 13 : 15
                strong: true
                text: link.text
                wrapMode: Text.NoWrap
            }

            Icon {
                anchors.verticalCenter: words.verticalCenter
                color: Theme.accent
                name: link.sign
                size: 16
                visible: link.sign !== ""
            }
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: link.visualFocus
    }

    HoverHandler {
        cursorShape: Qt.PointingHandCursor
    }
}
