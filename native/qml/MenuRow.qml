// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

AbstractButton {
    id: row

    property string note
    property string glyph
    property bool chosen: false
    property bool danger: false
    property bool hold: false // has to be held down
    readonly property color ink: danger ? Theme.bad : Theme.text
    property Glide mark: null // what shows where the pointer is, if the row doesn't itself
    readonly property bool lit: hovered || visualFocus
    signal held

    onLitChanged: {
        if (mark && lit)
            mark.go(row);
        else if (mark?.under === row)
            mark.go(null);
    }

    width: parent ? parent.width : implicitWidth
    implicitHeight: Math.max(Theme.row, words.implicitHeight + 14)
    implicitWidth: 180
    hoverEnabled: !Theme.phone
    background: Rectangle {
        radius: 9
        color: row.lit && !row.mark ? Theme.hover : "transparent"
        Hold {
            target: row
            on: row.hold
            onDone: row.held()
        }
    }
    contentItem: Item {
        Icon {
            id: lead
            visible: row.glyph !== ""
            anchors.verticalCenter: parent.verticalCenter
            x: 10
            name: row.glyph || "check"
            size: 16
            color: row.ink
        }
        Column {
            id: words
            anchors.verticalCenter: parent.verticalCenter
            x: lead.visible ? 36 : 10
            width: parent.width - x - (row.chosen ? 34 : 10)
            Text {
                width: parent.width
                text: row.text
                color: row.ink
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: row.note
                color: Theme.dim
                font.pixelSize: Theme.tiny
                wrapMode: Text.Wrap
            }
        }
        Icon {
            visible: row.chosen
            anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 10 }
            name: "check"
            size: 16
        }
    }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
