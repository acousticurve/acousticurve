pragma ComponentBehavior: Bound

import QtQuick

// The notes at the end of a page.
Column {
    id: remarks

    required property var notes

    spacing: Theme.px(8)

    Repeater {
        model: remarks.notes.length

        Statement {
            required property int index

            ink: Theme.ink2
            message: ({
                    "mark": "unknown",
                    "fact": "",
                    "text": remarks.notes[index] ?? ""
                })
            width: remarks.width
        }
    }
}
