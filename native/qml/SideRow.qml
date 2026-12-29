// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: row

    property string glyph
    property bool active: false
    property Glide mark: null // what shows it, if the row doesn't itself
    property string key: text

    function show() {
        if (mark && active)
            mark.go(row, key);
        else if (mark?.under === row)
            mark.go(null);
    }
    onActiveChanged: show()
    Component.onCompleted: show()

    width: parent ? parent.width : implicitWidth
    implicitHeight: Theme.row
    hoverEnabled: !Theme.phone
    background: Rectangle {
        radius: 9
        color: row.active && !row.mark || row.hovered ? Theme.hover : "transparent"
        border.color: Theme.series[0]
        border.width: row.visualFocus ? 2 : 0
    }
    contentItem: Item {
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            x: 10
            name: row.glyph
        }
        Text {
            anchors.verticalCenter: parent.verticalCenter
            x: 38
            width: parent.width - 48
            text: row.text
            textFormat: Text.PlainText
            color: Theme.text
            elide: Text.ElideRight
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
