// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property bool on: false
    signal changed(bool on)

    implicitWidth: 40
    implicitHeight: 24
    opacity: enabled ? 1 : 0.45
    onClicked: changed(!on)
    Accessible.role: Accessible.CheckBox
    Accessible.checked: on
    background: Rectangle {
        radius: 12
        color: button.on ? "#e5610b" : Theme.strong
        border.color: Theme.series[0]
        border.width: button.visualFocus ? 2 : 0
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    contentItem: Item {
        Rectangle {
            anchors.verticalCenter: parent.verticalCenter
            x: button.on ? 19 : 3
            width: 18
            height: 18
            radius: 9
            color: "#ffffff"
            Behavior on x { NumberAnimation { duration: 120 } }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
