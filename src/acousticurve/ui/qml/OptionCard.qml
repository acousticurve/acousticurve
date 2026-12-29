pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: card

    required property var option
    readonly property real wanted: words.height + 2 * Theme.px(14)

    Accessible.checkable: true
    Accessible.checked: option.chosen
    Accessible.name: [option.name, option.tag, option.text, ...option.facts].filter(t => t).map(t => t.replace(/\.$/, "")).join(". ")
    Accessible.role: Accessible.RadioButton

    background: Rectangle {
        border.color: card.option.chosen ? Theme.accent : Theme.line
        border.pixelAligned: false
        border.width: card.option.chosen ? 1.5 : 1
        color: card.option.chosen ? Theme.wash : card.hovered && card.enabled ? Theme.raised : Theme.surface
        radius: Theme.panelRadius
    }
    contentItem: Item {
        Rectangle {
            id: mark

            border.color: card.option.chosen ? Theme.accent : Theme.control
            border.pixelAligned: false
            border.width: card.option.chosen ? 5 : 1.5
            color: Theme.surface
            height: width
            radius: width / 2
            width: Theme.px(18)
            x: Theme.px(16)
            y: words.y + Theme.px(2)
        }

        Column {
            id: words

            anchors.left: mark.right
            anchors.leftMargin: Theme.px(12)
            anchors.right: parent.right
            anchors.rightMargin: Theme.px(16)
            y: Theme.px(14)

            Flow {
                spacing: Theme.px(8)
                width: parent.width

                Words {
                    strong: true
                    text: card.option.name
                }

                Small {
                    color: Theme.accent
                    height: Theme.type(22)
                    strong: true
                    text: card.option.tag
                    verticalAlignment: Text.AlignVCenter
                    visible: text !== ""
                }
            }

            Small {
                text: card.option.text
                width: parent.width
            }

            Repeater {
                model: card.option.facts.length

                Small {
                    required property int index

                    color: Theme.ink
                    font.features: ({
                            "tnum": 1
                        })
                    strong: index === 0
                    text: Theme.whole(card.option.facts[index] ?? "")
                    topPadding: Theme.px(index === 0 ? 8 : 0)
                    width: parent?.width ?? 0
                }
            }
        }
    }

    Keys.onEnterPressed: click()
    Keys.onReturnPressed: click()

    FocusRing {
        shown: card.visualFocus
    }
}
