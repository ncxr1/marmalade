// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// A field in a dialog, under its name.
Column {
    id: labeled
    property string name
    default property alias field: holder.data
    width: parent ? parent.width : 0
    spacing: 5
    Text {
        text: labeled.name
        color: Theme.dim
        font.pixelSize: Theme.small
    }
    Column {
        id: holder
        width: parent.width
    }
}
