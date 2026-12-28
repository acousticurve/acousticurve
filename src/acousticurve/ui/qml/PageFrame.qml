import QtQuick
import QtQuick.Controls.Basic

// Every page: its content, which scrolls, and a footer, which does not.
Item {
    id: frame

    default property alias content: column.data
    property alias footer: buttons.data
    // Gets the keyboard when the page opens, so that a screen reader begins there.
    property Item title: null
    // What Back does, or null for a page without it.
    property var goBack: null
    property string note: ""
    // The note explains the button beside it, rather than the page.
    property bool noteAtButton: goBack !== null
    readonly property int side: Theme.px(width < 780 ? 24 : 40)
    readonly property int columnWidth: Math.min(Theme.px(960), width - 2 * side)

    Flickable {
        id: scroll

        // Tab can go to something outside the visible part.
        readonly property Item focused: Window.activeFocusItem

        boundsBehavior: Flickable.StopAtBounds
        clip: true
        contentHeight: column.height + 2 * Theme.px(32)
        height: frame.height - foot.height
        width: frame.width

        ScrollBar.vertical: ScrollBar {
            policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
        }

        onFocusedChanged: {
            for (let item = focused; item; item = item.parent) {
                if (item !== column)
                    continue;
                const place = focused.mapToItem(column, 0, 0).y + column.y;
                const margin = Theme.px(16);
                if (place - margin < contentY)
                    contentY = Math.max(0, place - Theme.px(60));
                else if (place + focused.height + margin > contentY + height)
                    contentY = Math.min(contentHeight - height, place + focused.height + margin - height);
                return;
            }
        }

        Column {
            id: column

            width: frame.columnWidth
            x: (frame.width - width) / 2
            y: Theme.px(32)
        }
    }

    Item {
        id: foot

        anchors.bottom: parent.bottom
        height: Math.max(Theme.px(40), buttons.height, reason.height) + 2 * Theme.px(12) + 1
        width: parent.width

        Rectangle {
            color: Theme.line
            height: 1
            width: parent.width
        }

        Item {
            height: parent.height - 1
            width: frame.columnWidth
            x: (parent.width - width) / 2
            y: 1

            Push {
                id: back

                anchors.verticalCenter: parent.verticalCenter
                look: "plain"
                text: "Back"
                visible: frame.goBack !== null
                x: -Theme.px(12)

                onClicked: frame.goBack()
            }

            Small {
                id: reason

                anchors.left: back.visible ? back.right : parent.left
                anchors.right: buttons.left
                anchors.rightMargin: Theme.px(16)
                anchors.verticalCenter: parent.verticalCenter
                horizontalAlignment: frame.noteAtButton ? Text.AlignRight : Text.AlignLeft
                text: frame.note
            }

            Row {
                id: buttons

                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                spacing: Theme.px(16)
            }
        }
    }
}
