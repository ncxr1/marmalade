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
    x: parent ? (parent.width - width) / 2 : 0
    y: parent ? (parent.height - height) / (Theme.phone ? 1 : 2) : 0
    width: !parent ? wide : Theme.phone ? parent.width : Math.min(wide, parent.width - 40)
    height: Math.min(implicitHeight, parent ? parent.height - 40 : 700)
    padding: Theme.phone ? 18 : 22
    modal: true
    focus: true
    Overlay.modal: Rectangle { color: "#73000000" }
    background: Rectangle {
        radius: Theme.phone ? 24 : 16
        bottomLeftRadius: Theme.phone ? 0 : radius
        bottomRightRadius: Theme.phone ? 0 : radius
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
            id: pane
            y: 46
            width: parent.width + 16 // the scroll bar sits in the margin
            height: parent.height - 46
            contentHeight: body.height
            Reveal { area: pane }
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
