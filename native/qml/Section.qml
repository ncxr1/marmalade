// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// A part of a page, under its name.
Column {
    id: section

    property string title
    property alias control: holder.data
    default property alias parts: body.data

    width: parent ? parent.width : 0
    spacing: 14

    Item {
        id: head
        readonly property bool full: name.width + 16 + holder.width > width // the control goes below the name
        width: parent.width
        height: full ? holder.y + holder.height : Math.max(name.height, holder.height)
        visible: section.title !== ""
        Text {
            id: name
            y: head.full ? 0 : (head.height - height) / 2
            text: section.title
            color: Theme.text
            font.pixelSize: 17
            font.bold: true
        }
        Item {
            id: holder
            x: head.full ? 0 : head.width - width
            y: head.full ? name.height + 10 : (head.height - height) / 2
            width: childrenRect.width
            height: childrenRect.height
        }
    }
    Column {
        id: body
        width: parent.width
        spacing: 12
    }
}
