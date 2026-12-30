// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// A table to sort, search and save. The columns are as wide as their words need, and long words wrap.
Column {
    id: table

    property string title
    property var head: []
    property var rows: []
    property var values: [] // what the cells were made from, if it is known
    property var numeric: [] // the columns with figures
    property var tint: null // a color for a cell, from its row and column
    property int size: 14
    property int few: 0 // how many rows to show at first, or 0 for all of them
    property bool whole: false
    property int sort: -1
    property bool down: false
    property bool searching: false
    property alias wanted: search.text
    property string problem
    property string saved
    readonly property var order: Writer.arrange(rows, values, sort, down, searching ? wanted : "")
    readonly property var widths: Writer.columns(head.map((name, c) => name + mark(c)), rows, numeric, width, size)
    readonly property real wide: widths.reduce((sum, w) => sum + w, 0)

    spacing: 6
    onHeadChanged: if (sort >= head.length) sort = -1

    function mark(column) {
        return column !== sort ? "" : down ? " ↓" : " ↑";
    }
    /// The most or the first on top, then the other way round, then as it came.
    function by(column) {
        const first = numeric[column] === true;
        if (sort !== column) {
            sort = column;
            down = first;
        } else if (down === first) {
            down = !first;
        } else {
            sort = -1;
        }
    }
    function find(on) {
        searching = on;
        if (on)
            search.forceActiveFocus();
        else
            search.clear();
    }
    /// What is shown, all of its rows.
    function save() {
        const lines = order.map(r => values.length ? values[r] : rows[r].map(cell => Writer.plain(cell)));
        const file = Writer.saveCsv(title || "Table", [head.map(name => Writer.plain(name)), ...lines]);
        problem = file.problem;
        saved = file.path;
    }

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
                    text: (line.cells[index] ?? "") + (line.heading ? line.of.mark(index) : "")
                    textFormat: Text.StyledText
                    color: line.heading ? (line.of.sort === index || sorter.hovered ? Theme.text : Theme.dim) : (line.of.tint ? line.of.tint(line.at, index) : null) ?? Theme.text
                    linkColor: Theme.brand
                    font.pixelSize: line.heading ? line.of.size - 1 : line.of.size
                    font.features: ({ "tnum": 1 })
                    horizontalAlignment: line.of.numeric[index] ? Text.AlignRight : Text.AlignLeft
                    wrapMode: Text.Wrap
                    onLinkActivated: link => Qt.openUrlExternally(link)
                    HoverHandler { cursorShape: line.heading || parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                    AbstractButton {
                        id: sorter
                        anchors.fill: parent
                        enabled: line.heading
                        visible: line.heading
                        hoverEnabled: !Theme.phone
                        Accessible.name: `Sort by ${Writer.plain(line.cells[parent.index] ?? "")}`
                        onClicked: line.of.by(parent.index)
                        background: Rectangle {
                            radius: 6
                            color: "transparent"
                            border.color: Theme.series[0]
                            border.width: sorter.visualFocus ? 2 : 0
                        }
                    }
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

    Item {
        width: parent.width
        height: Math.max(name.height, tools.height)
        Text {
            id: name
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - tools.width - 8
            visible: !search.visible || !Theme.phone
            text: table.title
            textFormat: Text.PlainText
            color: Theme.text
            font.bold: true
            wrapMode: Text.Wrap
        }
        Row {
            id: tools
            anchors.right: parent.right
            Field {
                id: search
                visible: table.searching
                width: Math.min(220, table.width - 2 * searcher.width)
                placeholderText: "Search table"
                Keys.onEscapePressed: table.find(false)
            }
            IconButton {
                id: searcher
                anchors.verticalCenter: parent.verticalCenter
                glyph: table.searching ? "close" : "search"
                text: table.searching ? "Stop searching" : "Search table"
                onClicked: table.find(!table.searching)
            }
            IconButton {
                anchors.verticalCenter: parent.verticalCenter
                glyph: "download"
                text: "Save as CSV"
                onClicked: table.save()
            }
        }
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
                model: table.few && !table.whole ? Math.min(table.few, table.order.length) : table.order.length
                Line {
                    required property int index
                    of: table
                    at: table.order[index] ?? -1
                    cells: table.rows[at] ?? []
                }
            }
        }
    }
    Text {
        visible: table.rows.length > 0 && table.order.length === 0
        text: "No rows match."
        color: Theme.dim
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: table.problem || (!table.saved ? "" : Theme.phone ? "Saved in Downloads." : `Saved in Downloads as ${table.saved.split("/").pop()}.`)
        textFormat: Text.PlainText
        color: table.problem ? Theme.bad : Theme.dim
        wrapMode: Text.Wrap
    }
    TextButton {
        visible: table.few > 0 && table.order.length > table.few
        text: table.whole ? "Show less" : `Show all ${table.order.length}`
        onClicked: table.whole = !table.whole
    }
}
