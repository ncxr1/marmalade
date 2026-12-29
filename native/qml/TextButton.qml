// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: button

    property color color: Theme.text
    property string glyph // shown after the words
    property real widest: Infinity

    padding: 0
    hoverEnabled: !Theme.phone
    contentItem: Row {
        spacing: 4
        Text {
            width: Math.min(implicitWidth, button.widest - (button.glyph ? 18 : 0))
            elide: Text.ElideRight
            text: button.text
            color: button.color
            font.pixelSize: Theme.phone ? 16 : 14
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
