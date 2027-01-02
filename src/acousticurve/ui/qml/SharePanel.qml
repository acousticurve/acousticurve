pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Dialogs

// Covers the window while people share a result: the picture as it will be, and what to do
// with it. Nothing is sent from here.
Rectangle {
    id: veil

    required property var actions
    required property var desktop
    required property var sharing
    property bool named: true
    property bool dark: Theme.dark
    // What came of the last action.
    property var said: null
    // Where the picture was saved.
    readonly property string file: said?.file ?? ""
    readonly property var chosen: sharing.cards[named ? 0 : 1] ?? null
    readonly property int margin: Theme.px(24)

    // At its own size, whatever the preview and the screen make of it. Qt multiplies the
    // size by the screen's scaling. Where that gives no whole number, the picture is drawn
    // larger, and picture.py makes it smaller.
    function draw(use: var) {
        say(null);
        const part = card.width / Screen.devicePixelRatio;
        const side = Number.isInteger(part) ? part : card.width;
        if (!card.grabToImage(result => use(result.image), Qt.size(side, side)))
            say({
                "mark": "problem",
                "fact": "The picture could not be created.",
                "text": "You can still use Copy as text."
            });
    }

    function save(place: url) {
        draw(image => say(desktop.save_picture(image, place)));
    }

    function say(what: var) {
        said = what;
        if (what)
            message.Accessible.announce(`${what.fact} ${what.text}`, Accessible.Polite);
    }

    color: Qt.alpha(Theme.rail, 0.72)

    Component.onCompleted: {
        dialog.Accessible.announce(dialog.Accessible.name, Accessible.Polite);
        copy.forceActiveFocus(Qt.OtherFocusReason);
    }
    onDarkChanged: say(null)
    onNamedChanged: say(null)

    MouseArea {
        anchors.fill: parent
        hoverEnabled: true
    }

    Panel {
        id: dialog

        readonly property int edge: Theme.px(4)

        Accessible.name: `${title.text}. ${promise.text}`
        Accessible.role: Accessible.Dialog
        anchors.centerIn: parent
        height: Math.min(inside.height, veil.height - 2 * veil.margin)
        width: Math.min(Theme.px(888), veil.width - 2 * veil.margin)

        Sheet {
            anchors.fill: parent
            // Inside the round corners, as it has none itself.
            anchors.margins: dialog.edge
            color: Theme.surface

            Flickable {
                id: scroll

                readonly property Item focused: Window.activeFocusItem

                anchors.fill: parent
                boundsBehavior: Flickable.StopAtBounds
                contentHeight: inside.height - 2 * dialog.edge

                ScrollBar.vertical: ScrollBar {
                    policy: scroll.contentHeight > scroll.height ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
                }

                onFocusedChanged: {
                    for (let item = focused; item; item = item.parent) {
                        if (item !== inside)
                            continue;
                        const place = focused.mapToItem(inside, 0, 0).y;
                        const end = place + focused.height + Theme.px(16);
                        if (place - Theme.px(16) < contentY)
                            contentY = Math.max(0, place - Theme.px(16));
                        else if (end > contentY + height)
                            contentY = Math.min(contentHeight - height, end - height);
                        return;
                    }
                }

                Item {
                    id: inside

                    height: Math.max(preview.height, choices.height) + 2 * veil.margin
                    width: dialog.width
                    x: -dialog.edge
                    y: -dialog.edge

                    Item {
                        id: preview

                        height: width
                        width: Math.min(Theme.px(440), Math.round((parent.width - 3 * veil.margin) * 0.52))
                        x: veil.margin
                        y: veil.margin

                        ShareCard {
                            id: card

                            objectName: "share.card"
                            dark: veil.dark
                            scale: preview.width / width
                            transformOrigin: Item.TopLeft
                            value: veil.chosen
                        }
                    }

                    Column {
                        id: choices

                        anchors.left: preview.right
                        anchors.leftMargin: veil.margin
                        anchors.right: parent.right
                        anchors.rightMargin: veil.margin
                        y: veil.margin

                        Heading {
                            id: title

                            text: "Share this result"
                            width: parent.width
                        }

                        Gap {
                            size: 4
                        }

                        Words {
                            id: promise

                            color: Theme.ink2
                            text: "AcoustiCurve never sends it itself."
                            width: parent.width
                        }

                        Gap {
                            size: 12
                        }

                        TickRow {
                            id: names

                            Accessible.description: "When off, fans are called Fan 1, Fan 2 and so on."
                            text: "Show fan names"
                            ticked: veil.named
                            width: parent.width + Theme.px(16)
                            // Its box stands above the buttons.
                            x: -Theme.px(16)

                            onToggledTo: on => veil.named = on

                            Words {
                                anchors.verticalCenter: parent.verticalCenter
                                text: names.text
                                width: parent.width - x
                                x: Theme.px(52)
                            }
                        }

                        Gap {
                            size: 8
                        }

                        Item {
                            height: colours.height
                            width: parent.width

                            Words {
                                anchors.verticalCenter: parent.verticalCenter
                                text: "Picture theme"
                                width: parent.width - colours.width - Theme.px(12)
                            }

                            Choice {
                                id: colours

                                Accessible.name: "Picture theme"
                                anchors.right: parent.right
                                options: [
                                    {
                                        "value": "dark",
                                        "label": "Dark"
                                    },
                                    {
                                        "value": "light",
                                        "label": "Light"
                                    }
                                ]
                                value: veil.dark ? "dark" : "light"
                                width: Theme.px(120)

                                onChosen: value => veil.dark = value === "dark"
                            }
                        }

                        Gap {
                            size: 16
                        }

                        Flow {
                            spacing: Theme.px(12)
                            width: parent.width

                            Push {
                                id: copy

                                look: "primary"
                                text: "Copy picture"

                                onClicked: veil.draw(image => veil.say(veil.desktop.copy_picture(image)))
                            }

                            Push {
                                height: copy.height
                                text: "Save picture"

                                onClicked: files.active = true
                            }

                            Push {
                                Accessible.description: veil.chosen?.text ?? ""
                                height: copy.height
                                text: "Copy as text"

                                onClicked: veil.say(veil.desktop.copy_text(veil.chosen.text))
                            }
                        }

                        Gap {
                            size: 12
                        }

                        // Keeps its place, so that nothing jumps when it speaks.
                        Item {
                            height: Math.max(Theme.type(44), message.height)
                            width: parent.width

                            Statement {
                                id: message

                                message: veil.said ?? ({
                                        "mark": "none",
                                        "fact": "",
                                        "text": ""
                                    })
                                visible: veil.said !== null
                                width: parent.width - (show.visible ? show.width + Theme.px(12) : 0)
                            }

                            LinkButton {
                                id: show

                                anchors.right: parent.right
                                text: "Open folder"
                                visible: veil.file !== ""

                                onClicked: veil.desktop.show_file(veil.file)
                            }
                        }

                        Gap {
                            size: 12
                        }

                        Rectangle {
                            color: Theme.line
                            height: 1
                            width: parent.width
                        }

                        Gap {
                            size: 16
                        }

                        Words {
                            strong: true
                            text: "For someone helping you"
                            width: parent.width
                        }

                        Words {
                            color: Theme.ink2
                            text: "One zip file with the measurements and logs."
                            width: parent.width
                        }

                        Gap {
                            size: 12
                        }

                        Item {
                            height: report.height
                            width: parent.width

                            Push {
                                id: report

                                text: "Save a report"

                                onClicked: {
                                    // Both cover the window, so one makes room for the other.
                                    veil.actions.close_share();
                                    veil.actions.open_report();
                                }
                            }

                            Push {
                                anchors.right: parent.right
                                text: "Close"

                                onClicked: veil.actions.close_share()
                            }
                        }
                    }
                }
            }
        }
    }

    Loader {
        id: files

        active: false

        sourceComponent: FileDialog {
            defaultSuffix: "png"
            fileMode: FileDialog.SaveFile
            nameFilters: ["PNG pictures (*.png)"]
            selectedFile: veil.desktop.place_for_picture()
            title: "Save the picture"

            Component.onCompleted: open()
            onAccepted: {
                veil.save(selectedFile);
                files.active = false;
            }
            onRejected: files.active = false
        }
    }
}
