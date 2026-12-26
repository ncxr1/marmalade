// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property string glyph
    property real size: 18
    property color color: hovered ? Theme.text : Theme.dim

    implicitWidth: 32
    implicitHeight: 32
    hoverEnabled: true
    opacity: enabled ? 1 : 0.4
    Accessible.name: text
    background: Rectangle {
        radius: 8
        color: button.hovered && button.enabled ? Theme.hover : "transparent"
        border.color: Theme.series[0]
        border.width: button.visualFocus ? 2 : 0
    }
    contentItem: Item {
        Icon {
            anchors.centerIn: parent
            name: button.glyph
            size: button.size
            color: button.color
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
    Tip {
        visible: button.hovered && text !== ""
        text: button.text
    }
}
