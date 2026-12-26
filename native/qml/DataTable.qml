// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// A table. The columns are as wide as their words need, and long words wrap.
Column {
    id: table

    property string title
    property var head: []
    property var rows: []
    property var numeric: [] // the columns with figures
    property var tint: null // a color for a cell, from its row and column
    property int size: 14
    property int few: 0 // how many rows to show at first, or 0 for all of them
    property bool whole: false
    readonly property var widths: Writer.columns(head, rows, numeric, width, size)
    readonly property real wide: widths.reduce((sum, w) => sum + w, 0)

    spacing: 6

    component Line: Item {
        id: line
        required property var cells
        required property var of // the table
        property int at: -1
        property bool heading: false
        width: line.of.wide
        implicitHeight: row.height + 1
        Row {
            id: row
            Repeater {
                model: line.of.head.length
                Text {
                    required property int index
                    width: line.of.widths[index] ?? 0
                    topPadding: line.heading ? 4 : 9
                    bottomPadding: line.heading ? 6 : 9
                    leftPadding: index ? 9 : 0
                    rightPadding: index === line.of.head.length - 1 ? 0 : 9
                    text: line.cells[index] ?? ""
                    textFormat: Text.StyledText
                    color: line.heading ? Theme.dim : (line.of.tint ? line.of.tint(line.at, index) : null) ?? Theme.text
                    linkColor: Theme.brand
                    font.pixelSize: line.heading ? line.of.size - 1 : line.of.size
                    font.features: ({ "tnum": 1 })
                    horizontalAlignment: line.of.numeric[index] ? Text.AlignRight : Text.AlignLeft
                    wrapMode: Text.Wrap
                    onLinkActivated: link => Qt.openUrlExternally(link)
                    HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                }
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: line.heading ? Theme.strong : Theme.line
        }
    }

    Text {
        visible: text !== ""
        text: table.title
        textFormat: Text.PlainText
        color: Theme.text
        font.bold: true
    }
    Flickable {
        width: parent.width
        height: lines.height + (contentWidth > width ? 12 : 0)
        contentWidth: table.wide
        contentHeight: lines.height
        interactive: contentWidth > width + 1
        clip: interactive
        boundsBehavior: Flickable.StopAtBounds
        ScrollBar.horizontal: Bar {}
        Column {
            id: lines
            Line {
                of: table
                cells: table.head
                heading: true
            }
            Repeater {
                model: table.few && !table.whole ? Math.min(table.few, table.rows.length) : table.rows.length
                Line {
                    required property int index
                    of: table
                    cells: table.rows[index] ?? []
                    at: index
                }
            }
        }
    }
    TextButton {
        visible: table.few > 0 && table.rows.length > table.few
        text: table.whole ? "Show less" : `Show all ${table.rows.length}`
        onClicked: table.whole = !table.whole
    }
}
