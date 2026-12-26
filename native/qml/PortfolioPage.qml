// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

PageFrame {
    id: page

    readonly property var data: Store.portfolio
    readonly property var portfolio: data?.portfolio ?? null
    readonly property bool filled: portfolio !== null && portfolio.positions.length > 0
    readonly property bool market: Boolean(Store.settings?.market_data)
    readonly property bool live: portfolio?.prices === "live"
    property bool refreshing: false

    title: "Portfolio"
    place: "portfolio"
    greeting: "Ask about your investments"
    ideas: ["How concentrated is my portfolio?", "Which holdings gained and lost the most?", "How much of my money is in single stocks?",
        "What would 7% a year for 20 years turn this into?"]
    actions: PillButton {
        visible: page.live
        enabled: !page.refreshing
        text: page.refreshing ? "Updating" : page.portfolio?.market_open === false ? "Market closed"
            : `Prices ${page.portfolio?.as_of ? Store.ago(page.portfolio.as_of) : ""}`
        onClicked: {
            page.refreshing = true;
            Store.refreshPortfolio(true, () => page.refreshing = false);
        }
    }

    /// "A", "A and B", "A, B and C".
    function listed(names) {
        return names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}` : names[0] ?? "";
    }
    onMarketChanged: Store.refreshPortfolio(false, null)

    // Prices move while the page is open. Nothing is fetched while the market is shut.
    Timer {
        interval: 300000
        repeat: true
        running: page.visible
        onTriggered: Store.refreshPortfolio(false, null)
    }
    Text {
        width: parent.width
        visible: text !== ""
        text: Store.portfolioProblem
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Text {
        visible: !page.data && !Store.portfolioProblem
        text: "Loading"
        color: Theme.dim
    }
    Column {
        visible: page.portfolio !== null && !page.filled
        width: parent.width
        spacing: 14
        Text {
            text: "No investments yet"
            color: Theme.text
            font.pixelSize: 20
            font.bold: true
        }
        Text {
            text: "Connect a brokerage on the Money page, or type in what you hold."
            color: Theme.text
        }
        Row {
            spacing: 8
            PillButton {
                text: "Go to Money"
                primary: true
                onClicked: Store.goPage("money")
            }
            PillButton {
                text: "Type in holdings"
                onClicked: typed.open()
            }
        }
    }
    Banner {
        visible: page.filled && page.data.connection?.kind === "sample"
        text: "This is sample data, with made-up holdings."
    }
    Loader {
        width: parent.width
        active: page.filled
        sourceComponent: Column {
            id: all
            readonly property var one: page.portfolio
            readonly property var unpaid: one.positions.filter(p => p.kind !== "cash" && p.gain === null).map(p => p.symbol || p.name)
            spacing: 32

            Hero {
                name: "Portfolio value"
                value: Store.amount(all.one.value, all.one.currency)
                figures: [
                    ...(all.one.day_change !== null ? [{ name: "Today", value: Store.change(all.one.day_change, all.one.currency),
                        note: Store.percent(all.one.day_rate ?? 0, 2, true), color: Store.tone(all.one.day_change) }] : []),
                    ...(all.one.gain !== null ? [{ name: "Gain since you bought", value: Store.change(all.one.gain, all.one.currency),
                        note: Store.percent(all.one.gain_rate ?? 0, 1, true), color: Store.tone(all.one.gain) }] : []),
                    { name: "Largest holding", value: Store.percent(all.one.top_weight) },
                    { name: "Top five", value: Store.percent(all.one.top_five_weight) }
                ]
                note: all.one.gain !== null && all.unpaid.length
                    ? `The gain leaves out ${page.listed(all.unpaid)}, because there is no record of what you paid for ${all.unpaid.length === 1 ? "it" : "them"}.` : ""
            }
            Performance {
                visible: page.market
                stamp: page.market ? `${all.one.as_of} ${all.one.value}` : ""
            }
            Banner {
                visible: !page.market
                text: `These are the prices from ${all.one.as_of ? Writer.date(all.one.as_of) : "your last sync"}. Live prices and performance come from Yahoo Finance, which is sent only the ticker symbols. Time Regulator says when the market has been open.`
                action: "Turn on"
                onPressed: Store.set({ market_data: true })
            }
            Section {
                title: "Holdings"
                control: TextButton {
                    text: "Type in holdings"
                    color: Theme.brand
                    onClicked: typed.open()
                }
                Holdings {
                    positions: all.one.positions
                    live: page.live
                    onOpened: position => about.show(position)
                }
            }
            Section {
                title: "How it's divided"
                Flow {
                    id: splits
                    readonly property var parts: [["By type", all.one.by_kind, 1], ["By account", all.one.by_account, 2],
                        ["Single stocks by sector", all.one.by_sector, 2]].filter(p => p[1].length >= p[2])
                    readonly property int across: Math.max(1, Math.min(parts.length, Math.floor((width + 40) / 340)))
                    width: parent.width
                    spacing: 40
                    Repeater {
                        model: splits.parts
                        Split {
                            required property var modelData
                            width: (splits.width - 40 * (splits.across - 1)) / splits.across
                            title: modelData[0]
                            slices: modelData[1]
                            currency: all.one.currency
                        }
                    }
                }
            }
        }
    }
    TypedHoldings {
        id: typed
        typed: page.data?.typed ?? []
        market: page.market
    }
    HoldingSheet {
        id: about
        currency: page.portfolio?.currency ?? "USD"
        market: page.market
    }
}
