// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Column {
    id: answer

    required property var message
    required property string chatId
    property string title
    property bool live: false
    property bool last: false
    property bool thoughts: false
    property bool copied: false

    readonly property var doc: Writer.read(message.content, live, Theme.colors)
    readonly property bool sided: doc.report && width > 940 // the names of the sections stand beside them
    // Tables the assistant only works with, and ones an answer has its own version of, stay in their steps.
    readonly property var working: ["get_overview", "find_finance_data", "get_details"]
    readonly property bool ownTable: Writer.hasTable(message.content)
    // While it is being written only charts show, as its own tables may still come.
    readonly property bool researched: message.steps.some(s => s.parts?.length)
    // The charts that can stand in the text. Those of research only show where the report has a place for them.
    readonly property var charts: Store.flat(message.steps, s => s.parts ? Store.flat(s.parts, p => p.steps) : [s]).filter(s => s.ok && s.view?.type === "chart").map(s => s.view)
    readonly property var placed: Writer.charts(message.content)
    readonly property var views: researched || (live && !message.content) ? [] : message.steps.filter(s => s.ok && s.view && !working.includes(s.name)
        && ((s.view.type === "chart" && !placed.includes(s.view.title.toLowerCase())) || (s.view.type === "table" && s.view.rows.length > 1 && !ownTable && !live))).map(s => s.view)
    readonly property var missing: message.figures ? message.figures.missing : []
    readonly property var links: message.figures ? message.figures.links ?? [] : []

    topPadding: 6
    bottomPadding: 10
    spacing: 14

    HoverHandler { id: over }

    component Views: Column {
        id: shown
        required property var views
        spacing: 20
        Repeater {
            model: shown.views.length
            Loader {
                id: slot
                required property int index
                readonly property var view: shown.views[index]
                width: parent.width
                sourceComponent: view.type === "chart" ? chart : table
                Component {
                    id: chart
                    ChartView { view: slot.view }
                }
                Component {
                    id: table
                    DataTable {
                        readonly property var units: slot.view.units
                        readonly property var mixed: units.map((unit, c) => (unit === "money" || unit === "percent")
                            && slot.view.rows.some(r => Number(r[c]) > 0) && slot.view.rows.some(r => Number(r[c]) < 0))
                        title: slot.view.title
                        head: slot.view.columns.map(c => { const name = Writer.cell(c.replace(/_/g, " "), "text"); return name.charAt(0).toUpperCase() + name.slice(1); })
                        rows: slot.view.rows.map(r => r.map((v, c) => Writer.cell(v, units[c]).replace(/&/g, "&amp;").replace(/</g, "&lt;")))
                        values: slot.view.rows
                        numeric: units.map(unit => unit !== "text")
                        // Where a column has both gains and losses in it.
                        tint: (r, c) => !mixed[c] || !Number(slot.view.rows[r][c]) ? null : slot.view.rows[r][c] > 0 ? Theme.good : Theme.bad
                        few: 8
                    }
                }
            }
        }
    }

    Column {
        width: parent.width
        spacing: 6
        visible: answer.message.reasoning.trim() !== "" || (answer.live && !answer.message.content)
        TextButton {
            text: answer.live && !answer.message.content ? answer.message.status || "Thinking" : "Thought it through"
            color: hovered ? Theme.text : Theme.dim
            glyph: answer.message.reasoning.trim() ? answer.thoughts ? "down" : "right" : ""
            onClicked: answer.thoughts = !answer.thoughts
            SequentialAnimation on opacity {
                running: answer.live && !answer.message.content
                loops: Animation.Infinite
                alwaysRunToEnd: true
                NumberAnimation { to: 0.45; duration: 700 }
                NumberAnimation { to: 1; duration: 700 }
            }
        }
        Text {
            width: Math.min(820, parent.width)
            visible: answer.thoughts
            text: answer.message.reasoning.trim()
            textFormat: Text.PlainText
            color: Theme.dim
            wrapMode: Text.Wrap
        }
    }
    Steps {
        width: parent.width
        visible: answer.message.steps.length > 0
        items: answer.message.steps
        live: answer.live
    }

    Loader {
        width: parent.width
        active: !answer.doc.report && answer.views.length > 0
        visible: active
        sourceComponent: Views { views: answer.views }
    }
    Column {
        width: parent.width
        visible: answer.doc.title !== ""
        topPadding: 8
        spacing: 4
        Text {
            width: parent.width
            text: answer.doc.title
            textFormat: Text.PlainText
            color: Theme.text
            font.pixelSize: 28
            font.bold: true
            wrapMode: Text.Wrap
        }
        Text {
            width: parent.width
            visible: text !== ""
            text: answer.doc.subtitle
            textFormat: Text.PlainText
            color: Theme.dim
            font.pixelSize: 17
            wrapMode: Text.Wrap
        }
    }
    Prose {
        width: parent.width
        visible: parts.length > 0
        parts: answer.doc.lead
        charts: answer.charts
    }
    Loader {
        width: parent.width
        active: answer.doc.report && answer.views.length > 0
        visible: active
        sourceComponent: Views { views: answer.views }
    }
    Repeater {
        model: answer.doc.sections.length
        Item {
            id: section
            required property int index
            readonly property var modelData: answer.doc.sections[index] ?? ({ number: "", title: "", parts: [] })
            width: answer.width
            height: Math.max(name.height, body.y - 20 + body.height) + 34
            Rectangle {
                width: parent.width
                height: 1
                color: Theme.line
            }
            Row {
                id: name
                y: 20
                width: answer.sided ? 230 : parent.width
                spacing: 10
                Text {
                    id: number
                    visible: text !== ""
                    text: section.modelData.number
                    color: Theme.brand
                    font.pixelSize: 19
                    font.bold: true
                }
                Text {
                    width: parent.width - (number.visible ? number.width + 10 : 0)
                    text: section.modelData.title
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.pixelSize: 19
                    font.bold: true
                    wrapMode: Text.Wrap
                }
            }
            Prose {
                id: body
                x: answer.sided ? 262 : 0
                y: answer.sided ? 20 : name.y + name.height + 12
                width: parent.width - x
                parts: section.modelData.parts
                charts: answer.charts
            }
        }
    }

    Row {
        visible: !answer.live && answer.message.figures !== null && !answer.missing.length && !answer.links.length
        spacing: 6
        Icon {
            anchors.verticalCenter: parent.verticalCenter
            name: "check"
            size: 14
            color: Theme.dim
        }
        Text {
            text: "Figures match what was looked up"
            color: Theme.dim
            font.pixelSize: Theme.small
        }
    }
    Rectangle {
        visible: !answer.live && (answer.missing.length > 0 || answer.links.length > 0)
        width: parent.width
        height: warning.height + 18
        radius: 10
        color: Theme.warnSoft
        Icon {
            x: 12
            y: 11
            name: "warning"
            size: 14
            color: Theme.warn
        }
        Text {
            id: warning
            x: 34
            y: 9
            width: parent.width - 46
            text: [answer.missing.length ? "Its own figures, not from anything it looked up: " + answer.missing.join(", ") : "",
                   answer.links.length ? "Its own links, not from anything it looked up: " + answer.links.join(", ") : ""].filter(Boolean).join("\n")
            textFormat: Text.PlainText
            color: Theme.warn
            font.pixelSize: Theme.small
            wrapMode: Text.Wrap
        }
    }
    AbstractButton {
        id: pdf
        property var saved: null // the file, or what went wrong
        visible: !answer.live && answer.researched && answer.message.content !== ""
        width: Math.min(440, parent.width)
        height: 62
        hoverEnabled: !Theme.phone
        text: "Open the PDF"
        onClicked: {
            if (!saved?.path)
                saved = Writer.savePdf(answer.title, answer.message.content, answer.message.created_at,
                    answer.charts.filter((c, i) => answer.placed.includes(c.title.toLowerCase()) && answer.charts.findIndex(o => o.title === c.title) === i), answer.missing);
            if (saved.path)
                Writer.openPdf(saved.path);
        }
        background: Rectangle {
            radius: 14
            color: pdf.hovered ? Theme.soft : "transparent"
            border.color: pdf.visualFocus ? Theme.series[0] : Theme.strong
        }
        contentItem: Item {
            Image {
                id: badge
                anchors.verticalCenter: parent.verticalCenter
                x: 13
                source: "qrc:/logo.svg"
                sourceSize: Qt.size(72, 72)
                width: 36
                height: 36
            }
            Column {
                anchors { verticalCenter: parent.verticalCenter; left: badge.right; leftMargin: 12; right: arrow.left; rightMargin: 10 }
                spacing: 2
                Text {
                    width: parent.width
                    text: pdf.saved?.path ? pdf.saved.name : answer.doc.title || answer.title
                    textFormat: Text.PlainText
                    color: Theme.text
                    font.bold: true
                    elide: Text.ElideRight
                }
                Text {
                    width: parent.width
                    text: pdf.saved?.problem || (pdf.saved ? "Saved in Downloads" : "Open the PDF")
                    color: pdf.saved?.problem ? Theme.bad : Theme.dim
                    font.pixelSize: Theme.tiny
                    elide: Text.ElideRight
                }
            }
            Icon {
                id: arrow
                anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 16 }
                name: pdf.saved?.path ? "check" : "file"
                color: Theme.dim
            }
        }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    Row {
        visible: !answer.live
        opacity: answer.last || over.hovered || Theme.phone ? 1 : 0
        leftPadding: -8
        IconButton {
            visible: answer.message.content !== ""
            glyph: answer.copied ? "check" : "copy"
            text: answer.copied ? "Copied" : "Copy"
            size: 16
            onClicked: {
                Writer.copy(answer.message.content);
                answer.copied = true;
                forget.restart();
            }
        }
        IconButton {
            visible: answer.last
            glyph: "retry"
            text: "Answer again"
            size: 16
            onClicked: Store.run(answer.chatId, null)
        }
    }
    Timer {
        id: forget
        interval: 1500
        onTriggered: answer.copied = false
    }
}
