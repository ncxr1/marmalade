// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: page

    required property var money
    required property var filter
    property var found: null // { items, count, total }
    property string problem: ""
    property string saved: ""
    property var offer: null // to put all of a merchant's payments in the same category
    readonly property string currency: money.totals.currency
    readonly property bool filtered: Boolean(filter.search || filter.category || filter.period || filter.account)
    readonly property var categories: money.categories.map(name => [name, name])
    readonly property bool roomy: width > 820
    signal filterChosen(var change)

    width: parent ? parent.width : 0
    spacing: 14

    function address(offset, limit) {
        const parts = Object.entries(Object.assign({}, filter, { offset, limit })).filter(([, value]) => value);
        return "/api/money/transactions?" + parts.map(([name, value]) => `${name}=${encodeURIComponent(value)}`).join("&");
    }
    function load(offset, many) {
        const asked = filter;
        Client.call("GET", address(offset, many ?? 100), null, (failed, page) => {
            problem = failed;
            if (failed || asked !== filter)
                return;
            found = offset && found ? Object.assign({}, page, { items: [...found.items, ...page.items] }) : page;
        });
    }
    function choose(payment, category, every) {
        Client.call("PATCH", `/api/money/transactions/${payment.id}`, { category, every }, failed => {
            problem = failed;
            if (failed)
                return;
            offer = every ? null : { payment, category };
            Store.reloadMoney();
        });
    }
    function save() {
        Client.call("GET", address(0, 5000), null, (failed, page) => {
            problem = failed;
            if (failed)
                return;
            const file = Writer.saveCsv("Transactions", [["Date", "Merchant", "Description", "Category", "Account", "Amount"],
                ...page.items.map(t => [t.date, t.merchant, t.description, t.category, t.account, t.amount])]);
            problem = file.problem;
            saved = file.path;
        });
    }
    onFilterChanged: load(0)
    onMoneyChanged: if (found) load(0, Math.max(100, found.items.length)) // what is on screen stays
    Component.onCompleted: load(0)

    Timer {
        id: typing
        interval: 200
        onTriggered: page.filterChosen({ search: search.text })
    }
    Flow {
        width: parent.width
        spacing: 8
        Field {
            id: search
            width: Theme.phone ? parent.width : 260
            placeholderText: "Search transactions"
            Component.onCompleted: text = page.filter.search
            onTextEdited: typing.restart()
        }
        Picker {
            value: page.filter.category
            options: [["", "All categories"], ...page.categories]
            onChosen: category => page.filterChosen({ category })
        }
        Picker {
            value: page.filter.period
            options: [["", "All time"], ["30d", "Last 30 days"], ["60d", "Last 60 days"], ["90d", "Last 90 days"], ["180d", "Last 6 months"],
                ["365d", "Last 12 months"], ...[...page.money.months].reverse().map(m => [m.month, Writer.date(m.month)])]
            onChosen: period => page.filterChosen({ period })
        }
        Picker {
            value: page.filter.account
            options: [[0, "All accounts"], ...page.money.accounts.filter(a => !a.hidden).map(a => [a.id, a.name])]
            onChosen: account => page.filterChosen({ account })
        }
        IconButton {
            glyph: "download"
            text: "Save as CSV"
            onClicked: page.save()
        }
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: page.problem
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Text {
        visible: page.saved !== ""
        text: Theme.phone ? "Saved in Downloads." : `Saved in Downloads as ${page.saved.split("/").pop()}.`
        color: Theme.dim
    }
    Rectangle {
        visible: page.offer !== null
        width: parent.width
        height: question.height + 20
        radius: 12
        color: Theme.soft
        Text {
            id: question
            x: 14
            y: 10
            width: parent.width - 28
            text: page.offer ? `Put every ${Store.safe(page.offer.payment.merchant)} transaction in ${Store.safe(page.offer.category)}, from now on too?`
                + " &nbsp;<a href=\"yes\">Yes, all of them</a> &nbsp;<a href=\"no\">Just this one</a>" : ""
            textFormat: Text.StyledText
            color: Theme.text
            linkColor: Theme.brand
            wrapMode: Text.Wrap
            onLinkActivated: link => link === "yes" ? page.choose(page.offer.payment, page.offer.category, true) : page.offer = null
            HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
        }
    }
    Text {
        visible: page.found !== null && (page.filtered || !page.found.count)
        text: !page.found ? "" : page.found.count ? `${Writer.number(page.found.count, 0)} transactions, ${Store.amount(page.found.total, page.currency)} in total` : "No transactions match."
        color: Theme.dim
    }
    Column {
        width: parent.width
        Repeater {
            model: page.found ? page.found.items.length : 0
            Item {
                id: line
                required property int index
                readonly property var one: page.found.items[index] ?? ({ date: "", merchant: "", description: "", category: "", account: "", amount: 0, currency: "USD" })
                readonly property bool told: one.description.toLowerCase() !== one.merchant.toLowerCase()
                width: page.width
                height: Theme.phone ? 72 : told ? 54 : 42
                Text {
                    visible: !Theme.phone
                    anchors.verticalCenter: parent.verticalCenter
                    width: 110
                    text: Writer.date(line.one.date)
                    color: Theme.dim
                }
                Column {
                    anchors.verticalCenter: Theme.phone ? undefined : parent.verticalCenter
                    x: Theme.phone ? 0 : 116
                    y: Theme.phone ? 9 : 0
                    width: Theme.phone ? parent.width - amount.width - 16 : parent.width - 116 - (page.roomy ? 520 : 280)
                    Row {
                        spacing: 8
                        Text {
                            width: Math.min(implicitWidth, parent.parent.width - (line.one.pending ? 70 : 0))
                            text: line.one.merchant || "–"
                            textFormat: Text.PlainText
                            color: Theme.text
                            elide: Text.ElideRight
                        }
                        Text {
                            visible: line.one.pending === true
                            text: "Pending"
                            color: Theme.dim
                            font.pixelSize: Theme.tiny
                        }
                    }
                    Text {
                        visible: line.told && !Theme.phone
                        width: parent.width
                        text: line.one.description
                        textFormat: Text.PlainText
                        color: Theme.dim
                        font.pixelSize: Theme.tiny
                        elide: Text.ElideRight
                    }
                }
                Text {
                    visible: Theme.phone
                    y: 42
                    text: Writer.date(line.one.date)
                    color: Theme.dim
                    font.pixelSize: Theme.small
                }
                Picker {
                    anchors { verticalCenter: Theme.phone ? undefined : parent.verticalCenter; bottom: Theme.phone ? parent.bottom : undefined }
                    x: parent.width - (Theme.phone ? width - 2 : page.roomy ? 510 : 270)
                    width: Theme.phone ? implicitWidth : 150
                    plain: true
                    value: line.one.category
                    options: page.categories
                    onChosen: category => page.choose(line.one, category, false)
                }
                Text {
                    anchors.verticalCenter: parent.verticalCenter
                    visible: page.roomy
                    x: parent.width - 350
                    width: 230
                    text: line.one.account
                    textFormat: Text.PlainText
                    color: Theme.dim
                    elide: Text.ElideRight
                }
                Text {
                    id: amount
                    anchors { verticalCenter: Theme.phone ? undefined : parent.verticalCenter; right: parent.right }
                    y: Theme.phone ? 9 : 0
                    text: (line.one.amount > 0 && !Store.hidden ? "+" : "") + Store.amount(line.one.amount, line.one.currency)
                    color: line.one.amount > 0 && !Store.hidden ? Theme.good : Theme.text
                    font.features: ({ "tnum": 1 })
                }
                Rectangle {
                    anchors.bottom: parent.bottom
                    width: parent.width
                    height: 1
                    color: Theme.line
                }
            }
        }
    }
    PillButton {
        visible: page.found !== null && page.found.items.length < page.found.count
        text: "Show more"
        onClicked: page.load(page.found.items.length)
    }
}
