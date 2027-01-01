pragma ComponentBehavior: Bound

import QtQuick

// One of the rows is selected, and below it is what people can do with it.
Panel {
    id: list

    required property var saved
    readonly property var entries: saved.rows
    readonly property bool noneChosen: saved.chosen === ""

    signal chosen(string key)
    signal opens(string key)
    signal renames(string key, string name)
    signal asksToUse(bool asks)
    signal uses(string key)
    signal saysOfFans(bool same)

    // The row that people have just selected. Only then may the page move.
    signal revealed(Item row)

    // Arrows move the choice, as in every list of which only one can be chosen.
    function go(place: real) {
        const next = Math.max(0, Math.min(entries.length - 1, place));
        (repeater.itemAt(next) as SavedEntry).row.forceActiveFocus(Qt.TabFocusReason);
        choose(entries[next].key);
    }

    function choose(key: string) {
        chosen(key);
        settling.restart();
        rows.forceLayout();
    }

    Timer {
        id: settling

        // Until what opens in one row and closes in another has its height.
        interval: 200
    }

    Accessible.name: "Saved results"
    Accessible.role: Accessible.Grouping
    implicitHeight: rows.height + 2 * Theme.px(4)

    Column {
        id: rows

        width: parent.width - 2 * Theme.px(4)
        x: Theme.px(4)
        y: Theme.px(4)

        Repeater {
            id: repeater

            // Only their number, so that a new mark does not make every row anew.
            model: list.entries.length

            SavedEntry {
                required property int index

                choice: isChosen ? list.saved.choice : null
                entry: list.entries[index] ?? ({})
                first: index === 0
                isChosen: entry.key === list.saved.chosen
                isStop: isChosen || (list.noneChosen && index === 0)
                width: rows.width

                onAsksToUse: asks => list.asksToUse(asks)
                onChosen: list.choose(entry.key)
                onMoves: by => list.go(Math.abs(by) === Infinity ? by : index + by)
                onHeightChanged: reveal()
                onOpens: list.opens(entry.key)
                onRenames: name => list.renames(entry.key, name)
                onSaysOfFans: same => list.saysOfFans(same)
                onUses: list.uses(entry.key)
                onYChanged: reveal()

                function reveal() {
                    if (isChosen && settling.running)
                        list.revealed(this);
                }
            }
        }
    }
}
