pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

// One test, or one config with new curves.
Item {
    id: entryItem

    required property var entry
    // What people can do with it, while it is selected.
    required property var choice
    property bool isChosen: false
    // Tab stops at it.
    property bool isStop: false
    property bool first: false
    property alias row: button

    signal chosen
    signal moves(real by)
    signal opens
    signal renames(string name)
    signal asksToUse(bool asks)
    signal uses
    signal saysOfFans(bool same)

    height: button.height + (actions.active ? actions.height : 0)

    Rectangle {
        color: Theme.line
        height: 1
        visible: !entryItem.first
        width: parent.width - 2 * Theme.px(12)
        x: Theme.px(12)
    }

    Rectangle {
        anchors.fill: parent
        anchors.topMargin: 1
        border.color: Theme.accent
        border.pixelAligned: false
        border.width: entryItem.isChosen ? 1.5 : 0
        color: entryItem.isChosen ? Theme.wash : button.hovered ? Theme.raised : "transparent"
        radius: Theme.radius
    }

    AbstractButton {
        id: button

        Accessible.checkable: true
        Accessible.checked: entryItem.isChosen
        Accessible.name: entryItem.entry.spoken ?? ""
        Accessible.role: Accessible.RadioButton
        focusPolicy: entryItem.isStop ? Qt.StrongFocus : Qt.ClickFocus
        implicitHeight: words.height + 2 * Theme.px(12)
        width: parent.width

        contentItem: Item {
            Column {
                id: words

                spacing: Theme.px(4)
                width: parent.width - 2 * Theme.px(12)
                x: Theme.px(12)
                y: Theme.px(12)

                Item {
                    height: Math.max(name.height, made.height)
                    width: parent.width

                    Words {
                        id: name

                        Accessible.ignored: true
                        strong: true
                        text: entryItem.entry.title ?? ""
                        width: parent.width - made.width - Theme.px(16)
                    }

                    Small {
                        id: made

                        Accessible.ignored: true
                        anchors.right: parent.right
                        text: entryItem.entry.made ?? ""
                        width: Math.min(implicitWidth, parent.width / 2)
                    }
                }

                Flow {
                    spacing: Theme.px(8)
                    width: parent.width

                    Repeater {
                        model: entryItem.entry.marks?.length ?? 0

                        Chip {
                            required property int index

                            text: entryItem.entry.marks[index] ?? ""
                            warns: text === "Other fans"
                        }
                    }

                    Small {
                        Accessible.ignored: true
                        text: entryItem.entry.kind ?? ""
                        topPadding: Theme.px(2)
                        visible: entryItem.entry.name ? true : false
                    }

                    Row {
                        spacing: Theme.px(6)
                        topPadding: Theme.px(2)

                        Icon {
                            readonly property string mark: entryItem.entry.state?.mark ?? ""

                            color: mark === "good" ? Theme.ok : Theme.ink2
                            name: mark === "good" ? "check" : "info"
                            size: 16
                            visible: mark === "good" || mark === "unknown"
                            y: Theme.px(3)
                        }

                        Small {
                            Accessible.ignored: true
                            text: entryItem.entry.state?.text ?? ""
                        }
                    }
                }

                Repeater {
                    model: [entryItem.entry.config, entryItem.entry.fans, entryItem.entry.limits].filter(t => t)

                    Small {
                        required property string modelData

                        Accessible.ignored: true
                        text: modelData
                        width: words.width
                    }
                }
            }
        }

        Keys.onPressed: event => {
            const by = {
                [Qt.Key_Down]: 1,
                [Qt.Key_Up]: -1,
                [Qt.Key_PageDown]: 10,
                [Qt.Key_PageUp]: -10,
                [Qt.Key_End]: Infinity,
                [Qt.Key_Home]: -Infinity
            }[event.key];
            event.accepted = by !== undefined;
            if (event.accepted)
                entryItem.moves(by);
            else if (event.key === Qt.Key_Return || event.key === Qt.Key_Enter) {
                event.accepted = true;
                click();
            }
        }
        onClicked: entryItem.chosen()

        FocusRing {
            shown: button.visualFocus
        }
    }

    Loader {
        id: actions

        active: entryItem.choice !== null && entryItem.choice !== undefined
        width: parent.width
        y: button.height

        sourceComponent: SavedActions {
            choice: entryItem.choice ?? ({})

            onAsksToUse: asks => entryItem.asksToUse(asks)
            onOpens: entryItem.opens()
            onRenames: name => entryItem.renames(name)
            onSaysOfFans: same => entryItem.saysOfFans(same)
            onUses: entryItem.uses()
        }
    }
}
