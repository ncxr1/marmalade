// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property color color: Theme.text
    property string glyph // shown after the words

    padding: 0
    hoverEnabled: true
    contentItem: Row {
        spacing: 4
        Text {
            text: button.text
            color: button.color
            font.pixelSize: 14
            font.underline: !button.glyph && button.hovered
        }
        Icon {
            visible: button.glyph !== ""
            anchors.verticalCenter: parent.verticalCenter
            name: button.glyph || "right"
            size: 14
            color: button.color
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
