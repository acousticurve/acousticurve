import QtQuick

// The temperatures while a test runs, also before the first reading.
HeatChart {
    required property var temperatures
    // What the page has left for the chart.
    required property real spare

    heat: temperatures ?? ({
            "minutes": [],
            "lines": [],
            "bands": [],
            "present": "",
            "guards": [],
            "speeds_up_from": null,
            "limits": [0, 100],
            "levels": [],
            "unit": "",
            "until": 1,
            "times": [],
            "key": [],
            "spoken": "",
            "line_text": ""
        })
    plotHeight: Math.max(Theme.px(110), Math.min(Theme.px(260), spare))
    title: "Temperatures"
}
