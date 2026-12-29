// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Sheet {
    id: sheet

    property var bill: null // or nothing for a new one
    property var often: []
    property string currency: "USD"
    property var payees: []
    property var picked: null // undefined until chosen, "" for someone not in the transactions
    property string cadence: ""
    property string due: ""
    property string problem: ""
    // Typed in: no payment stands behind it, so there is nothing to go by.
    readonly property bool typed: bill ? bill.last === null : picked === ""

    title: bill ? bill.merchant : "Add recurring payment"

    function show(one) {
        bill = one;
        picked = null;
        name.text = "";
        problem = "";
        cadence = one?.choice.cadence ?? "";
        amount.text = one?.choice.amount ? String(one.choice.amount) : "";
        due = one?.choice.due ? one.next ?? "" : "";
        if (!one)
            Client.call("GET", "/api/money/payees", null, (failed, found) => {
                problem = failed;
                if (!failed)
                    payees = found;
            });
        open();
    }
    function put(change) {
        Client.call("PUT", "/api/money/bills", change, failed => {
            problem = failed;
            if (failed)
                return;
            Store.reloadMoney();
            close();
        });
    }
    function save() {
        const merchant = bill ? bill.merchant : picked || name.text.trim();
        const value = amount.text.trim() ? Store.amountFrom(amount.text) : null;
        if (!merchant)
            problem = "Choose who it's paid to.";
        else if (amount.text.trim() && !(value !== null && value > 0))
            problem = "That amount isn't a number above zero.";
        else if (typed && (value === null || !cadence))
            problem = "Say how much it is and how often.";
        else
            put({ merchant, cadence: cadence || null, amount: value, due: due || null });
    }

    Labeled {
        visible: !sheet.bill
        name: "Paid to"
        Picker {
            width: parent.width
            value: sheet.picked
            options: [["", "Someone not in my transactions"], ...sheet.payees.map(p => [p.merchant, `${p.merchant} · ${Store.amount(p.amount, sheet.currency)}`])]
            onChosen: who => sheet.picked = who
        }
    }
    Labeled {
        visible: !sheet.bill && sheet.picked === ""
        name: "Name"
        Field {
            id: name
            width: parent.width
            maximumLength: 60
        }
    }
    Labeled {
        name: "How often"
        Picker {
            width: parent.width
            value: sheet.cadence
            options: sheet.typed ? sheet.often : [["", "From your payments"], ...sheet.often]
            onChosen: cadence => sheet.cadence = cadence
        }
    }
    Labeled {
        name: "Amount"
        Field {
            id: amount
            width: parent.width
            placeholderText: sheet.typed ? "0.00" : "From your payments"
            inputMethodHints: Qt.ImhFormattedNumbersOnly
            onAccepted: sheet.save()
        }
    }
    Labeled {
        name: "Next due"
        DatePicker {
            width: parent.width
            value: sheet.due
            none: sheet.typed ? "Not set" : "From your payments"
            onChosen: day => sheet.due = day
        }
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: sheet.problem
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Item {
        width: parent.width
        height: 38
        TextButton {
            visible: sheet.bill !== null
            anchors.verticalCenter: parent.verticalCenter
            text: "Remove from recurring"
            color: Theme.bad
            onClicked: sheet.put({ merchant: sheet.bill.merchant, wanted: false })
        }
        Row {
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            spacing: 8
            PillButton {
                text: "Cancel"
                onClicked: sheet.close()
            }
            PillButton {
                text: "Save"
                primary: true
                onClicked: sheet.save()
            }
        }
    }
}
