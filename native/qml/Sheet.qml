// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// A small window over the page.
Popup {
    id: sheet

    property string title
    property real wide: 480
    default property alias parts: body.data

    parent: Overlay.overlay
    anchors.centerIn: parent
    width: Math.min(wide, parent ? parent.width - 40 : wide)
    height: Math.min(implicitHeight, parent ? parent.height - 40 : 700)
    padding: 22
    modal: true
    focus: true
    Overlay.modal: Rectangle { color: "#73000000" }
    background: Rectangle {
        radius: 16
        color: Theme.raised
        border.color: Theme.line
    }
    contentItem: Item {
        implicitHeight: 46 + body.height
        Text {
            text: sheet.title
            width: parent.width - 40
            color: Theme.text
            font.pixelSize: 17
            font.bold: true
            elide: Text.ElideRight
        }
        IconButton {
            anchors { right: parent.right; rightMargin: -8 }
            y: -6
            glyph: "close"
            Accessible.name: "Close"
            onClicked: sheet.close()
        }
        Flickable {
            y: 46
            width: parent.width + 16 // the scroll bar sits in the margin
            height: parent.height - 46
            contentHeight: body.height
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Bar {}
            Column {
                id: body
                width: parent.width - 16
                spacing: 12
            }
        }
    }
}
