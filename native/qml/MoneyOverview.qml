// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Column {
    id: page

    required property var money
    readonly property var totals: money.totals
    readonly property var pace: money.pace
    readonly property string currency: totals.currency
    readonly property var year: money.months.slice(-12)
    property string month: ""
    readonly property var shown: money.months.find(m => m.month === month) ?? money.months[money.months.length - 1] ?? null
    readonly property real most: Math.max(1, ...(shown ? shown.categories.map(c => c.amount) : []))
    signal filter(var change)
    signal budgets

    width: parent ? parent.width : 0
    spacing: 32

    Hero {
        readonly property real difference: page.pace.this_month - page.pace.last_month_same_day
        name: "Net worth"
        value: Store.amount(page.totals.net_worth, page.currency)
        figures: [
            { name: "Cash", value: Store.amount(page.totals.cash, page.currency) },
            ...(Theme.phone && !page.totals.invested ? [] : [{ name: "Investments", value: Store.amount(page.totals.invested, page.currency) }]),
            { name: "You owe", value: Store.amount(page.totals.owed, page.currency) },
            ...(page.pace.comparable ? [{ name: "Spent this month", value: Store.amount(page.pace.this_month, page.currency),
                note: Math.abs(difference) < 1 ? "same as last month by now"
                    : `${Store.amount(Math.abs(difference), page.currency, 0)} ${difference > 0 ? "more" : "less"} than last month by now` }] : [])
        ]
        note: page.totals.other_currencies.length ? `Accounts in ${page.totals.other_currencies.join(", ")} are not in these totals.` : ""
    }
    Column {
        width: parent.width
        visible: page.money.notices.length > 0
        spacing: 8
        Repeater {
            model: page.money.notices
            Rectangle {
                id: notice
                required property var modelData
                width: page.width
                height: words.height + 20
                radius: 12
                color: Theme.warnSoft
                Icon {
                    x: 14
                    anchors.verticalCenter: parent.verticalCenter
                    name: "warning"
                    size: 16
                    color: Theme.warn
                }
                Text {
                    id: words
                    x: 40
                    y: 10
                    width: parent.width - 110
                    // The words come with amounts in them.
                    text: Store.hidden ? notice.modelData.text.replace(/[-+]?[$€£¥]\s?[\d,.]*\d/g, Store.dots) : notice.modelData.text
                    textFormat: Text.PlainText
                    color: Theme.text
                    wrapMode: Text.Wrap
                }
                TextButton {
                    anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 16 }
                    text: "Look"
                    color: Theme.brand
                    onClicked: notice.modelData.merchant ? page.filter({ search: notice.modelData.merchant }) : page.budgets()
                }
            }
        }
    }
    Section {
        visible: page.year.length > 1
        title: "Income and spending"
        ChartView {
            width: parent.width
            view: ({ chart: "bar", title: "", unit: "money", currency: page.currency, hidden: Store.hidden,
                partial: page.year[page.year.length - 1]?.partial ?? false, labels: page.year.map(m => m.month),
                series: [{ name: "Income", values: page.year.map(m => m.income) }, { name: "Spending", values: page.year.map(m => m.spending) }] })
        }
    }
    Section {
        visible: page.shown !== null
        title: "Where it went"
        control: Picker {
            value: page.shown?.month ?? ""
            options: [...page.money.months].reverse().map(m => [m.month, Writer.date(m.month)])
            onChosen: month => page.month = month
        }
        Column {
            width: parent.width
            Repeater {
                model: page.shown ? page.shown.categories : []
                AbstractButton {
                    id: line
                    required property var modelData
                    width: page.width
                    height: Theme.phone ? 58 : 38
                    hoverEnabled: !Theme.phone
                    onClicked: page.filter({ category: modelData.category, period: page.shown.month })
                    background: Rectangle {
                        radius: 9
                        color: line.hovered ? Theme.soft : "transparent"
                    }
                    contentItem: Item {
                        Text {
                            x: 8
                            y: Theme.phone ? 10 : (parent.height - height) / 2
                            width: Theme.phone ? parent.width - 190 : 150
                            text: line.modelData.category
                            color: Theme.text
                            elide: Text.ElideRight
                        }
                        Rectangle {
                            x: Theme.phone ? 8 : 166
                            y: Theme.phone ? 40 : (parent.height - height) / 2
                            width: Math.max(2, (parent.width - (Theme.phone ? 16 : 166 + 190)) * Math.max(0, line.modelData.amount) / page.most)
                            height: Theme.phone ? 8 : 12
                            radius: 4
                            color: Theme.series[0]
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 60 }
                            y: Theme.phone ? 10 : (parent.height - height) / 2
                            text: Store.amount(line.modelData.amount, page.currency)
                            color: Theme.text
                            font.features: ({ "tnum": 1 })
                        }
                        Text {
                            anchors { right: parent.right; rightMargin: 8 }
                            y: Theme.phone ? 12 : (parent.height - height) / 2
                            text: page.shown.spending > 0 && line.modelData.amount > 0 ? Store.percent(line.modelData.amount / page.shown.spending, 0) : ""
                            color: Theme.dim
                            font.pixelSize: Theme.small
                        }
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
            }
        }
        Text {
            visible: page.shown !== null && !page.shown.categories.length
            text: "Nothing spent yet this month."
            color: Theme.dim
        }
    }
    Section {
        visible: page.money.cash.length > 7
        title: "Cash over time"
        ChartView {
            width: parent.width
            view: ({ chart: "line", title: "", unit: "money", currency: page.currency, hidden: Store.hidden, labels: page.money.cash.map(p => p.date),
                series: [{ name: "Cash", values: page.money.cash.map(p => p.value) }] })
        }
        Text {
            width: parent.width
            wrapMode: Text.Wrap
            text: "Worked back from today's balances through your transactions."
            color: Theme.dim
        }
    }
    Section {
        visible: page.money.net_worth.length > 7
        title: "Net worth over time"
        ChartView {
            width: parent.width
            view: ({ chart: "line", title: "", unit: "money", currency: page.currency, hidden: Store.hidden, labels: page.money.net_worth.map(p => p.date),
                series: [{ name: "Net worth", values: page.money.net_worth.map(p => p.value) }] })
        }
    }
}
