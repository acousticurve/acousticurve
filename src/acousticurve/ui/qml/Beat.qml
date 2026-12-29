import QtQuick

// The slow pulse of what goes on right now. In two steps: a smooth one has the graphics
// card draw the window at the screen's own rate for as long as a test runs, and a test
// is to disturb as little as possible.
Timer {
    id: beat

    property bool low: false

    interval: 1200
    repeat: true

    onRunningChanged: {
        if (!running)
            low = false;
    }
    onTriggered: low = !low
}
