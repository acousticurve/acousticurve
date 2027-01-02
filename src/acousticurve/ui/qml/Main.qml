pragma ComponentBehavior: Bound

import QtQuick

Window {
    id: window

    required property var shown
    required property var actions
    required property var desktop
    readonly property bool sharing: shown.sharing.is_open
    readonly property bool reporting: shown.report.state !== "closed"
    readonly property var assistants: shown.assistants
    readonly property bool asking: assistants.is_open
    readonly property var news: assistants.news ?? null
    readonly property var opened: shown.opened ?? null

    objectName: "window"
    color: Theme.canvas
    height: Math.min(760, shown.room_height)
    minimumHeight: Math.min(640, shown.room_height)
    minimumWidth: Math.min(900, shown.room_width)
    title: "AcoustiCurve"
    visible: true
    width: Math.min(1100, shown.room_width)

    onClosing: close => {
        // During a test, the window goes once the fans are back.
        close.accepted = actions.ask_to_close();
    }

    Binding {
        property: "look"
        target: Theme
        value: window.shown
    }

    Binding {
        property: "large"
        target: Theme
        value: window.width >= 1400 && window.height >= 900
    }

    Shortcut {
        enabled: !window.shown.testing && !window.shown.closing
        sequences: [StandardKey.Cancel]

        onActivated: window.asking ? window.actions.hide_request() : window.reporting ? window.actions.close_report() : window.sharing ? window.actions.close_share() : window.actions.back()
    }

    // Keeps its place for the keyboard while something lies over it.
    FocusScope {
        id: content

        anchors.fill: parent
        enabled: !window.shown.closing && !window.reporting && !window.sharing && !window.asking
        focus: true

        onEnabledChanged: {
            if (enabled)
                forceActiveFocus(Qt.OtherFocusReason);
        }

        Rail {
            id: rail

            actions: window.actions
            desktop: window.desktop
            height: parent.height
            shown: window.shown
            width: Theme.px((window.width < 1000 ? 212 : 224) * Math.min(Theme.textScale, 1.4))
        }

        Column {
            id: above

            anchors.left: rail.right
            anchors.margins: Theme.px(12)
            anchors.right: parent.right
            anchors.top: parent.top
            spacing: Theme.px(8)
            visible: window.shown.problem !== "" || window.assistants.line !== "" || window.news !== null || window.opened !== null

            Notice {
                message: ({
                        "mark": "problem",
                        "fact": "",
                        "text": window.shown.problem
                    })
                visible: window.shown.problem !== ""
                width: parent.width
            }

            AssistantLine {
                button: "Show request"
                message: ({
                        "mark": "unknown",
                        "fact": "",
                        "text": window.assistants.line
                    })
                visible: window.assistants.line !== ""
                width: parent.width

                onPressed: window.actions.show_request()
            }

            AssistantLine {
                button: "Close"
                message: window.news ?? ({
                        "mark": "none",
                        "fact": "",
                        "text": ""
                    })
                visible: window.news !== null
                width: parent.width

                onPressed: window.actions.close_news()
            }

            AssistantLine {
                button: window.opened?.button.label ?? ""
                canPress: window.opened?.button.enabled ?? false
                message: ({
                        "mark": "unknown",
                        "fact": "",
                        "text": window.opened?.text ?? ""
                    })
                visible: window.opened !== null
                width: parent.width

                onPressed: window.actions.open_newest()
            }
        }

        Loader {
            id: page

            readonly property var pages: ({
                    "start": startPage,
                    "microphone": microphonePage,
                    "fans": fansPage,
                    "test": testPage,
                    "results": resultsPage,
                    "fan": fanPage,
                    "cooling": coolingPage,
                    "curves": curvesPage,
                    "live": livePage,
                    "recording": recordingPage,
                    "saved": savedPage,
                    "settings": settingsPage
                })

            anchors.bottom: parent.bottom
            anchors.left: rail.right
            anchors.right: parent.right
            anchors.top: above.visible ? above.bottom : parent.top
            sourceComponent: pages[window.shown.page] ?? null

            onLoaded: {
                // Closing has the keyboard then.
                if (!window.shown.closing)
                    (item as PageFrame)?.opening?.forceActiveFocus(Qt.OtherFocusReason);
            }
        }
    }

    // Made anew each time, so that it always begins with the window's own colours.
    Loader {
        active: window.sharing
        anchors.fill: parent
        enabled: !window.shown.closing

        sourceComponent: SharePanel {
            actions: window.actions
            desktop: window.desktop
            sharing: window.shown.sharing
        }
    }

    ReportVeil {
        actions: window.actions
        anchors.fill: parent
        desktop: window.desktop
        report: window.shown.report
        visible: window.reporting
    }

    RequestVeil {
        actions: window.actions
        anchors.fill: parent
        request: window.assistants.request
        visible: window.asking
    }

    ClosingVeil {
        actions: window.actions
        anchors.fill: parent
        fansLeft: window.shown.fans_left ?? null
        visible: window.shown.closing
    }

    Component {
        id: startPage

        StartPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: microphonePage

        MicrophonePage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: fansPage

        FansPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: testPage

        TestPage {
            actions: window.actions
            shown: window.shown
        }
    }

    Component {
        id: resultsPage

        ResultsPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: fanPage

        FanPage {
            actions: window.actions
            shown: window.shown
        }
    }

    Component {
        id: coolingPage

        CoolingPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: curvesPage

        CurvesPage {
            actions: window.actions
            shown: window.shown
        }
    }

    Component {
        id: livePage

        LivePage {
            actions: window.actions
            shown: window.shown
        }
    }

    Component {
        id: recordingPage

        RecordingPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }

    Component {
        id: savedPage

        SavedPage {
            actions: window.actions
            shown: window.shown
        }
    }

    Component {
        id: settingsPage

        SettingsPage {
            actions: window.actions
            desktop: window.desktop
            shown: window.shown
        }
    }
}
