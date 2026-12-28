pragma ComponentBehavior: Bound

import QtQuick
import QtQuick.Dialogs

Push {
    id: button

    signal chosen(url file)

    text: "Choose calibration file"

    onClicked: dialog.active = true

    Loader {
        id: dialog

        active: false

        sourceComponent: FileDialog {
            nameFilters: ["Calibration files (*.txt *.cal *.frd)", "All files (*)"]
            title: "Choose the microphone's calibration file"

            Component.onCompleted: open()
            onAccepted: {
                button.chosen(selectedFile);
                dialog.active = false;
            }
            onRejected: dialog.active = false
        }
    }
}
