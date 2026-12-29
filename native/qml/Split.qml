// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// One whole split into parts, with the parts listed under it. A part opens to show what is in it.
Column {
    id: split

    required property string title
    required property var slices
    required property string currency
    property string open: ""
    readonly property var parts: slices.length <= 8 ? slices : [...slices.slice(0, 7), slices.slice(7).reduce((sum, s) => ({
        name: "Other", value: sum.value + s.value, weight: sum.weight + s.weight, holdings: [...sum.holdings, ...s.holdings]
    }), { name: "Other", value: 0, weight: 0, holdings: [] })]
    readonly property real whole: parts.reduce((sum, p) => sum + Math.max(0, p.weight), 0) || 1

    spacing: 10

    Text {
        text: split.title
        color: Theme.dim
        font.pixelSize: Theme.small
    }
    Row {
        id: bar
        spacing: 2
        Repeater {
            model: split.parts
            Rectangle {
                id: piece
                required property var modelData
                required property int index
                width: (split.width - 2 * (split.parts.length - 1)) * Math.max(0, modelData.weight) / split.whole
                height: 14
                radius: 3
                color: Theme.series[index]
                opacity: split.open && split.open !== modelData.name ? 0.45 : 1
                HoverHandler {
                    id: over
                    cursorShape: Qt.PointingHandCursor
                }
                TapHandler { onTapped: split.open = split.open === piece.modelData.name ? "" : piece.modelData.name }
                Tip {
                    visible: over.hovered
                    text: `${piece.modelData.name} ${Store.percent(piece.modelData.weight)}`
                }
            }
        }
    }
    Column {
        width: parent.width
        Repeater {
            model: split.parts
            Column {
                id: part
                required property var modelData
                required property int index
                readonly property bool unfolded: split.open === modelData.name
                width: split.width
                AbstractButton {
                    id: line
                    width: parent.width
                    height: 34
                    hoverEnabled: !Theme.phone
                    onClicked: split.open = part.unfolded ? "" : part.modelData.name
                    background: Rectangle {
                        radius: 8
                        color: line.hovered ? Theme.soft : "transparent"
                    }
                    contentItem: Item {
                        Rectangle {
                            x: 6
                            anchors.verticalCenter: parent.verticalCenter
                            width: 10
                            height: 10
                            radius: 3
                            color: Theme.series[part.index]
                        }
                        Text {
                            id: name
                            x: 26
                            anchors.verticalCenter: parent.verticalCenter
                            width: Math.min(implicitWidth, parent.width - 26 - 180)
                            text: part.modelData.name
                            textFormat: Text.PlainText
                            color: Theme.text
                            elide: Text.ElideRight
                        }
                        Icon {
                            anchors { left: name.right; leftMargin: 5; verticalCenter: parent.verticalCenter }
                            name: "down"
                            size: 13
                            color: Theme.dim
                            rotation: part.unfolded ? 180 : 0
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 66; verticalCenter: parent.verticalCenter }
                            text: Store.amount(part.modelData.value, split.currency)
                            color: Theme.dim
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                            text: Store.percent(part.modelData.weight)
                            color: Theme.text
                            font.bold: true
                            font.features: ({ "tnum": 1 })
                        }
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
                Repeater {
                    model: part.unfolded ? part.modelData.holdings : []
                    Item {
                        id: held
                        required property var modelData
                        width: split.width
                        height: 28
                        Text {
                            x: 26
                            anchors.verticalCenter: parent.verticalCenter
                            width: parent.width - 26 - 170
                            text: held.modelData.label + (held.modelData.name ? `  ${held.modelData.name}` : "")
                            textFormat: Text.PlainText
                            color: Theme.dim
                            font.pixelSize: Theme.small
                            elide: Text.ElideRight
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 66; verticalCenter: parent.verticalCenter }
                            text: Store.amount(held.modelData.value, split.currency)
                            color: Theme.dim
                            font.pixelSize: Theme.small
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter }
                            text: Store.percent(part.modelData.value ? part.modelData.weight * held.modelData.value / part.modelData.value : 0)
                            color: Theme.dim
                            font.pixelSize: Theme.small
                            font.features: ({ "tnum": 1 })
                        }
                    }
                }
            }
        }
    }
}
