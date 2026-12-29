// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The parts of an answer: text, tables, charts and lines of key figures.
Column {
    id: prose

    property var parts: []
    property var charts: [] // that the text may have a place for

    spacing: 12

    Repeater {
        model: prose.parts.length
        Loader {
            id: slot
            required property int index
            readonly property var part: prose.parts[index] ?? ({ kind: "" })
            width: prose.width
            sourceComponent: part.kind === "text" ? words : part.kind === "table" ? table : part.kind === "facts" ? facts
                : part.kind === "chart" && view ? chart : null
            readonly property var view: part.kind === "chart" ? prose.charts.find(c => c.title.toLowerCase() === part.title.toLowerCase()) : null

            Component {
                id: words
                TextEdit {
                    width: slot.width
                    text: slot.part.html ?? ""
                    textFormat: TextEdit.RichText
                    color: Theme.text
                    font.pixelSize: 16
                    wrapMode: TextEdit.Wrap
                    readOnly: true
                    selectByMouse: true
                    selectionColor: Theme.selection
                    selectedTextColor: Theme.text
                    onLinkActivated: link => Qt.openUrlExternally(link)
                    Component.onCompleted: Writer.tidy(textDocument)
                    HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.IBeamCursor }
                }
            }
            Component {
                id: table
                DataTable {
                    width: slot.width
                    head: slot.part.head ?? []
                    rows: slot.part.rows ?? []
                    numeric: slot.part.right ?? []
                    bottomPadding: 8
                }
            }
            Component {
                id: chart
                ChartView {
                    width: slot.width
                    view: slot.view
                }
            }
            Component {
                id: facts
                Rectangle {
                    id: strip
                    readonly property var items: slot.part.items ?? []
                    readonly property int most: Math.max(1, Math.floor((slot.width - 16) / 170))
                    readonly property int across: Math.ceil(items.length / Math.ceil(items.length / most)) // even rows
                    width: slot.width
                    height: cells.height + 24
                    radius: 14
                    color: Theme.soft
                    Flow {
                        id: cells
                        x: 18
                        y: 12
                        width: parent.width - 36
                        Repeater {
                            model: strip.items
                            Column {
                                id: fact
                                required property var modelData
                                width: Math.floor(cells.width / strip.across)
                                topPadding: 4
                                bottomPadding: 4
                                rightPadding: 14
                                Text {
                                    width: parent.width - 14
                                    text: fact.modelData.label || " "
                                    textFormat: Text.PlainText
                                    color: Theme.dim
                                    font.pixelSize: Theme.tiny
                                    elide: Text.ElideRight
                                }
                                Text {
                                    width: parent.width - 14
                                    text: fact.modelData.value
                                    textFormat: Text.StyledText
                                    color: Theme.text
                                    linkColor: Theme.brand
                                    font.pixelSize: 17
                                    font.bold: true
                                    wrapMode: Text.Wrap
                                    onLinkActivated: link => Qt.openUrlExternally(link)
                                }
                                Text {
                                    width: parent.width - 14
                                    visible: text !== ""
                                    text: fact.modelData.note
                                    textFormat: Text.PlainText
                                    color: Theme.dim
                                    font.pixelSize: Theme.tiny
                                    wrapMode: Text.Wrap
                                }
                            }
                        }
                    }
                }
            }
        }
    }
}
