// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// Adds an account by hand, or changes one.
Sheet {
    id: sheet

    property var account: null
    readonly property var kinds: [["cash", "Checking and cash"], ["savings", "Savings"], ["investment", "Investments"],
        ["credit", "Credit cards"], ["loan", "Loans"], ["other", "Other"]]
    property string kind: "loan"
    property bool owed: false
    property bool away: false // hidden
    property string problem: ""
    readonly property bool debt: kind === "credit" || kind === "loan"
    readonly property bool byHand: account ? account.by_hand : true
    readonly property bool byFile: account?.by_file ?? false
    // What is owed is typed as a plain number.
    readonly property real shown: !account ? 0 : account.kind !== "credit" && account.kind !== "loan" ? account.balance : byFile ? -account.balance : Math.abs(account.balance)

    title: account ? "Edit account" : "Add account"

    function show(one) {
        account = one;
        kind = one?.kind ?? "loan";
        owed = one?.owed ?? false;
        away = one?.hidden ?? false;
        problem = "";
        name.text = one?.name ?? "";
        balance.text = one ? String(shown) : "";
        open();
    }
    function done(failed) {
        problem = failed;
        if (failed)
            return;
        Store.reloadMoney();
        close();
    }
    function save() {
        const amount = byHand || byFile ? Store.amountFrom(balance.text) : shown;
        if (!account && (!name.text.trim() || amount === null)) {
            problem = "Give it a name and a balance.";
            return;
        }
        if (amount === null) {
            problem = "That balance isn't a number.";
            return;
        }
        if (!account) {
            Client.call("POST", "/api/money/accounts", { name: name.text.trim(), kind, balance: amount }, done);
            return;
        }
        const change = {};
        if (name.text.trim() && name.text.trim() !== account.name)
            change.name = name.text.trim();
        if (kind !== account.kind)
            change.kind = kind;
        if (owed !== account.owed && !account.by_hand)
            change.owed = owed;
        if (amount !== shown)
            change.balance = byFile && (account.kind === "credit" || account.kind === "loan") ? -amount : amount;
        if (away !== account.hidden)
            change.hidden = away;
        Client.call("PATCH", `/api/money/accounts/${account.id}`, change, done);
    }

    component Line: Item {
        id: line
        property string name
        property string note
        property bool on: false
        signal changed(bool on)
        width: parent ? parent.width : 0
        height: 46
        Column {
            anchors.verticalCenter: parent.verticalCenter
            Text {
                text: line.name
                color: Theme.text
            }
            Text {
                text: line.note
                color: Theme.dim
                font.pixelSize: Theme.tiny
            }
        }
        OnOff {
            anchors { verticalCenter: parent.verticalCenter; right: parent.right }
            on: line.on
            onChanged: on => line.changed(on)
        }
    }

    Labeled {
        name: "Name"
        Field {
            id: name
            width: parent.width
            maximumLength: 80
        }
    }
    Labeled {
        name: "Type"
        Picker {
            width: parent.width
            value: sheet.kind
            options: sheet.kinds
            onChosen: kind => sheet.kind = kind
        }
    }
    Labeled {
        visible: sheet.byHand || sheet.byFile
        name: (sheet.byFile ? sheet.account.kind === "credit" || sheet.account.kind === "loan" : sheet.debt) ? "Amount you owe" : "Balance"
        Field {
            id: balance
            width: parent.width
            placeholderText: "0.00"
            inputMethodHints: Qt.ImhFormattedNumbersOnly
            onAccepted: sheet.save()
        }
    }
    Text {
        visible: !sheet.account
        text: "You keep this balance up to date yourself."
        color: Theme.dim
        font.pixelSize: Theme.small
    }
    Line {
        visible: !sheet.byHand
        name: "The balance is money I owe"
        note: "For a bank that sends debt as a plain number"
        on: sheet.owed
        onChanged: on => sheet.owed = on
    }
    Line {
        visible: sheet.account !== null
        name: "Hide this account"
        note: "Leaves it out of every total, and the assistant can't see it"
        on: sheet.away
        onChanged: on => sheet.away = on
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
        PillButton {
            visible: sheet.account !== null && (sheet.byHand || sheet.byFile)
            anchors.verticalCenter: parent.verticalCenter
            text: "Hold to delete"
            danger: true
            hold: true
            onHeld: Client.call("DELETE", `/api/money/accounts/${sheet.account.id}`, null, sheet.done)
        }
        Row {
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            spacing: 8
            PillButton {
                text: "Cancel"
                onClicked: sheet.close()
            }
            PillButton {
                text: sheet.account ? "Save" : "Add"
                primary: true
                onClicked: sheet.save()
            }
        }
    }
}
