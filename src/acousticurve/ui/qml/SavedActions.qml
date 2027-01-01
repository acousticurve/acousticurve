pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

// What people can do with the saved result that they selected.
Item {
    id: panel

    required property var choice
    readonly property var use: choice.use ?? ({})
    readonly property var open: choice.open ?? ({})
    readonly property string key: choice.key ?? ""
    readonly property string named: choice.name ?? ""
    readonly property string why: open.note || use.note || ""

    signal opens
    signal renames(string name)
    signal asksToUse(bool asks)
    signal uses
    signal saysOfFans(bool same)

    implicitHeight: parts.height + Theme.px(16)

    onNamedChanged: field.text = named

    Column {
        id: parts

        spacing: Theme.px(12)
        width: parent.width - 2 * Theme.px(12)
        x: Theme.px(12)

        Repeater {
            model: panel.choice.messages?.length ?? 0

            Statement {
                required property int index

                message: panel.choice.messages[index] ?? ({})
                width: parts.width
            }
        }

        SameFans {
            asked: panel.choice.same_fans ?? null
            saidSame: panel.choice.said_same ?? ""
            width: parent.width

            onSaid: same => panel.saysOfFans(same)
        }

        Words {
            id: warning

            text: "FanControl switches to this config. Save your changes in FanControl first, or they are lost."
            visible: panel.choice.asks ?? false
            width: parent.width
        }

        Flow {
            spacing: Theme.px(12)
            width: parent.width

            Push {
                enabled: panel.open.enabled ?? false
                look: "primary"
                text: panel.open.label ?? ""
                visible: !panel.choice.asks

                onClicked: panel.opens()
            }

            Push {
                text: "Cancel"
                visible: panel.choice.asks ?? false

                onClicked: panel.asksToUse(false)
            }

            Push {
                Accessible.description: warning.visible ? warning.text : panel.use.note ?? ""
                enabled: panel.use.enabled ?? false
                look: panel.choice.asks ? "primary" : ""
                text: panel.choice.asks ? "Switch to them now" : panel.use.label ?? ""
                visible: (panel.use.label ?? "") !== ""

                onClicked: {
                    if (panel.choice.asks)
                        panel.uses();
                    else
                        panel.asksToUse(true);
                }
            }
        }

        Small {
            text: panel.why
            visible: text !== ""
            width: parent.width
        }

        Flow {
            spacing: Theme.px(12)
            width: parent.width

            Words {
                id: label

                Accessible.ignored: true
                height: field.height
                text: "Name"
                verticalAlignment: Text.AlignVCenter
            }

            TextField {
                id: field

                Accessible.name: "Name of this result"
                color: Theme.ink
                font: label.font
                height: Math.max(Theme.px(36), label.implicitHeight + Theme.px(8))
                maximumLength: 60
                placeholderText: "Such as Old case"
                placeholderTextColor: Theme.ink3
                selectByMouse: true
                selectedTextColor: Theme.surface
                selectionColor: Theme.accent
                text: panel.named
                width: Math.min(Theme.type(280), parts.width)

                background: Rectangle {
                    border.color: field.activeFocus ? Theme.accent : Theme.control
                    border.width: field.activeFocus ? 2 : 1
                    color: Theme.surface
                    radius: Theme.radius
                }

                onAccepted: panel.renames(text)
            }

            Push {
                enabled: field.text.trim() !== panel.named
                text: "Save name"

                onClicked: panel.renames(field.text)
            }
        }
    }
}
