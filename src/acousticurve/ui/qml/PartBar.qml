pragma ComponentBehavior: Bound

import QtQuick

// The whole test from left to right, each part as wide as the time it takes.
Item {
    id: bar

    required property string name
    required property var parts
    readonly property real gap: 4
    readonly property real room: width - gap * (parts.length - 1)
    readonly property int done: Math.round(100 * parts.reduce((sum, part) => sum + part.share * part.done, 0))

    function before(index: int): real {
        let place = 0;
        for (let i = 0; i < index; i++)
            place += parts[i].share * room + gap;
        return place;
    }

    Accessible.name: `${name}, ${done}% done`
    Accessible.role: Accessible.ProgressBar
    implicitHeight: Theme.px(16) + Theme.type(19)

    Repeater {
        model: bar.parts.length

        Item {
            id: part

            required property int index
            readonly property var value: bar.parts[index] ?? ({
                    "name": "",
                    "share": 0,
                    "done": 0,
                    "current": false
                })

            height: bar.height
            width: value.share * bar.room
            x: bar.before(index)

            Track {
                filled: part.value.done
                height: Theme.px(8)
                ink: Theme.accent
                width: parent.width
            }

            Small {
                Accessible.ignored: true
                color: part.value.current ? Theme.ink : Theme.ink2
                elide: Text.ElideRight
                strong: part.value.current
                text: part.value.name
                visible: width >= Theme.px(24)  // less has no room for a letter
                width: parent.width
                wrapMode: Text.NoWrap
                y: Theme.px(16)
            }
        }
    }
}
