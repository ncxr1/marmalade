// SPDX-License-Identifier: AGPL-3.0-or-later
pragma Singleton
import QtQuick

// The chats, the settings and the answers being written. The screens only show what is here.
QtObject {
    id: store

    property var chats: []
    property var spaces: []
    property var all: null // the settings and what goes with them
    property var engine: null
    property string page: "chat" // or money, portfolio or space
    property string open: "" // the chat on screen, or nothing for a new one
    property string spaceId: "" // the space on screen
    property string section: "" // of the settings, while they are open
    property bool side: false // the sidebar, on a phone where it slides in
    property bool assistant: false // beside the Money and Portfolio pages
    property string mode: "" // of a new chat, once chosen
    property var threads: ({})
    property string problem: ""

    readonly property var settings: all ? all.settings : null
    readonly property var chat: chats.find(c => c.id === open) ?? null
    readonly property string openMode: chat ? chat.mode : mode || (settings ? settings.default_mode : "chat")
    readonly property var blank: ({ messages: [], loaded: false, reply: null, problem: "", note: "" })
    readonly property var thread: threads[open] ?? blank
    readonly property var space: spaces.find(s => s.id === spaceId) ?? null
    readonly property bool hidden: Boolean(settings?.hide_amounts)

    property var money: null
    property string moneyProblem: ""
    property var portfolio: null
    property string portfolioProblem: ""

    property var coming: ({}) // what arrived since the screen was last updated

    readonly property Connections client: Connections {
        target: Client
        function onEvent(chat, name, data) { store.take(chat, name, data); }
        function onEnded(chat, problem, stopped) { store.finish(chat, problem, stopped); }
    }
    // Words arrive faster than they need to be drawn.
    readonly property Timer drawing: Timer {
        interval: 70
        onTriggered: store.show()
    }
    readonly property Timer watching: Timer {
        interval: store.engine && store.engine.state === "loading" ? 1000 : 5000
        repeat: true
        running: true
        onTriggered: Client.call("GET", "/api/engine", null, (problem, found) => {
            if (problem)
                return;
            const moved = !store.engine || store.engine.state !== found.state;
            store.engine = found;
            if (moved)
                store.refreshSettings();
        })
    }

    Component.onCompleted: refresh()
    onSettingsChanged: if (settings) Theme.choice = settings.theme

    function refresh() {
        refreshChats();
        refreshSettings();
        refreshSpaces();
    }
    function refreshSpaces() {
        Client.call("GET", "/api/projects", null, (failed, found) => { if (!failed) spaces = found; });
    }
    function refreshMoney() {
        Client.call("GET", "/api/money", null, (failed, found) => {
            moneyProblem = failed;
            if (!failed)
                money = found;
        });
    }
    function refreshPortfolio(now, done) {
        Client.call("GET", `/api/portfolio${now ? "?refresh=true" : ""}`, null, (failed, found) => {
            portfolioProblem = failed;
            if (!failed)
                portfolio = found;
            if (done)
                done();
        });
    }
    /// After anything about the user's money changed.
    function reloadMoney() {
        refreshMoney();
        if (portfolio)
            refreshPortfolio(false, null);
    }
    function refreshChats() {
        Client.call("GET", "/api/conversations", null, (failed, found) => {
            problem = failed;
            if (!failed)
                chats = found;
        });
    }
    function takeSettings(found) {
        all = found;
        engine = found.engine;
    }
    function refreshSettings() {
        Client.call("GET", "/api/settings", null, (failed, found) => { if (!failed) takeSettings(found); });
    }
    function set(patch) {
        // The choice shows at once. The answer brings what else it changed.
        if (all)
            all = Object.assign({}, all, { settings: Object.assign({}, all.settings, patch) });
        Client.call("PATCH", "/api/settings", patch, (failed, found) => {
            problem = failed;
            if (failed)
                refreshSettings();
            else
                takeSettings(found);
        });
    }

    function put(id, patch) {
        const next = Object.assign({}, threads);
        next[id] = Object.assign({}, next[id] ?? blank, patch);
        threads = next;
    }
    function load(id) {
        Client.call("GET", `/api/conversations/${id}`, null, (failed, found) => {
            if (failed)
                put(id, { loaded: true, problem: failed });
            else if (!(threads[id] ?? blank).reply)
                put(id, { messages: found.messages, loaded: true });
        });
    }
    function goPage(next) {
        page = next;
        if (next === "money")
            refreshMoney();
        else if (next === "portfolio")
            refreshPortfolio(false, null);
    }
    function goSpace(id) {
        open = "";
        spaceId = id;
        page = "space";
    }
    function go(id) {
        page = "chat";
        open = id;
        if (!id)
            mode = "";
        else if (!(threads[id] ?? blank).loaded)
            load(id);
    }
    function setMode(next) {
        if (!chat) {
            mode = next;
            return;
        }
        const id = open;
        chats = chats.map(c => c.id === id ? Object.assign({}, c, { mode: next }) : c);
        Client.call("PATCH", `/api/conversations/${id}`, { mode: next }, failed => problem = failed);
    }
    function setResearch(id, on) {
        chats = chats.map(c => c.id === id ? Object.assign({}, c, { research: on }) : c);
        Client.call("PATCH", `/api/conversations/${id}`, { research: on }, failed => problem = failed);
    }
    function rename(id, title) {
        Client.call("PATCH", `/api/conversations/${id}`, { title }, failed => { problem = failed; refreshChats(); });
    }
    function move(id, project_id) {
        Client.call("PATCH", `/api/conversations/${id}`, { project_id }, failed => { problem = failed; refreshChats(); });
    }
    function remove(id) {
        Client.stop(id);
        Client.call("DELETE", `/api/conversations/${id}`, null, failed => {
            problem = failed;
            if (!failed && open === id)
                go("");
            refreshChats();
        });
    }

    /// Sends to a chat, or starts one with `about` it (its mode, place, project_id and research) and hands over its id.
    function send(id, text, about, made) {
        const content = text.trim();
        if (id) {
            run(id, { content });
            return;
        }
        Client.call("POST", "/api/conversations", about, (failed, chat) => {
            problem = failed;
            if (failed)
                return;
            chats = [chat, ...chats];
            put(chat.id, { loaded: true });
            made(chat.id);
            run(chat.id, { content });
        });
    }
    /// Without a body the last answer is written again.
    function run(id, body) {
        const before = threads[id] ?? blank;
        if (before.reply)
            return;
        let shown = before.messages;
        if (body && body.replaces !== undefined)
            shown = shown.slice(0, shown.findIndex(m => m.id === body.replaces));
        else if (!body)
            shown = shown.slice(0, shown.map(m => m.role).lastIndexOf("user") + 1);
        if (body)
            shown = [...shown, { id: -1, role: "user", content: body.content, reasoning: "", steps: [], figures: null, created_at: "" }];
        const reply = { id: -2, role: "assistant", content: "", reasoning: "", steps: [], figures: null, status: "", created_at: "" };
        coming[id] = { reply, note: "", problem: "", accepted: false };
        put(id, { messages: shown, loaded: true, reply, problem: "", note: "" });
        Client.ask(id, body);
    }
    function take(id, name, data) {
        const now = coming[id];
        if (!now)
            return;
        if (!now.accepted) {
            now.accepted = true;
            refreshChats(); // the message is saved, and a new chat has its title
        }
        const reply = Object.assign({}, now.reply);
        if (name === "status") {
            reply.status = data.text;
        } else if (name === "delta") {
            reply.status = "";
            reply.content += data.content;
            reply.reasoning += data.reasoning;
        } else if (name === "aside") { // what it said before looking something up belongs with its thoughts
            reply.content = "";
            reply.reasoning += (reply.reasoning ? "\n" : "") + data.content + "\n";
        } else if (name === "retract") {
            reply.content = "";
        } else if (name === "step") {
            reply.status = "";
            const at = reply.steps.findIndex(s => s.id === data.id);
            reply.steps = at < 0 ? [...reply.steps, data] : reply.steps.map((s, i) => i === at ? Object.assign({}, s, data) : s);
        } else if (name === "part") { // of a research step: something was looked up for it, or it is done
            const { id, part, step } = data;
            const change = one => {
                const at = step ? one.steps.findIndex(s => s.id === step.id) : -1;
                const steps = !step ? one.steps : at < 0 ? [...one.steps, step] : one.steps.map((s, i) => i === at ? step : s);
                return Object.assign({}, one, step ? {} : { ok: data.ok, result: data.result }, { steps });
            };
            reply.steps = reply.steps.map(s => s.id === id ? Object.assign({}, s, { parts: s.parts.map((p, i) => i === part ? change(p) : p) }) : s);
        } else if (name === "figures") {
            reply.figures = data;
        } else if (name === "error") {
            now.problem = data.message;
        } else if (name === "trimmed") {
            now.note = "This chat is long, so its oldest messages were left out of this answer.";
        } else if (name === "cut_off") {
            now.note = "The answer reached its length limit. Ask it to continue if it stops mid-way.";
        }
        now.reply = reply;
        now.waiting = true;
        if (!drawing.running)
            drawing.start();
    }
    function show() {
        for (const id in coming) {
            if (coming[id].waiting)
                put(id, { reply: coming[id].reply });
            coming[id].waiting = false;
        }
    }
    function finish(id, failed, stopped) {
        const { reply, note, problem } = coming[id];
        delete coming[id];
        // What arrived is shown until the saved copy is loaded, so nothing flickers.
        const partial = reply.content || reply.steps.length ? [Object.assign({}, reply, { steps: reply.steps.filter(s => s.ok !== undefined) })] : [];
        put(id, { messages: [...threads[id].messages, ...partial], reply: null, problem: failed || problem, note });
        // After a stop the server needs a moment to notice and save what it had.
        Qt.callLater(() => stopped ? later.restart() : load(id));
        later.chat = id;
        refreshChats();
        refreshSettings();
    }
    readonly property Timer later: Timer {
        property string chat
        interval: 400
        onTriggered: store.load(chat)
    }

    /// What `each` gives for every one of them, as one list. Qt's own JavaScript has no flatMap.
    function flat(list, each) { return [].concat(...list.map(each)); }

    // --- Words and numbers ---

    readonly property string dots: "••••"
    function amount(value, currency, digits) { return hidden ? dots : Writer.money(value, currency ?? "USD", digits ?? 2); }
    /// With its sign always written, for changes.
    function change(value, currency) { return hidden ? dots : (value > 0 ? "+" : "") + Writer.money(value, currency ?? "USD", 2); }
    function percent(rate, digits, sign) { return Writer.percent(rate, digits ?? 1, sign ?? false); }
    function tone(value) { return !value ? Theme.text : value > 0 ? Theme.good : Theme.bad; }
    function gigabytes(mebibytes) { return `${(mebibytes / 1024).toFixed(1)} GB`; }
    function tokens(count) {
        return count >= 1048576 ? `${Math.round(count / 1048576)}M` : count >= 1024 ? `${Math.round(count / 1024)}K` : String(count);
    }
    function ago(iso) {
        const minutes = Math.round((Date.now() - new Date(iso).getTime()) / 60000);
        const hours = Math.round(minutes / 60);
        const days = Math.round(hours / 24);
        return minutes < 1 ? "just now" : minutes < 60 ? `${minutes} min ago` : hours < 24 ? `${hours} h ago`
            : days === 1 ? "yesterday" : `${days} days ago`;
    }
    /// The day on this computer's own calendar, as 2026-12-31.
    function isoDay(when) {
        return `${when.getFullYear()}-${String(when.getMonth() + 1).padStart(2, "0")}-${String(when.getDate()).padStart(2, "0")}`;
    }
    /// An amount as someone types it, "$1,234.50" included. Null if it isn't one.
    function amountFrom(text) {
        const plain = text.replace(/[$,\s]/g, "");
        return /^-?(\d+\.?\d*|\.\d+)$/.test(plain) ? Number(plain) : null;
    }
    function safe(text) { return text.replace(/&/g, "&amp;").replace(/</g, "&lt;"); }

    /// A model's name without the way its file was packed.
    function pretty(name) {
        const bare = name.replace(/[-_.]?(UD-)?I?Q\d+(_\w+)*$/i, "").replace(/[-_]/g, " ");
        return bare.charAt(0).toUpperCase() + bare.slice(1);
    }
    readonly property string keyPlace: all?.key_place === "phone" ? "this phone's own key store" : all?.key_place === "keyring" ? "your system's keyring" : "a private file in the data folder"
    readonly property var chosen: !all ? null : (outside ? all.engine_offers.find(m => m.id === all.engine_model) : all.models.find(m => m.file === all.model_file)) ?? null
    readonly property bool canThink: chosen?.thinking !== false
    readonly property bool outside: settings !== null && settings.engine_source === "external"
    readonly property string modelName: {
        if (!all || !engine)
            return "Marmalade";
        if (outside) {
            const name = engine.model || (engine.state === "running" ? "" : settings.engine_model);
            return name ? pretty(name) : engine.state === "running" ? "Choose a model" : "Model";
        }
        const name = (all.models.find(m => m.file === all.model_file) ?? { name: engine.model }).name;
        return name ? pretty(name) : all.models.length ? "Choose a model" : "No model yet";
    }
    readonly property string modelHint: {
        if (!all || !engine)
            return "";
        if (outside)
            return engine.state === "running" ? "" : all.engine_away ? "not connected" : Theme.phone ? "not set up" : "not running";
        return engine.state === "loading" ? "loading" : engine.state === "failed" ? "stopped by itself" : "";
    }
    /// What stands in the way of an answer.
    readonly property string hurdle: {
        if (!all || !engine)
            return "";
        if (Theme.phone && !settings.engine_model && engine.state !== "running")
            return "Set up a model in Settings to start chatting.";
        if (outside && engine.state !== "running")
            return engine.error || `Nothing is answering at ${settings.engine_url}.`;
        if (outside && !engine.model)
            return "Choose a model to start chatting.";
        if (engine.state === "failed")
            return "The model stopped by itself. Your next message starts it again.";
        if (!outside && engine.state === "stopped") {
            if (!all.engine_build)
                return "The engine that runs models on this computer isn't installed.";
            if (!all.model_file)
                return all.models.length ? "Choose a model to start chatting." : "There is no model yet.";
        }
        return "";
    }
}
