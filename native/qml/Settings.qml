// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Popup {
    id: dialog

    readonly property var all: Store.all
    readonly property var settings: Store.settings
    readonly property var sections: [["general", "General", "settings"], ["chat", "Chat", "chat"], ["model", "Model", "model"],
        ["hardware", "Hardware", "hardware"], ["sources", "Web and markets", "globe"], ["finance", "Finance", "portfolio"],
        ["data", "Your data", "data"]].filter(s => !Theme.phone || s[0] !== "hardware").map(s => Theme.phone && s[0] === "sources" ? ["sources", "Web", "globe"] : s)
    readonly property bool menu: Theme.phone && Store.section === "menu"
    readonly property var lengths: [4096, 8192, 16384, 32768, 65536, 131072]

    parent: Overlay.overlay
    anchors.centerIn: Theme.phone ? null : parent
    width: !parent ? 940 : Theme.phone ? parent.width : Math.min(940, parent.width - 40)
    height: !parent ? 680 : Theme.phone ? parent.height : Math.min(680, parent.height - 40)
    padding: 0
    modal: true
    focus: true
    visible: Store.section !== "" && all !== null
    onClosed: Store.section = ""
    onOpened: Store.refreshSettings()
    Overlay.modal: Rectangle { color: "#73000000" }
    background: Rectangle {
        radius: Theme.phone ? 0 : 18
        color: Theme.bg
        border.color: Theme.line
        border.width: Theme.phone ? 0 : 1
    }

    function choices(values, words) { return values.map(v => [v, words(v)]); }
    function site(url) { return url.replace(/^https?:\/\//, "").replace(/\/v1$/, ""); }

    contentItem: Item {
        Keys.onBackPressed: event => {
            if (dialog.menu)
                dialog.close();
            else
                Store.section = "menu";
        }
        TopBar {
            id: top
            visible: Theme.phone
            back: true
            title: dialog.menu ? "Settings" : heading.text
            onGoBack: dialog.menu ? dialog.close() : Store.section = "menu"
        }
        Column {
            visible: dialog.menu
            y: top.height
            x: 8
            width: parent.width - 16
            Repeater {
                model: dialog.sections
                SideRow {
                    required property var modelData
                    text: modelData[1]
                    glyph: modelData[2]
                    onClicked: Store.section = modelData[0]
                }
            }
        }
        Rectangle {
            id: nav
            visible: !Theme.phone
            x: 1
            y: 1
            width: 210
            height: parent.height - 2
            radius: 17
            color: Theme.side
            Rectangle { // straight on the right side
                x: 30
                width: parent.width - 30
                height: parent.height
                color: parent.color
            }
            Glide {
                id: chosen
                radius: 9
                color: Theme.hover
            }
            Column {
                anchors { fill: parent; margins: 10 }
                spacing: 2
                IconButton {
                    glyph: "close"
                    Accessible.name: "Close settings"
                    onClicked: dialog.close()
                }
                Item { width: 1; height: 6 }
                Repeater {
                    model: dialog.sections
                    SideRow {
                        required property var modelData
                        text: modelData[1]
                        glyph: modelData[2]
                        mark: chosen
                        active: Store.section === modelData[0]
                        onClicked: Store.section = modelData[0]
                    }
                }
            }
        }
        Text {
            id: heading
            visible: !Theme.phone
            x: nav.width + 28
            y: 24
            text: dialog.sections.find(s => s[0] === Store.section)?.[1] ?? ""
            color: Theme.text
            font.pixelSize: 20
            font.bold: true
        }
        Flickable {
            id: body
            visible: !dialog.menu
            anchors { fill: parent; leftMargin: Theme.phone ? Theme.margin : nav.width + 28; topMargin: 64; bottomMargin: Theme.phone ? 0 : 12; rightMargin: Theme.phone ? 0 : 4 }
            contentHeight: page.height + 12
            Reveal { area: body }
            clip: true
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: Bar {}
            Column {
                id: page
                width: body.width - (Theme.phone ? Theme.margin : 24)
                Repeater {
                    model: [["general", general], ["chat", chatPart], ["model", modelPart], ["hardware", hardware], ["sources", sources],
                        ["finance", finance], ["data", dataPart]]
                    Kept {
                        required property var modelData
                        on: dialog.visible && Store.section === modelData[0]
                        width: page.width
                        sourceComponent: modelData[1]
                    }
                }
            }
            Connections {
                target: Store
                function onSectionChanged() { body.contentY = 0; }
            }
        }
    }

    Component {
        id: general
        Column {
            SettingRow {
                title: "Theme"
                Segments {
                    value: dialog.settings.theme
                    options: [["system", "System"], ["light", "Light"], ["dark", "Dark"]]
                    onChosen: theme => Store.set({ theme })
                }
            }
            SettingRow {
                title: "Hide amounts"
                text: Theme.phone ? "Shows dots instead of money." : "Shows dots instead of money on the Money and Portfolio pages."
                OnOff {
                    on: dialog.settings.hide_amounts
                    onChanged: hide_amounts => Store.set({ hide_amounts })
                }
            }
            SettingRow {
                title: "New chats start in"
                setting: "default_mode"
                text: "Finance can look things up in your accounts. You can switch it in any chat."
                Segments {
                    value: dialog.settings.default_mode
                    options: [["chat", "Chat"], ["finance", "Finance"]]
                    onChosen: default_mode => Store.set({ default_mode })
                }
            }
        }
    }
    Component {
        id: chatPart
        Column {
            SettingRow {
                title: "Answer length"
                Segments {
                    value: dialog.settings.reply_length
                    options: [["short", "Short"], ["normal", "Normal"], ["detailed", "Detailed"]]
                    onChosen: reply_length => Store.set({ reply_length })
                }
            }
            SettingRow {
                title: "Style"
                text: "Precise gives steadier answers and is better with numbers."
                Segments {
                    value: dialog.settings.temperature <= 0.4 ? "precise" : dialog.settings.temperature <= 0.8 ? "balanced" : "creative"
                    options: [["precise", "Precise"], ["balanced", "Balanced"], ["creative", "Creative"]]
                    onChosen: style => Store.set({ temperature: { precise: 0.3, balanced: 0.7, creative: 1 }[style] })
                }
            }
            SettingRow {
                title: "Think first"
                setting: "thinking"
                text: Store.canThink ? "The model works a question out before answering. Slower." : "The model you use now can't do this."
                OnOff {
                    on: dialog.settings.thinking && Store.canThink
                    enabled: Store.canThink
                    onChanged: thinking => Store.set({ thinking })
                }
            }
            SettingRow {
                id: own
                title: "Your instructions"
                text: "What Marmalade should know about you or do in every chat."
                stacked: true
                Writing {
                    width: own.width
                    value: dialog.settings.instructions
                    placeholder: "For example: I'm paid every two weeks. Round to whole dollars."
                    onSaved: instructions => Store.set({ instructions })
                }
            }
        }
    }
    Component {
        id: modelPart
        Column {
            id: part
            readonly property bool managed: dialog.settings.engine_source === "managed"
            readonly property var engine: Store.engine ?? dialog.all.engine
            readonly property bool running: engine.state === "running"
            readonly property var offers: dialog.all.engine_offers
            property string problem: ""
            function act(what) {
                Client.call("POST", `/api/engine/${what}`, what === "start" ? {} : null, failed => {
                    problem = failed;
                    Store.refreshSettings();
                });
            }
            SettingRow {
                visible: !Theme.phone
                title: "Where the model runs"
                setting: "engine_source"
                text: part.managed ? "On this computer. Marmalade starts and stops it for you."
                    : "With an online service, or an engine you started yourself."
                Segments {
                    value: dialog.settings.engine_source
                    options: [["managed", "In Marmalade"], ["external", "Somewhere else"]]
                    onChosen: engine_source => Store.set({ engine_source })
                }
            }
            // --- somewhere else
            SettingRow {
                id: address
                visible: !part.managed
                title: "Address"
                setting: "engine_url"
                stacked: true
                text: "Any service or engine with an OpenAI-compatible address works." + (dialog.all.engine_places.length
                    ? " Switch to " + dialog.all.engine_places.map(url => `<a href="${url.replace(/^https:/, "at:")}">${dialog.site(url)}</a>`).join(", ") + "." : "")
                onLink: to => Store.set({ engine_url: to.replace(/^at:/, "https:") })
                Field {
                    width: address.width
                    value: Theme.phone && !dialog.settings.engine_model && dialog.settings.engine_url === "http://127.0.0.1:8081/v1" ? "" : dialog.settings.engine_url
                    placeholderText: "https://"
                    inputMethodHints: Qt.ImhUrlCharactersOnly | Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                    onSaved: engine_url => Store.set({ engine_url })
                }
            }
            KeyRow {
                visible: !part.managed
                title: "Key"
                has: dialog.all.engine_key
                path: "/api/engine/key"
                text: has ? `Saved in ${Store.keyPlace}. It is only ever sent to this address.`
                    : `Online services give you one. It is kept in ${Store.keyPlace} and only sent to this address.`
            }
            SettingRow {
                visible: !part.managed && !(Theme.phone && !dialog.settings.engine_model && dialog.settings.engine_url === "http://127.0.0.1:8081/v1")
                title: "Model"
                text: !part.running ? part.engine.error || "Not connected."
                    : !part.offers.length ? "It doesn't list its models. Type the name of the one to use."
                    : part.engine.model ? `Connected${part.engine.context ? `, with room for a ${Store.tokens(part.engine.context)} conversation` : ""}.`
                    : "Connected. Choose which model to use."
                Row {
                    Picker {
                        visible: part.offers.length > 0
                        value: dialog.all.engine_model
                        options: part.offers.map(o => [o.id, Store.pretty(o.name)])
                        onChosen: engine_model => Store.set({ engine_model })
                    }
                    Field {
                        visible: part.running && !part.offers.length
                        value: dialog.settings.engine_model ?? ""
                        inputMethodHints: Qt.ImhNoPredictiveText | Qt.ImhNoAutoUppercase
                        onSaved: name => Store.set({ engine_model: name.trim() || null })
                    }
                }
            }
            SettingRow {
                visible: !part.managed && part.running && dialog.all.engine.context === null
                title: "Conversation length"
                text: "How much of a chat the model can keep in mind. This one doesn't say, so set it if you know it."
                Picker {
                    value: dialog.settings.context
                    options: [[0, "Automatic"], ...dialog.choices([...dialog.lengths, 262144, 1048576], Store.tokens)]
                    onChosen: context => Store.set({ context })
                }
            }
            // --- in Marmalade
            SettingRow {
                visible: part.managed
                title: "Model"
                setting: "model_file"
                problem: part.problem
                text: !dialog.all.models.length ? "None on this computer yet. Add a model file (.gguf), or choose Somewhere else above to use an online service."
                    : dialog.all.plan?.summary ?? "Choose one of your models."
                Row {
                    PillButton {
                        visible: !dialog.all.models.length
                        text: "Open folder"
                        onClicked: part.act("models/open")
                    }
                    Picker {
                        visible: dialog.all.models.length > 0
                        value: dialog.all.model_file
                        options: dialog.all.models.map(m => [m.file, m.fits ? m.name : `${m.name} (doesn't fit)`])
                        onChosen: model_file => Store.set({ model_file })
                    }
                }
            }
            SettingRow {
                visible: part.managed
                title: "Status"
                text: ({ running: `Running${part.engine.context ? ` with a ${Store.tokens(part.engine.context)} conversation` : ""}.`,
                         loading: "Loading the model.", failed: part.engine.error || "It stopped by itself." })[part.engine.state]
                    ?? (dialog.all.model_file ? "Not running. It starts with your next message." : "Not running.")
                    + (part.engine.restart ? ` ${part.engine.restart} The change takes effect with your next message.` : "")
                Row {
                    spacing: 8
                    PillButton {
                        visible: part.engine.managed && Boolean(part.engine.restart)
                        text: "Restart now"
                        onClicked: part.act("start")
                    }
                    PillButton {
                        text: part.engine.managed ? "Stop" : "Start now"
                        enabled: part.engine.managed || Boolean(dialog.all.model_file)
                        onClicked: part.act(part.engine.managed ? "stop" : "start")
                    }
                }
            }
            SettingRow {
                visible: part.managed
                title: "Run on"
                setting: "device"
                text: dialog.all.memory.gpu_total
                    ? `Automatic uses the graphics card when the model fits. It has ${Store.gigabytes(dialog.all.memory.gpu_free ?? 0)} of ${Store.gigabytes(dialog.all.memory.gpu_total)} free.`
                    : "No supported graphics card was found, so models run on the CPU."
                Segments {
                    value: dialog.settings.device
                    options: [["auto", "Automatic"], ["gpu", "Graphics card"], ["cpu", "CPU"]]
                    onChosen: device => Store.set({ device })
                }
            }
            SettingRow {
                visible: part.managed
                title: "Conversation length"
                setting: "context"
                text: "How much of a chat the model can keep in mind. Automatic picks the longest that fits in memory."
                Picker {
                    readonly property real limit: dialog.all.models.find(m => m.file === dialog.all.model_file)?.context ?? Infinity
                    readonly property var plan: dialog.all.plan
                    value: dialog.settings.context
                    options: [[0, `Automatic${plan?.fits && !value ? ` (${Store.tokens(plan.context)})` : ""}`],
                        ...dialog.choices([...new Set([...dialog.lengths.filter(n => n <= limit), ...(value ? [value] : [])])].sort((a, b) => a - b), Store.tokens)]
                    onChosen: context => Store.set({ context })
                }
            }
            SettingRow {
                visible: part.managed
                title: "Start with Marmalade"
                text: "Loads the model as soon as the app opens, so the first answer is faster."
                OnOff {
                    on: dialog.settings.start_on_open
                    onChanged: start_on_open => Store.set({ start_on_open })
                }
            }
            SettingRow {
                visible: part.managed
                title: "Stop when not used"
                text: "Gives the memory back. The next message starts the model again."
                Picker {
                    value: dialog.settings.stop_when_idle
                    options: dialog.choices([...new Set([0, 5, 15, 30, 60, value])], n => n ? `After ${n} minutes` : "Never")
                    onChosen: stop_when_idle => Store.set({ stop_when_idle })
                }
            }
        }
    }
    Component {
        id: hardware
        Column {
            id: machine
            property var reading: null
            property string problem: ""
            readonly property var plan: dialog.settings.engine_source === "managed" ? dialog.all.plan : null
            readonly property real ofEngine: reading ? reading.cards.reduce((sum, card) => sum + card.engine, 0) : 0
            function inUse(a) { return `${Store.gigabytes(a.used)} of ${Store.gigabytes(a.total)} in use, ${Store.gigabytes(a.free)} free`; }
            Timer {
                interval: 2000
                repeat: true
                running: machine.visible
                triggeredOnStart: true
                onTriggered: Client.call("GET", "/api/hardware", null, (failed, found) => {
                    machine.problem = failed;
                    if (!failed)
                        machine.reading = found;
                })
            }
            Text {
                visible: !machine.reading
                text: machine.problem || "Reading"
                color: machine.problem ? Theme.bad : Theme.dim
            }
            Meter {
                visible: Boolean(machine.reading?.ram)
                title: "Memory"
                text: visible ? machine.inUse(machine.reading.ram) : ""
                used: machine.reading?.ram?.used ?? 0
                total: machine.reading?.ram?.total ?? 1
                engine: machine.reading?.engine_ram ?? 0
            }
            Repeater {
                model: machine.reading ? machine.reading.cards.length : 0
                Column {
                    id: card
                    required property int index
                    readonly property var one: machine.reading.cards[index] ?? ({ used: 0, total: 1, free: 0, engine: 0, load: null, name: "" })
                    width: machine.width
                    Meter {
                        title: "Graphics memory"
                        text: `${machine.inUse(card.one)}, on the ${card.one.name}`
                        used: card.one.used
                        total: card.one.total
                        engine: card.one.engine
                    }
                    Meter {
                        visible: card.one.load !== null
                        title: "Graphics load"
                        text: `${card.one.load}% busy`
                        used: card.one.load ?? 0
                        total: 100
                    }
                }
            }
            SettingRow {
                visible: machine.reading !== null && !machine.reading.cards.length
                title: "Graphics card"
                text: "Readings need an NVIDIA card, and none was found."
            }
            SettingRow {
                visible: machine.reading !== null
                title: "Model engine"
                text: machine.reading?.away ? `Your model runs with ${machine.reading.away}, so it uses none of this computer's memory.`
                    : machine.reading?.running ? `Using ${Store.gigabytes(machine.reading.engine_ram)} of memory${machine.ofEngine ? ` and ${Store.gigabytes(machine.ofEngine)} of graphics memory` : ""}.`
                    : "Not running."
            }
            SettingRow {
                visible: machine.plan !== null
                title: "Loading your model"
                text: machine.plan?.fits ? machine.plan.summary : ""
                problem: machine.plan && !machine.plan.fits ? machine.plan.problem ?? machine.plan.summary : ""
            }
        }
    }
    Component {
        id: sources
        Column {
            id: web
            readonly property var searches: dialog.all.searches
            readonly property var names: searches.map(s => s.id === "own" ? `${s.name} (your model's own)` : s.name)
            SettingRow {
                title: "Search the web"
                text: "Lets any chat look things up. A search service gets the search words and the pages to open, and nothing about your accounts."
                OnOff {
                    on: dialog.settings.web_search
                    onChanged: web_search => Store.set({ web_search })
                }
            }
            SettingRow {
                visible: dialog.settings.web_search
                title: "Search with"
                text: `Automatic uses everything you have${web.names.length > 1 ? ", in this order" : ""}: ${web.names.join(", ")}.`
                Picker {
                    value: web.searches.some(s => s.id === dialog.settings.search_service) ? dialog.settings.search_service : "auto"
                    options: [["auto", "Automatic"], ...web.searches.map(s => [s.id, s.name])]
                    onChosen: search_service => Store.set({ search_service })
                }
            }
            SettingRow {
                visible: !Theme.phone
                title: "Live market data"
                setting: "market_data"
                text: "Prices and company figures from Yahoo Finance. TradingView and CoinGecko fill in when it has no answer, and Forex Factory has the week's economic events. They are sent only ticker symbols, never your amounts."
                OnOff {
                    on: dialog.settings.market_data
                    onChanged: market_data => Store.set({ market_data })
                }
            }
            Repeater {
                model: [["tinyfish", "TinyFish", "Web search.", "https://agent.tinyfish.ai/sign-up"], ["exa", "Exa", "Web search.", "https://dashboard.exa.ai/api-keys"],
                    ["tavily", "Tavily", "Web search.", "https://app.tavily.com/home"], ["firecrawl", "Firecrawl", "Finance search.", "https://www.firecrawl.dev/app/api-keys"]]
                KeyRow {
                    required property var modelData
                    title: modelData[1]
                    has: dialog.all.keys[modelData[0]]
                    path: `/api/keys/${modelData[0]}`
                    text: modelData[2] + (has ? "" : ` <a href="${modelData[3]}">Get a key</a>`)
                }
            }
        }
    }
    Component {
        id: finance
        Column {
            id: bank
            readonly property var link: Store.money?.connection ?? null
            readonly property bool real: link?.kind === "simplefin"
            onVisibleChanged: if (visible) Store.refreshMoney()
            SettingRow {
                title: "Bank connection"
                text: bank.real ? `Connected through SimpleFIN, which can only read. ${bank.link.last_sync ? `Synced ${Store.ago(bank.link.last_sync)}.` : "Not synced yet."}`
                    : bank.link ? "You're looking at sample data. Connecting a bank replaces it." : "Connect your bank through SimpleFIN on the Money page."
                PillButton {
                    text: bank.real ? "Disconnect" : bank.link ? "Remove sample data" : "Connect"
                    onClicked: {
                        if (bank.link) {
                            leaving.open();
                            return;
                        }
                        dialog.close();
                        Store.goPage("money");
                    }
                }
            }
            SettingRow {
                title: "Sync every day"
                setting: "auto_sync"
                text: "Brings in new transactions once a day while Marmalade is open."
                OnOff {
                    on: dialog.settings.auto_sync
                    onChanged: auto_sync => Store.set({ auto_sync })
                }
            }
            SettingRow {
                visible: !Theme.phone
                title: "Run calculations as code"
                setting: "code_tool"
                text: "Lets the assistant write small programs for things like loan schedules. They run sealed off, without files or internet."
                OnOff {
                    on: dialog.settings.code_tool
                    onChanged: code_tool => Store.set({ code_tool })
                }
            }
            SettingRow {
                title: "Lookups per answer"
                text: "How many times it may go back for more before it has to answer."
                Picker {
                    value: dialog.settings.tool_rounds
                    options: dialog.choices([...new Set([4, 8, 12, 20, value])].sort((a, b) => a - b), n => `Up to ${n}`)
                    onChosen: tool_rounds => Store.set({ tool_rounds })
                }
            }
            Confirm {
                id: leaving
                title: bank.real ? "Disconnect your bank?" : "Remove the sample data?"
                text: bank.real ? `This deletes the accounts and transactions it brought from this ${Theme.phone ? "phone" : "computer"}. To connect again you need a new SimpleFIN token.`
                    : "The sample accounts, transactions and budgets go away."
                action: bank.real ? "Disconnect" : "Remove"
                onConfirmed: Client.call("DELETE", "/api/money/connection", null, () => Store.reloadMoney())
            }
        }
    }
    Component {
        id: dataPart
        Column {
            readonly property var can: dialog.all.abilities
            SettingRow {
                title: "Where it is"
                text: Theme.phone ? "Chats, accounts and settings stay on this phone. They aren't in its backups, so they go away with the app." : `Chats, accounts and settings are in ${Store.safe(dialog.all.data_dir)} on this computer.`
            }
            SettingRow {
                title: "Encryption"
                text: dialog.all.key_place === "phone" ? "Your chats and accounts are encrypted. The key is in this phone's own key store, so there is no password to type."
                    : dialog.all.key_place === "keyring"
                    ? "Your chats and accounts are encrypted. The key is in your system's keyring, so there is no password to type."
                    : "Your chats and accounts are encrypted, but the key is in a file next to them because Marmalade was told not to use the system's keyring."
            }
            SettingRow {
                title: "What goes over the internet"
                text: [
                    `Bank sync: SimpleFIN${parent.can.auto_sync ? "" : ", when you press Sync"}.`,
                    dialog.settings.market_data ? "Tickers: Yahoo Finance, TradingView, CoinGecko. Market hours: Time Regulator." : "",
                    dialog.settings.web_search ? "Web searches: your search service." : "",
                    parent.can.library ? "Finance library: Firecrawl." : "",
                    dialog.all.engine_away ? `Chats: ${dialog.all.engine_away}.` : ""
                ].filter(Boolean).join(" ")
            }
        }
    }
}
