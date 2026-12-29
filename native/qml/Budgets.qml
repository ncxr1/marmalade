// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: page

    required property var money
    property string problem: ""
    readonly property string currency: money.totals.currency
    readonly property var rows: {
        const last = money.months[money.months.length - 1];
        return money.categories.filter(name => !["Income", "Transfers", "Investments"].includes(name)).map(name => ({
            name,
            limit: money.budgets.find(b => b.category === name)?.monthly ?? 0,
            spent: last?.categories.find(c => c.category === name)?.amount ?? 0,
            usual: usual(name)
        })).filter(row => row.limit || row.spent > 0 || row.usual > 0).sort((a, b) => Number(Boolean(b.limit)) - Number(Boolean(a.limit)) || b.usual - a.usual);
    }
    readonly property real total: rows.reduce((sum, row) => sum + row.limit, 0)
    readonly property real used: rows.reduce((sum, row) => sum + (row.limit ? row.spent : 0), 0)

    width: parent ? parent.width : 0
    spacing: 14

    function save(category, monthly) {
        Client.call("PUT", "/api/money/budgets", { category, monthly }, failed => {
            problem = failed;
            Store.reloadMoney();
        });
    }
    /// What a category usually costs in a month: the middle of the last full months.
    function usual(category) {
        const amounts = money.months.filter(m => !m.partial).slice(-6).map(m => m.categories.find(c => c.category === category)?.amount ?? 0).sort((a, b) => a - b);
        const middle = Math.floor(amounts.length / 2);
        return !amounts.length ? 0 : amounts.length % 2 ? amounts[middle] : (amounts[middle - 1] + amounts[middle]) / 2;
    }

    Text {
        width: parent.width
        text: page.total ? `${Store.amount(page.used, page.currency, 0)} of ${Store.amount(page.total, page.currency, 0)} budgeted this month is spent.`
            : "Set a monthly limit for a category to see how this month is going against it."
        color: Theme.dim
        wrapMode: Text.Wrap
    }
    SettingRow {
        visible: Client.canAlert && page.total > 0
        title: "Tell me when I go over"
        text: "A notification, even when Marmalade is closed."
        OnOff {
            on: Client.alerts
            onChanged: on => Client.alerts = on
        }
    }
    Text {
        visible: text !== ""
        text: page.problem
        color: Theme.bad
    }
    Column {
        width: parent.width
        Repeater {
            model: page.rows
            Item {
                id: line
                required property var modelData
                readonly property bool over: modelData.limit > 0 && modelData.spent > modelData.limit
                readonly property real share: modelData.limit ? modelData.spent / modelData.limit : 0
                width: page.width
                height: Theme.phone ? 88 : 62
                Column {
                    y: Theme.phone ? 12 : (parent.height - height) / 2
                    width: Theme.phone ? parent.width - 130 : 230
                    spacing: 2
                    Text {
                        width: parent.width
                        elide: Text.ElideRight
                        text: line.modelData.name
                        color: Theme.text
                    }
                    Text {
                        text: !line.modelData.limit ? `Usually ${Store.amount(line.modelData.usual, page.currency, 0)} a month`
                            : line.over ? `${Store.amount(line.modelData.spent - line.modelData.limit, page.currency)} over`
                            : `${Store.amount(line.modelData.limit - line.modelData.spent, page.currency)} left`
                        color: line.over ? Theme.bad : Theme.dim
                        font.pixelSize: Theme.small
                    }
                }
                Rectangle {
                    visible: line.modelData.limit > 0
                    x: Theme.phone ? 0 : 240
                    y: Theme.phone ? 70 : (parent.height - height) / 2
                    width: parent.width - (Theme.phone ? 0 : 240 + 270)
                    height: 8
                    radius: 4
                    color: Theme.soft
                    Rectangle {
                        width: parent.width * Math.min(1, line.share)
                        height: 8
                        radius: 4
                        color: line.over ? Theme.bad : line.share > 0.85 ? Theme.warn : Theme.series[0]
                    }
                }
                Text {
                    visible: !Theme.phone
                    anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 130 }
                    text: Store.amount(line.modelData.spent, page.currency) + (line.modelData.limit ? " of" : "")
                    color: Theme.text
                    font.features: ({ "tnum": 1 })
                }
                Field {
                    anchors.right: parent.right
                    y: Theme.phone ? 12 : (parent.height - height) / 2
                    width: 116
                    value: line.modelData.limit ? String(line.modelData.limit) : ""
                    placeholderText: "No limit"
                    inputMethodHints: Qt.ImhFormattedNumbersOnly
                    onSaved: text => {
                        const monthly = Number(text.replace(/[^\d.]/g, "")) || null;
                        if (monthly !== (line.modelData.limit || null))
                            page.save(line.modelData.name, monthly);
                    }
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
}
