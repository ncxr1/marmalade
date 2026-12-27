// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// Holdings of a brokerage that doesn't share them.
Sheet {
    id: sheet

    property var typed: []
    property bool market: false
    property bool busy: false
    property string problem: ""
    readonly property var count: Store.amountFrom(shares.text)

    title: "Holdings you type in"

    function add() {
        if (busy || !symbol.text.trim() || !(count > 0))
            return;
        for (const field of [cost, price]) {
            if (field.text.trim() && Store.amountFrom(field.text) === null) {
                problem = "That price isn't a number.";
                return;
            }
        }
        busy = true;
        const holding = { symbol: symbol.text.trim(), shares: count };
        if (cost.text.trim())
            holding.cost_per_share = Store.amountFrom(cost.text);
        if (price.text.trim())
            holding.price = Store.amountFrom(price.text);
        Client.call("POST", "/api/portfolio/holdings", holding, failed => {
            busy = false;
            problem = failed;
            if (failed)
                return;
            [symbol, shares, cost, price].forEach(field => field.clear());
            symbol.forceActiveFocus();
            changed();
        });
    }
    function remove(id) {
        Client.call("DELETE", `/api/portfolio/holdings/${id}`, null, failed => {
            problem = failed;
            changed();
        });
    }
    function changed() {
        Store.refreshPortfolio(false, null);
        Store.refreshMoney();
    }

    Text {
        text: "For a brokerage that doesn't share what you hold."
        color: Theme.dim
    }
    Column {
        width: parent.width
        visible: sheet.typed.length > 0
        Repeater {
            model: sheet.typed
            Item {
                id: line
                required property var modelData
                width: sheet.availableWidth
                height: 38
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - 40
                    text: `<b>${Store.safe(line.modelData.symbol)}</b> ${Writer.number(line.modelData.shares, 4)} shares`
                        + (line.modelData.cost_per_share !== null ? ` at ${Store.amount(line.modelData.cost_per_share)}` : "")
                    textFormat: Text.StyledText
                    color: Theme.text
                    elide: Text.ElideRight
                }
                IconButton {
                    anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                    glyph: "trash"
                    size: 16
                    text: "Remove"
                    onClicked: sheet.remove(line.modelData.id)
                }
            }
        }
    }
    Grid {
        id: grid
        readonly property real half: (width - 12) / 2
        width: parent.width
        columns: 2
        spacing: 12
        Labeled {
            width: grid.half
            name: "Symbol"
            Field {
                id: symbol
                width: parent.width
                placeholderText: "VTI"
                onAccepted: sheet.add()
            }
        }
        Labeled {
            width: grid.half
            name: "Shares"
            Field {
                id: shares
                width: parent.width
                onAccepted: sheet.add()
            }
        }
        Labeled {
            width: grid.half
            name: "Paid per share"
            Field {
                id: cost
                width: parent.width
                onAccepted: sheet.add()
            }
        }
        Labeled {
            width: grid.half
            name: sheet.market ? "Price (looked up)" : "Price now"
            Field {
                id: price
                width: parent.width
                onAccepted: sheet.add()
            }
        }
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: sheet.problem
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Row {
        anchors.right: parent.right
        spacing: 8
        PillButton {
            text: "Done"
            onClicked: sheet.close()
        }
        PillButton {
            text: "Add"
            primary: true
            working: sheet.busy
            enabled: !sheet.busy && symbol.text.trim() !== "" && sheet.count > 0
            onClicked: sheet.add()
        }
    }
}
