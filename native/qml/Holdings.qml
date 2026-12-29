// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

// Every holding, sorted by the column that was clicked.
Column {
    id: table

    required property var positions
    required property bool live
    property string sort: "value"
    property bool down: true
    signal opened(var position)

    // Where each column ends, counted from the right side. The least important ones go first on a narrow page.
    readonly property var columns: {
        const all = [["gain", "Gain", 120, 0]];
        if (live)
            all.push(["day_rate", "Today", 90, 520]);
        all.push(["value", "Value", 130, 0], ["price", "Price", 110, 620], ["shares", "Shares", 110, 720]);
        let end = 8;
        const shown = [];
        for (const [key, name, wide, least] of all) {
            if (width < least)
                continue;
            shown.push({ key, name, wide, end });
            end += wide;
        }
        return shown;
    }
    readonly property real taken: columns.reduce((sum, c) => sum + c.wide, 16)
    readonly property var rows: [...positions].sort((a, b) => {
        const [x, y] = sort === "name" ? [a.symbol || a.name, b.symbol || b.name] : [a[sort], b[sort]];
        if (x === null || y === null)
            return x === y ? 0 : x === null ? 1 : -1;
        const order = typeof x === "string" ? x.localeCompare(String(y)) : x - y;
        return down ? -order : order;
    })

    width: parent ? parent.width : 0

    function by(key) {
        down = sort === key ? !down : key !== "name";
        sort = key;
    }
    /// What a cell says, the small line under it and its color.
    function cell(p, key) {
        if (key === "shares")
            return [p.kind === "cash" || !p.shares ? "" : Store.hidden ? Store.dots : Writer.number(p.shares, 3), "", Theme.text];
        if (key === "price")
            return [p.price === null ? "" : Writer.money(p.price, "USD", 2), "", Theme.text];
        if (key === "value")
            return [Store.amount(p.value), Store.percent(p.weight), Theme.text];
        if (key === "day_rate")
            return [p.day_rate === null ? "" : Store.percent(p.day_rate, 2, true), "", Store.tone(p.day_rate)];
        return p.gain === null ? [p.kind === "cash" ? "" : "–", "", Theme.dim]
            : [Store.change(p.gain), Store.percent(p.gain_rate ?? 0, 1, true), Store.tone(p.gain)];
    }

    component Head: AbstractButton {
        id: head
        property string key
        height: 32
        hoverEnabled: !Theme.phone
        onClicked: table.by(key)
        contentItem: Text {
            text: head.text + (table.sort !== head.key ? "" : table.down ? " ↓" : " ↑")
            color: head.hovered || table.sort === head.key ? Theme.text : Theme.dim
            font.pixelSize: Theme.small
            verticalAlignment: Text.AlignVCenter
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }

    Item {
        width: parent.width
        height: 34
        Head {
            x: 8
            key: "name"
            text: "Holding"
        }
        Repeater {
            model: table.columns
            Head {
                required property var modelData
                anchors { right: parent.right; rightMargin: modelData.end }
                key: modelData.key
                text: modelData.name
            }
        }
        Rectangle {
            anchors.bottom: parent.bottom
            width: parent.width
            height: 1
            color: Theme.strong
        }
    }
    Repeater {
        model: table.rows
        AbstractButton {
            id: line
            required property var modelData
            readonly property bool opens: modelData.kind !== "cash"
            width: table.width
            height: 54
            hoverEnabled: !Theme.phone
            focusPolicy: opens ? Qt.StrongFocus : Qt.NoFocus
            Accessible.name: `About ${modelData.symbol || modelData.name}`
            onClicked: if (opens) table.opened(modelData)
            background: Rectangle {
                radius: 9
                color: line.opens && line.hovered ? Theme.soft : "transparent"
                border.color: Theme.series[0]
                border.width: line.visualFocus ? 1 : 0
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: Theme.line
                }
            }
            contentItem: Item {
                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    x: 8
                    width: parent.width - table.taken - 16
                    spacing: 1
                    Text {
                        width: parent.width
                        text: line.modelData.symbol || line.modelData.name
                        textFormat: Text.PlainText
                        color: Theme.text
                        font.bold: true
                        elide: Text.ElideRight
                    }
                    Text {
                        visible: line.modelData.symbol !== ""
                        width: parent.width
                        text: line.modelData.name
                        textFormat: Text.PlainText
                        color: Theme.dim
                        font.pixelSize: Theme.tiny
                        elide: Text.ElideRight
                    }
                }
                Repeater {
                    model: table.columns
                    Column {
                        id: one
                        required property var modelData
                        readonly property var says: table.cell(line.modelData, modelData.key)
                        anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: modelData.end }
                        spacing: 1
                        Text {
                            anchors.right: parent.right
                            text: one.says[0]
                            color: one.says[2]
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            anchors.right: parent.right
                            visible: text !== ""
                            text: one.says[1]
                            color: one.modelData.key === "value" ? Theme.dim : one.says[2]
                            font.pixelSize: Theme.tiny
                            font.features: ({ "tnum": 1 })
                        }
                    }
                }
            }
            HoverHandler { cursorShape: line.opens ? Qt.PointingHandCursor : Qt.ArrowCursor }
        }
    }
}
