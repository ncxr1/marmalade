// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// What opens when a holding is clicked: the user's share of it, its price and its main figures.
Sheet {
    id: sheet

    property var one: null // the position
    property string currency: "USD"
    property bool market: false
    property string span: "1y"
    property var points: null
    property string pointsSpan: ""
    property string pricesProblem: ""
    property var details: null
    property string problem: ""
    property bool whole: false
    readonly property bool known: market && Boolean(one?.symbol)
    readonly property var moved: points && points.length > 1 && pointsSpan === span ? points[points.length - 1].value / points[0].value - 1 : null
    readonly property var growth: details?.growth ?? null
    readonly property string about: details?.about ?? ""

    wide: 720
    title: one ? one.symbol || one.name : ""

    function month(day) { return new Date(`${day}T12:00:00`).toLocaleDateString(Qt.locale("en_US"), "MMM yyyy"); }
    function show(position) {
        one = position;
        points = details = null;
        problem = pricesProblem = "";
        whole = false;
        load();
        open();
    }
    function load() {
        if (!known)
            return;
        const about = one;
        const ask = `symbol=${encodeURIComponent(one.symbol)}&kind=${one.kind}`;
        loadPrices();
        Client.call("GET", `/api/portfolio/details?${ask}`, null, (failed, found) => {
            if (about !== one)
                return;
            problem = failed;
            if (!failed)
                details = found;
        });
    }
    function loadPrices() {
        const about = one;
        const asked = span;
        Client.call("GET", `/api/portfolio/prices?symbol=${encodeURIComponent(one.symbol)}&kind=${one.kind}&period=${asked}`, null, (failed, found) => {
            if (about !== one || asked !== span)
                return;
            pricesProblem = failed;
            if (failed)
                return;
            points = found;
            pointsSpan = asked;
        });
    }
    onSpanChanged: if (visible && known) loadPrices()
    onKnownChanged: if (visible) load()

    component Facts: Grid {
        id: facts
        property var rows: [] // [name, value, color]
        width: parent ? parent.width : 0
        columns: Math.max(1, Math.floor(width / 300))
        columnSpacing: 32
        Repeater {
            model: facts.rows
            Item {
                id: fact
                required property var modelData
                width: (facts.width - 32 * (facts.columns - 1)) / facts.columns
                height: Math.max(32, value.height + 12)
                Text {
                    y: 6
                    text: fact.modelData[0]
                    color: Theme.dim
                }
                Text {
                    id: value
                    anchors.right: parent.right
                    y: 6
                    width: Math.min(implicitWidth, parent.width - 130)
                    text: fact.modelData[1]
                    textFormat: Text.PlainText
                    horizontalAlignment: Text.AlignRight
                    color: fact.modelData[2] ?? Theme.text
                    wrapMode: Text.Wrap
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
    component Name: Text {
        color: Theme.text
        font.bold: true
        topPadding: 8
    }

    Item {
        width: parent.width
        height: Math.max(what.height, price.height)
        Text {
            id: what
            width: parent.width - price.width - 20
            text: {
                const kind = ({ stock: "Stock", etf: "ETF", fund: "Mutual fund", equivalent: "Cash equivalent", crypto: "Crypto", bond: "Bond" })[sheet.one?.kind] ?? "";
                const line = [kind, sheet.details?.industry || sheet.details?.sector || sheet.one?.sector].filter(Boolean).join(", ");
                return [sheet.one?.symbol && (sheet.details?.name ?? sheet.one.name), line].filter(Boolean).join(" · ");
            }
            textFormat: Text.PlainText
            color: Theme.dim
            wrapMode: Text.Wrap
        }
        Row {
            id: price
            anchors.right: parent.right
            spacing: 10
            Text {
                id: now
                text: sheet.one && sheet.one.price !== null ? Writer.fact(sheet.one.price, "price", sheet.currency) : ""
                color: Theme.text
                font.pixelSize: 19
                font.bold: true
            }
            Text {
                anchors.baseline: now.baseline
                text: sheet.one && sheet.one.day_rate !== null ? `${Store.percent(sheet.one.day_rate, 2, true)} today` : ""
                color: Store.tone(sheet.one?.day_rate)
            }
        }
    }
    Column {
        visible: sheet.known
        width: parent.width
        spacing: 10
        Item {
            width: parent.width
            height: 34
            Row {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 8
                Text {
                    text: "Price"
                    color: Theme.text
                    font.bold: true
                }
                Text {
                    text: sheet.moved === null ? "" : Store.percent(sheet.moved, 1, true)
                    color: Store.tone(sheet.moved)
                }
            }
            Segments {
                anchors.right: parent.right
                value: sheet.span
                options: [["1m", "1M"], ["3m", "3M"], ["6m", "6M"], ["1y", "1Y"], ["5y", "5Y"]]
                onChosen: span => sheet.span = span
            }
        }
        Text {
            visible: text !== ""
            width: parent.width
            text: sheet.pricesProblem || (!sheet.points ? "Getting prices" : sheet.points.length < 2 ? "There are no past prices for it." : "")
            color: sheet.pricesProblem ? Theme.bad : Theme.dim
            wrapMode: Text.Wrap
        }
        Loader {
            width: parent.width
            active: sheet.points !== null && sheet.points.length > 1
            visible: active
            opacity: sheet.pointsSpan === sheet.span ? 1 : 0.5
            sourceComponent: ChartView {
                view: ({ chart: "line", title: "", unit: "money", currency: sheet.currency, labels: sheet.points.map(p => p.date),
                    series: [{ name: sheet.one.symbol, values: sheet.points.map(p => p.value) }] })
            }
        }
    }
    Name { text: "What you hold" }
    Facts {
        rows: !sheet.one ? [] : [
            ["Value", Store.amount(sheet.one.value, sheet.currency)],
            ["Share of portfolio", Store.percent(sheet.one.weight)],
            ...(sheet.one.shares ? [["Shares", Store.hidden ? Store.dots : Writer.number(sheet.one.shares, 4)]] : []),
            ...(sheet.one.cost !== null ? [["You paid", Store.amount(sheet.one.cost, sheet.currency)]] : []),
            ...(sheet.one.gain !== null ? [["Gain", `${Store.change(sheet.one.gain, sheet.currency)} (${Store.percent(sheet.one.gain_rate ?? 0, 1, true)})`, Store.tone(sheet.one.gain)]] : []),
            ["Held in", sheet.one.accounts.join(", ")]
        ]
    }
    Name {
        visible: sheet.known
        text: "Key figures"
    }
    Text {
        visible: sheet.known && !sheet.details
        width: parent.width
        text: sheet.problem || "Looking it up"
        color: Theme.dim
        wrapMode: Text.Wrap
    }
    Facts {
        visible: sheet.details !== null
        rows: sheet.details ? sheet.details.facts.map(f => [f.name, Writer.fact(f.value, f.unit, sheet.details.currency)]) : []
    }
    Name {
        visible: Boolean(sheet.growth)
        text: "Year-over-year growth"
    }
    Grid {
        id: grown
        visible: Boolean(sheet.growth)
        width: parent.width
        columns: 3
        rowSpacing: 10
        bottomPadding: 8
        Repeater {
            // [text, color], a row at a time
            model: !sheet.growth ? [] : [
                ["", Theme.dim],
                [sheet.growth.quarter ? `Quarter ended ${sheet.month(sheet.growth.quarter)}` : "", Theme.dim],
                [sheet.growth.year ? `Full year ended ${sheet.month(sheet.growth.year)}` : "", Theme.dim],
                ...Store.flat(sheet.growth.rows, r => [
                    [r.name, Theme.dim],
                    ...[r.quarter, r.year].map(rate => rate === null ? ["–", Theme.dim] : [Store.percent(rate, 1, true), Store.tone(rate)])
                ])
            ]
            Text {
                required property int index
                required property var modelData
                width: grown.width / 3
                text: modelData[0]
                color: modelData[1]
                horizontalAlignment: index % 3 ? Text.AlignRight : Text.AlignLeft
            }
        }
    }
    Text {
        visible: sheet.about !== ""
        width: parent.width
        text: sheet.whole || sheet.about.length < 320 ? Store.safe(sheet.about)
            : `${Store.safe(sheet.about.slice(0, 280).replace(/\s\S*$/, ""))}… <a href="more">More</a>`
        textFormat: Text.StyledText
        color: Theme.text
        linkColor: Theme.brand
        lineHeight: 1.2
        wrapMode: Text.Wrap
        onLinkActivated: sheet.whole = true
        HoverHandler { cursorShape: parent.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
    }
    Text {
        visible: sheet.details !== null
        width: parent.width
        text: sheet.details ? `From ${sheet.details.source}, ${Store.ago(sheet.details.fetched_at)}. Past prices count dividends as reinvested.` : ""
        color: Theme.dim
        font.pixelSize: Theme.small
        wrapMode: Text.Wrap
    }
    Banner {
        visible: !sheet.market
        text: "Live market data adds its price history, key figures and what it does."
        action: "Turn on"
        onPressed: Store.set({ market_data: true })
    }
}
