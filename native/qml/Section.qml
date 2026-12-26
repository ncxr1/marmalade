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
        width: parent.width
        height: Math.max(name.height, holder.childrenRect.height)
        visible: section.title !== ""
        Text {
            id: name
            anchors.verticalCenter: parent.verticalCenter
            text: section.title
            color: Theme.text
            font.pixelSize: 17
            font.bold: true
        }
        Item {
            id: holder
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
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
