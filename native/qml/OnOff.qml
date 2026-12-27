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
        color: button.on ? Theme.accent : Theme.strong
        border.color: Theme.series[0]
        border.width: button.visualFocus ? 2 : 0
        Behavior on color { ColorAnimation { duration: 120 } }
    }
    contentItem: Item {
        Rectangle { // stretches on the way over, and while it is pressed
            property real way: button.on ? 1 : 0
            property real press: button.pressed ? 4 : 0
            readonly property real stretch: press + 9 * Math.sin(Math.PI * way)
            anchors.verticalCenter: parent.verticalCenter
            x: 3 + way * (34 - width)
            width: 18 + stretch
            height: 18 - stretch * 0.35
            radius: height / 2
            color: "#ffffff"
            Behavior on way { NumberAnimation { duration: 240; easing.type: Easing.InOutQuad } }
            Behavior on press { NumberAnimation { duration: 100 } }
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
