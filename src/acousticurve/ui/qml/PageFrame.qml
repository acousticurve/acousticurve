import QtQuick
import QtQuick.Controls.Basic

// Every page: its content, which scrolls, and a footer, which does not.
Item {
    id: frame

    default property alias content: column.data
    property alias footer: buttons.data
    // Gets the keyboard when the page opens, so that a screen reader begins there.
    property Item opening: null
    // What Back does, or null for a page without it.
    property var goBack: null
    property string note: ""
    // The note explains the button beside it, rather than the page.
    property bool noteAtButton: goBack !== null
    readonly property real viewHeight: scroll.height
    readonly property int side: Theme.px(width < 780 ? 24 : 40)
    readonly property int columnWidth: Math.min(Theme.px(960), width - 2 * side)

    function scrollBy(distance: real) {
        scroll.contentY = Math.max(0, Math.min(scroll.contentHeight - scroll.height, scroll.contentY + distance));
    }

    // All of it, or its beginning if it is higher than the page.
    function reveal(item: Item) {
        const margin = Theme.px(16);
        const place = item.mapToItem(column, 0, 0).y + column.y;
        const below = place + item.height + margin - scroll.height;
        const wanted = Math.min(place - margin, Math.max(scroll.contentY, below));
        scrollBy(wanted - scroll.contentY);
    }

    Keys.onPressed: event => {
        const step = {
            [Qt.Key_Down]: Theme.px(60),
            [Qt.Key_Up]: -Theme.px(60),
            [Qt.Key_PageDown]: scroll.height * 0.9,
            [Qt.Key_PageUp]: -scroll.height * 0.9,
            [Qt.Key_End]: scroll.contentHeight,
            [Qt.Key_Home]: -scroll.contentHeight
        }[event.key];
        event.accepted = step !== undefined;
        if (event.accepted)
            scrollBy(step);
    }

    Sheet {
        height: frame.height - foot.height
        width: frame.width
        color: Theme.canvas

        Flickable {
            id: scroll

            // Tab can go to something outside the visible part.
            readonly property Item focused: Window.activeFocusItem

            boundsBehavior: Flickable.StopAtBounds
            contentHeight: column.height + 2 * Theme.px(32)
            anchors.fill: parent

            ScrollBar.vertical: ScrollBar {
                policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            }

            onFocusedChanged: {
                if (focused === frame.opening) {
                    contentY = 0;
                    return;
                }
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
    }

    Rectangle {
        id: foot

        readonly property int margin: Theme.px(12)
        readonly property int gap: Theme.px(16)
        readonly property real backWidth: back.visible ? back.width - margin : 0
        readonly property var shown: Array.from(buttons.children).filter(button => button.visible)
        readonly property real buttonsWidth: shown.reduce((sum, button) => sum + button.width + gap, -gap)
        // With large text, the buttons go below each other, and the note goes above them.
        readonly property bool stacked: backWidth + gap + buttonsWidth > frame.columnWidth
        readonly property bool noteAbove: reason.text !== "" && backWidth + Math.min(reason.implicitWidth, Theme.type(150)) + gap + buttonsWidth > frame.columnWidth
        // Not even beside one button.
        readonly property bool backAbove: back.visible && backWidth + gap + buttons.width > frame.columnWidth
        readonly property real lowest: Math.max(Theme.px(40), buttons.height, back.visible ? back.height : 0) + (backAbove ? back.height + margin : 0)

        anchors.bottom: parent.bottom
        color: Theme.canvas
        height: (noteAbove ? reason.height + margin + lowest : Math.max(lowest, reason.height)) + 2 * margin + 1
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

                look: "plain"
                text: "Back"
                visible: frame.goBack !== null
                x: -foot.margin
                y: foot.backAbove ? buttons.y - foot.margin - height : foot.stacked ? buttons.y + buttons.height - height : buttons.y + (buttons.height - height) / 2

                onClicked: frame.goBack()
            }

            Small {
                id: reason

                horizontalAlignment: frame.noteAtButton ? Text.AlignRight : Text.AlignLeft
                text: frame.note
                width: parent.width - (foot.noteAbove ? 0 : foot.backWidth + foot.gap + buttons.width)
                x: foot.noteAbove ? 0 : foot.backWidth
                y: foot.noteAbove ? foot.margin : Math.floor((parent.height - height) / 2)
            }

            Grid {
                id: buttons

                anchors.right: parent.right
                columns: foot.stacked ? 1 : Math.max(1, foot.shown.length)
                columnSpacing: foot.gap
                horizontalItemAlignment: Grid.AlignRight
                rowSpacing: foot.margin
                verticalItemAlignment: Grid.AlignVCenter
                y: foot.noteAbove || foot.backAbove ? parent.height - foot.margin - height : (parent.height - height) / 2
            }
        }
    }
}
