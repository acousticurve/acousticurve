pragma ComponentBehavior: Bound

import QtQuick

// Every test and all curves that were saved, the newest first.
PageFrame {
    id: page

    required property var shown
    required property var actions
    readonly property var saved: shown.saved
    readonly property var news: saved.news ?? null

    note: "Opening a result never changes your fans."
    opening: title

    Title {
        id: title

        text: "Saved results"
    }

    Gap {
        size: 8
    }

    Lead {
        text: page.saved.text
    }

    Gap {
        size: 12
        visible: own.visible
    }

    Words {
        id: own

        text: page.saved.config
        visible: text !== "" && page.saved.go_back.label === ""
        width: parent.width
    }

    Gap {
        size: 20
        visible: inUse.visible
    }

    Panel {
        id: inUse

        height: config.height + 2 * Theme.px(14)
        visible: page.saved.go_back.label !== ""
        width: parent.width

        // One below the other, as large letters leave no room beside a button.
        Column {
            id: config

            spacing: Theme.px(12)
            width: parent.width - 2 * Theme.px(16)
            x: Theme.px(16)
            y: Theme.px(14)

            Words {
                strong: true
                text: page.saved.config
                width: parent.width
            }

            Words {
                id: about

                text: page.saved.asks_to_go_back ? "FanControl switches to your own config. Save your changes in FanControl first, or they are lost." : page.saved.go_back.note
                visible: text !== ""
                width: parent.width
            }

            Flow {
                spacing: Theme.px(12)
                width: parent.width

                Push {
                    text: "Cancel"
                    visible: page.saved.asks_to_go_back

                    onClicked: page.actions.ask_to_go_back(false)
                }

                Push {
                    Accessible.description: about.text
                    enabled: page.saved.go_back.enabled
                    text: page.saved.asks_to_go_back ? "Switch to it now" : page.saved.go_back.label

                    onClicked: {
                        if (page.saved.asks_to_go_back)
                            page.actions.go_back_to_own();
                        else
                            page.actions.ask_to_go_back(true);
                    }
                }
            }
        }
    }

    Gap {
        size: 12
        visible: page.news !== null
    }

    Notice {
        message: page.news ?? ({
                "mark": "none",
                "fact": "",
                "text": ""
            })
        visible: page.news !== null
        width: parent.width
    }

    Gap {
        visible: list.visible
    }

    SavedList {
        id: list

        objectName: "saved.list"
        saved: page.saved
        visible: page.saved.rows.length > 0
        width: parent.width

        onAsksToUse: asks => page.actions.ask_to_use(asks)
        onChosen: key => page.actions.choose_entry(key)
        onOpens: key => page.actions.open_entry(key)
        onRevealed: row => page.reveal(row)
        onRenames: (key, name) => page.actions.rename_entry(key, name)
        onSaysOfFans: same => page.actions.answer_same_fans(same)
        onUses: key => page.actions.use_entry(key)
    }
}
