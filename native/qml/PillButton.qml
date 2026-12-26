// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property bool primary: false
    property bool danger: false

    implicitHeight: 34
    leftPadding: 16
    rightPadding: 16
    hoverEnabled: true
    opacity: !enabled ? 0.45 : hovered && (primary || danger) ? 0.85 : 1
    background: Rectangle {
        radius: 17
        color: button.danger ? "#c42b2c" : button.primary ? Theme.action : button.hovered ? Theme.soft : "transparent"
        border.color: button.visualFocus ? Theme.series[0] : Theme.strong
        border.width: button.visualFocus ? 2 : button.primary || button.danger ? 0 : 1
    }
    contentItem: Text {
        text: button.text
        color: button.danger ? "#ffffff" : button.primary ? Theme.onAction : Theme.text
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
