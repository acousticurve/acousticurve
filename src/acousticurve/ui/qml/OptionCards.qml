pragma ComponentBehavior: Bound

import QtQuick

// Choices side by side, of which one is chosen. Below each other where that is too narrow.
Grid {
    id: cards

    required property var options
    required property string name
    readonly property real highest: {
        let most = 0;
        for (let i = 0; i < repeater.count; i++)
            most = Math.max(most, (repeater.itemAt(i) as OptionCard)?.wanted ?? 0);
        return most;
    }

    signal chosen(string key)

    // Arrows move the choice, as in every list of which only one can be chosen.
    function step(by: int) {
        const now = options.findIndex((_, i) => repeater.itemAt(i).activeFocus);
        const next = (now + by + options.length) % options.length;
        repeater.itemAt(next).forceActiveFocus(Qt.TabFocusReason);
        chosen(options[next].key);
    }

    Accessible.name: name
    Accessible.role: Accessible.Grouping
    columnSpacing: Theme.px(12)
    columns: width >= options.length * Theme.type(190) ? Math.max(1, options.length) : 1
    rowSpacing: Theme.px(12)

    Keys.onDownPressed: step(1)
    Keys.onLeftPressed: step(-1)
    Keys.onRightPressed: step(1)
    Keys.onUpPressed: step(-1)

    Repeater {
        id: repeater

        model: cards.options.length

        OptionCard {
            required property int index

            focusPolicy: option.chosen ? Qt.StrongFocus : Qt.ClickFocus
            height: cards.columns > 1 ? cards.highest : wanted
            option: cards.options[index] ?? ({
                    "key": "",
                    "name": "",
                    "tag": "",
                    "text": "",
                    "facts": [],
                    "chosen": false
                })
            width: (cards.width - (cards.columns - 1) * cards.columnSpacing) / cards.columns

            onClicked: cards.chosen(option.key)
        }
    }
}
