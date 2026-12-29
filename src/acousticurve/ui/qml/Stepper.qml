pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

// A temperature that changes by one degree Celsius for each press.
SpinBox {
    id: stepper

    // What people read, in their unit.
    required property string shown
    required property int degrees
    required property string name

    signal changedTo(int degrees)

    Accessible.name: `${name}, ${shown}`
    implicitHeight: Math.max(Theme.px(36), words.implicitHeight + Theme.px(8))
    implicitWidth: 2 * Theme.px(40) + Theme.type(76)
    leftPadding: Theme.px(40)
    rightPadding: Theme.px(40)
    value: degrees

    background: Rectangle {
        border.color: Theme.control
        border.width: 1
        color: Theme.surface
        radius: Theme.radius
    }
    // What holds the keyboard, and so what a screen reader reads.
    contentItem: Item {
        Accessible.name: stepper.Accessible.name
        Accessible.role: Accessible.SpinBox

        Words {
            id: words

            Accessible.ignored: true
            anchors.centerIn: parent
            font.features: ({
                    "tnum": 1
                })
            strong: true
            text: stepper.shown
            wrapMode: Text.NoWrap
        }
    }
    down.indicator: Sign {
        can: stepper.value > stepper.from
        lit: stepper.down.hovered
        text: "\u2212"
    }
    up.indicator: Sign {
        can: stepper.value < stepper.to
        lit: stepper.up.hovered
        text: "+"
        x: stepper.width - width
    }

    onValueModified: {
        changedTo(value);
        value = Qt.binding(() => degrees);
    }

    FocusRing {
        shown: stepper.visualFocus
    }

    component Sign: Rectangle {
        id: sign

        required property string text
        required property bool can
        required property bool lit

        border.color: Theme.control
        border.width: 1
        color: lit && can ? Theme.raised : "transparent"
        height: stepper.height
        radius: Theme.radius
        width: Theme.px(36)

        Words {
            Accessible.ignored: true
            anchors.centerIn: parent
            color: sign.can ? Theme.ink : Theme.ink3
            size: 18
            strong: true
            text: sign.text
        }
    }
}
