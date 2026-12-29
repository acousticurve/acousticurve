pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic

// Covers the window while people look at what an assistant asks for. Only here can they
// accept it, so all that would happen is on it.
Rectangle {
    id: veil

    required property var actions
    required property var request
    readonly property string spoken: visible ? dialog.Accessible.name : ""

    color: Qt.alpha(Theme.rail, 0.72)

    onSpokenChanged: {
        if (spoken === "")
            return;
        dialog.Accessible.announce(spoken, Accessible.Polite);
        scroll.contentY = 0;
        // Not on the button that starts something: a stray Enter must not press it.
        later.forceActiveFocus(Qt.OtherFocusReason);
    }

    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
    }

    Panel {
        id: dialog

        Accessible.name: `${veil.request?.title ?? ""}. ${veil.request?.text ?? ""}`
        Accessible.role: Accessible.Dialog
        anchors.centerIn: parent
        height: Math.min(words.height + foot.height + Theme.px(48), veil.height - Theme.px(48))
        width: Math.min(Theme.px(640), veil.width - Theme.px(48))

        Flickable {
            id: scroll

            readonly property Item focused: Window.activeFocusItem

            anchors.bottom: foot.top
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.top: parent.top
            anchors.topMargin: Theme.px(24)
            boundsBehavior: Flickable.StopAtBounds
            clip: true
            contentHeight: words.height

            ScrollBar.vertical: ScrollBar {
                policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
            }

            Column {
                id: words

                spacing: Theme.px(16)
                width: parent.width - 2 * Theme.px(24)
                x: Theme.px(24)

                Heading {
                    text: veil.request?.title ?? ""
                    width: parent.width
                }

                Words {
                    color: Theme.ink2
                    text: veil.request?.text ?? ""
                    visible: text !== ""
                    width: parent.width
                }

                Repeater {
                    model: veil.request?.messages?.length ?? 0

                    Notice {
                        required property int index

                        message: veil.request?.messages[index] ?? ({
                                "mark": "none",
                                "fact": "",
                                "text": ""
                            })
                        width: words.width
                    }
                }

                Column {
                    spacing: Theme.px(8)
                    visible: facts.count > 0
                    width: parent.width

                    Repeater {
                        id: facts

                        model: veil.request?.facts?.length ?? 0

                        Column {
                            id: fact

                            required property int index
                            readonly property var about: veil.request?.facts[index] ?? ({})

                            width: words.width

                            Words {
                                strong: true
                                text: fact.about.name ?? ""
                                width: parent.width
                            }

                            Words {
                                color: Theme.ink2
                                text: fact.about.text ?? ""
                                width: parent.width
                            }
                        }
                    }
                }

                Column {
                    visible: steps.count > 0
                    width: parent.width

                    Words {
                        bottomPadding: Theme.px(8)
                        strong: true
                        text: "What happens"
                        width: parent.width
                    }

                    Repeater {
                        id: steps

                        model: veil.request?.steps?.length ?? 0

                        TestStep {
                            required property int index

                            last: index === steps.count - 1
                            number: index + 1
                            step: veil.request?.steps[index] ?? ({})
                            width: words.width
                        }
                    }
                }
            }
        }

        Item {
            id: foot

            Keys.onDownPressed: scroll.contentY = Math.min(Math.max(0, scroll.contentHeight - scroll.height), scroll.contentY + Theme.px(60))
            Keys.onUpPressed: scroll.contentY = Math.max(0, scroll.contentY - Theme.px(60))
            anchors.bottom: parent.bottom
            height: buttons.height + (reason.visible ? reason.height + Theme.px(8) : 0) + 2 * Theme.px(16)
            width: parent.width

            Rectangle {
                color: Theme.line
                height: 1
                width: parent.width
            }

            Small {
                id: reason

                horizontalAlignment: Text.AlignRight
                text: veil.request?.accept.note ?? ""
                visible: text !== ""
                width: parent.width - 2 * Theme.px(24)
                x: Theme.px(24)
                y: Theme.px(16)
            }

            Row {
                id: buttons

                anchors.bottom: parent.bottom
                anchors.bottomMargin: Theme.px(16)
                anchors.right: parent.right
                anchors.rightMargin: Theme.px(24)
                spacing: Theme.px(12)

                Push {
                    id: later

                    anchors.verticalCenter: parent.verticalCenter
                    look: "plain"
                    text: "Not now"

                    onClicked: veil.actions.hide_request()
                }

                Push {
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Decline"

                    onClicked: veil.actions.decline_request(veil.request.number)
                }

                Push {
                    enabled: veil.request?.accept.enabled ?? false
                    look: "primary"
                    text: veil.request?.accept.label ?? ""

                    onClicked: veil.actions.accept_request(veil.request.number)
                }
            }
        }
    }
}
