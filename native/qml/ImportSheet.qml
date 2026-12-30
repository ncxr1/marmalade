// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Dialogs

// Brings in a file from a bank: shows what is in it and where it goes, then saves it.
Sheet {
    id: sheet

    property var file: null // what the engine found in it
    property var choices: [] // for each account in the file: where it goes and what a new one is called
    property bool reading: false
    property bool saving: false
    property bool columnsShown: false
    property string problem: ""
    readonly property var columns: file?.columns ?? null
    readonly property bool ready: !columns || (columns.date >= 0 && (columns.amount >= 0 || columns.out >= 0 || columns.in >= 0))
    readonly property string way: !columns ? "" : columns.out >= 0 || columns.in >= 0 || columns.amount < 0 && split ? "two" : columns.mark >= 0 || marked ? "mark"
        : columns.flipped ? "plus" : "minus"
    property bool split: false // chosen, before its columns are
    property bool marked: false
    signal finished(string said)

    title: "Import a file"
    wide: 520

    function choose() { chooser.open(); }
    function read(url) {
        if (reading || saving)
            return;
        reading = true;
        file = null;
        choices = [];
        problem = "";
        split = marked = false;
        open();
        Client.upload("/api/money/imports", url, (failed, found) => {
            reading = false;
            problem = failed;
            if (!failed)
                show(found, true);
        });
    }
    function show(found, first) {
        choices = found.accounts.map((a, i) => first || !choices[i] ? { account: a.account, skip: false, name: a.name, kind: a.kind || "cash", balance: starting(a, a.kind || "cash") }
            : Object.assign({}, choices[i], { account: choices[i].touched ? choices[i].account : a.account, balance: choices[i].typed ? choices[i].balance : starting(a, choices[i].kind) }));
        file = found;
        if (first)
            columnsShown = !ready || columns !== null && columns.unsure;
    }
    /// The balance a new account begins with, as it is typed.
    function starting(account, kind) { return account.balance === null ? "" : String(owes(kind) ? Math.abs(account.balance) : account.balance); }
    function owes(kind) { return kind === "credit" || kind === "loan"; }
    function change(index, what) { choices = choices.map((c, i) => i === index ? Object.assign({}, c, what) : c); }
    function setColumns(what) {
        problem = "";
        Client.call("POST", `/api/money/imports/${file.id}/look`, { columns: Object.assign({}, columns, what) }, (failed, found) => {
            problem = failed;
            if (!failed)
                show(found, false);
        });
    }
    function setWay(way) {
        const { amount, out, in: into } = columns;
        const one = amount >= 0 ? amount : out >= 0 ? out : into;
        split = way === "two";
        marked = way === "mark";
        setColumns(way === "two" ? { amount: -1, mark: -1, out: one, in: -1, flipped: false }
            : { amount: one, out: -1, in: -1, mark: -1, flipped: way === "plus" });
    }
    function save() {
        problem = "";
        const accounts = [];
        for (const [i, choice] of choices.entries()) {
            const found = file.accounts[i];
            if (choice.skip || choice.account) {
                accounts.push(choice.skip ? { skip: true } : { account: choice.account });
                continue;
            }
            const made = { account: 0, name: choice.name.trim(), kind: choice.kind };
            if (columns || found.balance === null) {
                const typed = Store.amountFrom(choice.balance);
                if (typed === null) {
                    problem = "Give it a name and a balance.";
                    return;
                }
                if (choice.typed || found.balance === null || owes(choice.kind))
                    made.balance = owes(choice.kind) ? -typed : typed;
            }
            if (!made.name) {
                problem = "Give it a name and a balance.";
                return;
            }
            accounts.push(made);
        }
        saving = true;
        Client.call("POST", `/api/money/imports/${file.id}/save`, { accounts }, (failed, done) => {
            saving = false;
            problem = failed;
            if (failed)
                return;
            Store.reloadMoney();
            close();
            finished((done.added === 1 ? "1 transaction added." : `${Writer.number(done.added, 0)} transactions added.`)
                + (done.known ? ` ${Writer.number(done.known, 0)} were already here.` : ""));
        });
    }

    FileDialog {
        id: chooser
        nameFilters: ["Bank files (*.ofx *.qfx *.qbo *.csv *.OFX *.QFX *.QBO *.CSV)", "All files (*)"]
        onAccepted: sheet.read(selectedFile)
    }

    component Small: Text {
        width: parent ? parent.width : 0
        visible: text !== ""
        color: Theme.dim
        font.pixelSize: Theme.small
        wrapMode: Text.Wrap
        textFormat: Text.PlainText
    }
    component ColumnPick: Labeled {
        id: pick
        property string key
        property bool may: false // it can be left out
        Picker {
            width: parent.width
            value: sheet.columns ? sheet.columns[pick.key] : -1
            options: [...(pick.may ? [[-1, "None"]] : []), ...(sheet.file?.head ?? []).map((name, i) => [i, name])]
            onChosen: column => sheet.setColumns({ [pick.key]: column })
        }
    }

    Small {
        visible: sheet.reading
        text: "Reading the file"
    }
    Small {
        visible: sheet.file !== null
        text: sheet.file ? sheet.file.name : ""
    }
    Repeater {
        model: sheet.file ? sheet.file.accounts.length : 0
        Column {
            id: one
            required property int index
            readonly property var found: sheet.file?.accounts[index] ?? ({ targets: [], sample: [], name: "", count: 0, holdings: 0, balance: null })
            readonly property var choice: sheet.choices[index] ?? ({ account: 0, skip: false, name: "", kind: "cash", balance: "" })
            readonly property var target: found.targets.find(t => t.id === choice.account) ?? null
            readonly property bool many: (sheet.file?.accounts.length ?? 0) > 1
            width: parent.width
            spacing: 12

            Rectangle {
                visible: one.index > 0
                width: parent.width
                height: 1
                color: Theme.line
            }
            Column {
                width: parent.width
                spacing: 2
                Text {
                    visible: one.many
                    width: parent.width
                    text: one.found.name
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.bold: true
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: [one.found.count === 1 ? "1 transaction" : `${Writer.number(one.found.count, 0)} transactions`,
                        one.found.holdings ? one.found.holdings === 1 ? "1 holding" : `${one.found.holdings} holdings` : "",
                        one.found.from ? one.found.from === one.found.to ? Writer.date(one.found.from) : `${Writer.date(one.found.from)} to ${Writer.date(one.found.to)}` : ""].filter(s => s).join(", ")
                    color: Theme.text
                    wrapMode: Text.Wrap
                }
            }
            Column {
                visible: sheet.columns !== null && one.found.sample.length > 0
                width: parent.width
                spacing: 6
                Repeater {
                    model: one.found.sample
                    Item {
                        id: line
                        required property var modelData
                        width: parent.width
                        height: words.height
                        Text {
                            id: day
                            width: 100
                            text: Writer.date(line.modelData.date)
                            color: Theme.dim
                            font.pixelSize: Theme.small
                        }
                        Text {
                            id: words
                            x: day.width
                            width: parent.width - x - sum.width - 12
                            text: line.modelData.text
                            textFormat: Text.PlainText
                            color: Theme.text
                            font.pixelSize: Theme.small
                            elide: Text.ElideRight
                        }
                        Text {
                            id: sum
                            anchors.right: parent.right
                            text: Store.change(line.modelData.amount, one.target?.currency)
                            color: Store.hidden ? Theme.text : Store.tone(line.modelData.amount)
                            font.pixelSize: Theme.small
                            font.features: ({ "tnum": 1 })
                        }
                    }
                }
            }
            Column {
                visible: sheet.columns !== null
                width: parent.width
                spacing: 12
                TextButton {
                    text: "Columns"
                    color: hovered ? Theme.text : Theme.dim
                    glyph: sheet.columnsShown ? "down" : "right"
                    onClicked: sheet.columnsShown = !sheet.columnsShown
                }
                Column {
                    visible: sheet.columnsShown
                    width: parent.width
                    spacing: 12
                    ColumnPick {
                        name: "Date"
                        key: "date"
                    }
                    Labeled {
                        visible: sheet.columns?.unsure ?? false
                        name: "Dates are written"
                        Picker {
                            width: parent.width
                            value: sheet.columns?.day_first ?? false
                            options: [[false, "Month first, 12/31"], [true, "Day first, 31/12"]]
                            onChosen: first => sheet.setColumns({ day_first: first })
                        }
                    }
                    ColumnPick {
                        name: "Description"
                        key: "text"
                        may: true
                    }
                    Labeled {
                        name: "Money out is"
                        Picker {
                            width: parent.width
                            value: sheet.way
                            options: [["minus", "Below zero"], ["plus", "Above zero"], ["two", "In a column of its own"], ["mark", "Marked in another column"]]
                            onChosen: way => sheet.setWay(way)
                        }
                    }
                    ColumnPick {
                        visible: sheet.way !== "two"
                        name: "Amount"
                        key: "amount"
                    }
                    ColumnPick {
                        visible: sheet.way === "mark"
                        name: "Marked in"
                        key: "mark"
                    }
                    ColumnPick {
                        visible: sheet.way === "two"
                        name: "Money out"
                        key: "out"
                    }
                    ColumnPick {
                        visible: sheet.way === "two"
                        name: "Money in"
                        key: "in"
                    }
                    ColumnPick {
                        name: "Balance"
                        key: "balance"
                        may: true
                    }
                }
            }
            Labeled {
                name: "Add to"
                Picker {
                    width: parent.width
                    value: one.choice.skip ? -1 : one.choice.account
                    options: [[0, "New account"], ...one.found.targets.map(t => [t.id, t.name]), ...(one.many ? [[-1, "Leave it out"]] : [])]
                    onChosen: account => sheet.change(one.index, { account: Math.max(0, account), skip: account < 0, touched: true })
                }
            }
            Column {
                visible: !one.choice.skip && !one.choice.account
                width: parent.width
                spacing: 12
                Labeled {
                    name: "Name"
                    Field {
                        width: parent.width
                        maximumLength: 80
                        text: one.choice.name
                        onTextEdited: sheet.change(one.index, { name: text })
                    }
                }
                Labeled {
                    name: "Type"
                    Picker {
                        width: parent.width
                        value: one.choice.kind
                        options: kinds.kinds
                        onChosen: kind => sheet.change(one.index, { kind, balance: one.choice.typed ? one.choice.balance : sheet.starting(one.found, kind) })
                    }
                }
                Labeled {
                    visible: sheet.columns !== null || one.found.balance === null
                    name: sheet.owes(one.choice.kind) ? "Amount you owe now" : "Balance now"
                    Field {
                        width: parent.width
                        placeholderText: "0.00"
                        inputMethodHints: Qt.ImhFormattedNumbersOnly
                        text: one.choice.balance
                        onTextEdited: sheet.change(one.index, { balance: text, typed: true })
                    }
                }
            }
            Small {
                text: {
                    const target = one.target;
                    if (one.choice.skip)
                        return "";
                    if (!target)
                        return sheet.columns || one.found.balance === null ? "" : `Balance ${Store.amount(one.found.balance, one.found.currency)} on ${Writer.date(one.found.balance_date)}`;
                    const known = one.found.count - target.fresh;
                    return `${Writer.number(target.fresh, 0)} new` + (known ? `, ${Writer.number(known, 0)} already here` : "")
                        + (target.balance === null ? "" : `. The balance becomes ${Store.amount(target.balance, target.currency)}.`);
                }
            }
        }
    }
    AccountSheet { id: kinds } // for its list of types
    Small {
        visible: (sheet.file?.left ?? 0) > 0 && sheet.ready
        text: sheet.file?.left === 1 ? "1 line without a date or an amount is left out." : `${sheet.file?.left ?? 0} lines without a date or an amount are left out.`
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
            anchors.verticalCenter: parent.verticalCenter
            text: "Other file"
            enabled: !sheet.reading && !sheet.saving
            onClicked: sheet.choose()
        }
        Row {
            anchors { right: parent.right; verticalCenter: parent.verticalCenter }
            spacing: 8
            PillButton {
                text: "Cancel"
                onClicked: sheet.close()
            }
            PillButton {
                text: "Import"
                primary: true
                working: sheet.saving
                enabled: sheet.file !== null && sheet.ready && !sheet.saving && sheet.choices.some(c => !c.skip)
                onClicked: sheet.save()
            }
        }
    }
}
