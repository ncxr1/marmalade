// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: row

    property string title
    property string text
    property string problem
    property string setting // whose notes to show under it
    property bool stacked: false
    readonly property bool under: stacked || Theme.phone && holder.childrenRect.width > row.width * 0.42 // the control goes below the words
    default property alias control: holder.data
    readonly property var notes: setting && Store.all ? Store.all.notes.filter(n => n.setting === setting) : []
    signal link(string to)

    width: parent ? parent.width : 0
    topPadding: 14

    Item {
        width: row.width
        height: Math.max(words.height, row.under ? 0 : holder.childrenRect.height)
        Column {
            id: words
            anchors.verticalCenter: parent.verticalCenter
            width: parent.width - (row.under ? 0 : holder.childrenRect.width + 24)
            spacing: 3
            Text {
                width: parent.width
                text: row.title
                color: Theme.text
                wrapMode: Text.Wrap
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: row.text
                textFormat: Text.StyledText
                color: Theme.dim
                linkColor: Theme.brand
                font.pixelSize: Theme.small
                wrapMode: Text.Wrap
                onLinkActivated: to => to.startsWith("https://") ? Qt.openUrlExternally(to) : row.link(to)
                HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
            }
            Repeater {
                model: row.notes
                Text {
                    required property var modelData
                    width: words.width
                    text: modelData.text + (modelData.fix ? ` <a href="fix">${modelData.fix_label}</a>` : "")
                    textFormat: Text.StyledText
                    color: modelData.kind === "warning" ? Theme.warn : Theme.dim
                    linkColor: Theme.text
                    font.pixelSize: Theme.small
                    wrapMode: Text.Wrap
                    onLinkActivated: Store.set(modelData.fix)
                    HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                }
            }
            Text {
                width: parent.width
                visible: text !== ""
                text: row.problem
                color: Theme.bad
                font.pixelSize: Theme.small
                wrapMode: Text.Wrap
            }
        }
        Item {
            id: holder
            parent: row.under ? below : words.parent
            x: row.under ? 0 : parent.width - childrenRect.width
            y: row.under ? 10 : (parent.height - childrenRect.height) / 2
            width: row.under ? parent.width : childrenRect.width
            height: childrenRect.height
        }
    }
    Item {
        id: below
        visible: row.under
        width: row.width
        height: visible ? holder.childrenRect.height + 10 : 0
    }
    Item {
        width: row.width
        height: 15
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.line
        }
    }
}
