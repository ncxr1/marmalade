// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// The user's own return beside the S&P 500, for as long as there is a record of it.
Section {
    id: section

    property string stamp // changes with the prices
    property string period: "all"
    property var found: undefined // null when there is nothing to work it out from
    property string foundPeriod: ""
    property string problem: ""
    readonly property real tracked: found ? (Date.now() - new Date(found.since).getTime()) / 86400000 : 0
    // Only the periods that leave something out of what is on record.
    readonly property var shorter: [["1m", "1M", 31], ["3m", "3M", 92], ["6m", "6M", 183], ["1y", "1Y", 366], ["5y", "5Y", 1827]].filter(p => p[2] < tracked)

    title: "Your performance"
    control: Segments {
        visible: section.shorter.length > 0
        value: section.period
        options: [...section.shorter, ["all", "All"]]
        onChosen: period => section.period = period
    }

    function load() {
        if (!stamp)
            return;
        const asked = period;
        Client.call("GET", `/api/portfolio/performance?period=${asked}`, null, (failed, answer) => {
            if (asked !== period)
                return;
            problem = failed;
            if (failed)
                return;
            found = answer ?? null;
            foundPeriod = asked;
        });
    }
    onStampChanged: load()
    onPeriodChanged: load()

    Text {
        width: parent.width
        visible: text !== ""
        text: section.problem
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: section.found === undefined ? section.problem ? "" : "Getting prices"
            : section.found === null ? "There are no prices to work it out from."
            : section.found.portfolio.length < 2 ? `Marmalade started keeping track on ${Writer.date(section.found.since)} and can't see what you held before. The chart appears after the next day the market trades.` : ""
        color: Theme.dim
        wrapMode: Text.Wrap
    }
    Loader {
        width: parent.width
        active: Boolean(section.found) && section.found.portfolio.length > 1
        visible: active
        opacity: section.foundPeriod === section.period ? 1 : 0.5
        sourceComponent: Column {
            id: shown
            readonly property var one: section.found
            spacing: 16
            ChartView {
                width: parent.width
                view: ({ chart: "line", title: "", unit: "percent", labels: shown.one.portfolio.map(p => p.date),
                    series: [{ name: "You", values: shown.one.portfolio.map(p => p.value) }, { name: "S&P 500", values: shown.one.benchmark.map(p => p.value) }] })
            }
            Flow {
                width: parent.width
                spacing: 14
                Repeater {
                    model: [
                        { name: "You", value: Store.percent(shown.one.change, 1, true), color: Store.tone(shown.one.change), tip: "" },
                        { name: "S&P 500", value: Store.percent(shown.one.benchmark_change, 1, true), color: Store.tone(shown.one.benchmark_change), tip: "" },
                        ...(shown.one.volatility !== null ? [{ name: "Volatility", value: Store.percent(shown.one.volatility), color: Theme.text,
                            tip: "How much the value swings in a year. The S&P 500 is usually around 15%." }] : []),
                        ...(shown.one.beta !== null ? [{ name: "Beta", value: shown.one.beta.toFixed(2), color: Theme.text,
                            tip: "How strongly it moves with the S&P 500. 1 is the same, above 1 is more." }] : []),
                        { name: "Worst drop", value: Store.percent(shown.one.worst_drop), color: Store.tone(shown.one.worst_drop),
                            tip: "The largest fall from a high point in this period." }
                    ]
                    Column {
                        id: stat
                        required property var modelData
                        spacing: 2
                        rightPadding: 30
                        HoverHandler { id: over }
                        Tip {
                            visible: over.hovered && stat.modelData.tip !== ""
                            text: stat.modelData.tip
                        }
                        Text {
                            text: stat.modelData.name
                            color: Theme.dim
                            font.pixelSize: 13
                        }
                        Text {
                            text: stat.modelData.value
                            color: stat.modelData.color
                            font.pixelSize: 17
                            font.bold: true
                        }
                    }
                }
            }
            Text {
                width: parent.width
                text: `What you really held each day since ${Writer.date(shown.one.since)}, dividends included. Money you add or take out doesn't count as a gain or a loss. There is no record from before that day.`
                    + (shown.one.covered < 0.995 ? ` Covers ${Store.percent(shown.one.covered, 0)} of your holdings.` : "")
                    + (shown.one.volatility === null ? ` Volatility and beta appear after three weeks of trading days; there ${shown.one.days === 1 ? "is 1" : `are ${shown.one.days}`} so far.` : "")
                color: Theme.dim
                wrapMode: Text.Wrap
                lineHeight: 1.15
            }
        }
    }
}
