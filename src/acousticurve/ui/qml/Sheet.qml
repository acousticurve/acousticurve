import QtQuick

// Holds what scrolls. Without a graphics card, Qt draws shapes that are scrolled out of
// sight all the same, beside the list. A layer prevents that, but it cannot be seen
// through, so it needs a colour.
Rectangle {
    clip: true
    layer.enabled: clip && GraphicsInfo.api === GraphicsInfo.Software
}
