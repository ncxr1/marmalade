// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

ScrollBar {
    id: bar
    padding: 3
    minimumSize: 0.06
    contentItem: Rectangle {
        implicitWidth: 6
        implicitHeight: 6
        radius: 3
        color: bar.pressed || bar.hovered ? Theme.dim : Theme.strong
        opacity: bar.size < 1 ? 1 : 0
    }
}
