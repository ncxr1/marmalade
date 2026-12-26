// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

PageFrame {
    id: page

    readonly property var data: Store.money
    readonly property var link: data?.connection ?? null
    readonly property bool filled: data !== null && (data.accounts.length > 0 || link !== null)
    property string tab: "overview"
    property var filter: everything
    readonly property var everything: ({ search: "", category: "", period: "", account: 0 })
    property bool syncing: false
    property bool connecting: false
    property string problem: ""

    title: "Money"
    place: "money"
    greeting: "Ask about your money"
    ideas: ["How is this month going compared to last month?", "Where could I cut back?", "Chart my dining and groceries by month",
        "Which subscriptions do I pay for?"]
    actions: PillButton {
        visible: page.link?.kind === "simplefin"
        enabled: !page.syncing
        text: page.syncing ? "Syncing" : page.link?.last_sync ? `Synced ${Store.ago(page.link.last_sync)}` : "Sync now"
        onClicked: {
            page.syncing = true;
            Client.call("POST", "/api/money/sync", null, failed => {
                page.syncing = false;
                page.problem = failed;
                Store.reloadMoney();
            });
        }
    }

    function show(change) {
        filter = Object.assign({}, everything, change);
        tab = "transactions";
    }

    Text {
        width: parent.width
        visible: text !== ""
        text: Store.moneyProblem || page.problem || page.link?.last_error || ""
        color: Theme.bad
        wrapMode: Text.Wrap
    }
    Text {
        visible: !page.data && !Store.moneyProblem
        text: "Loading"
        color: Theme.dim
    }
    ConnectBank {
        visible: page.data !== null && !page.filled
        onByHand: adding.open()
    }
    Banner {
        visible: page.link?.kind === "sample"
        text: "This is sample data."
        action: page.connecting ? "Not now" : "Connect your bank"
        onPressed: page.connecting = !page.connecting
    }
    ConnectBank {
        visible: page.connecting && page.link?.kind === "sample"
        sample: true
        onDone: page.connecting = false
    }
    Repeater {
        model: page.link?.notices ?? []
        Banner {
            required property string modelData
            text: `SimpleFIN says: ${modelData}`
        }
    }
    Segments {
        visible: page.filled
        value: page.tab
        tight: parent.width < 480
        options: [["overview", "Overview"], ["transactions", "Transactions"], ["budgets", "Budgets"], ["bills", "Recurring"], ["accounts", "Accounts"]]
        onChosen: tab => page.tab = tab
    }
    AccountSheet { id: adding }

    component Tab: Kept {
        property string name
        on: page.filled && page.tab === name
        width: parent.width
    }
    Tab {
        name: "overview"
        sourceComponent: MoneyOverview {
            money: page.data
            onFilter: change => page.show(change)
            onBudgets: page.tab = "budgets"
        }
    }
    Tab {
        name: "transactions"
        sourceComponent: Transactions {
            money: page.data
            filter: page.filter
            onFilterChosen: change => page.filter = Object.assign({}, page.filter, change)
        }
    }
    Tab {
        name: "budgets"
        sourceComponent: Budgets { money: page.data }
    }
    Tab {
        name: "bills"
        sourceComponent: Bills {
            money: page.data
            onFilter: change => page.show(change)
        }
    }
    Tab {
        name: "accounts"
        sourceComponent: Accounts { money: page.data }
    }
}
