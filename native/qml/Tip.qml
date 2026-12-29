// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

ToolTip {
    id: tip
    delay: 500
    padding: 6
    leftPadding: 10
    rightPadding: 10
    contentItem: Text {
        text: tip.text
        color: Theme.text
        font.pixelSize: Theme.tiny
        wrapMode: Text.Wrap
    }
    background: Rectangle {
        radius: 8
        color: Theme.raised
        border.color: Theme.line
    }
}
