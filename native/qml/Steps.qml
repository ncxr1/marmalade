// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

// What was looked up for an answer: one line, which opens to every step and its result. Research
// has a line for each question, which opens to what was looked up for that one and what it found.
Column {
    id: steps

    property var items: []
    property bool live: false
    property bool inside: false // the steps of one question
    property bool open: false
    readonly property var questions: Store.flat(items, s => s.parts ?? []).filter(p => p.ok !== null) // not those it was stopped in
    readonly property var lines: Store.flat(items, s => s.parts ?? [s])
    readonly property int pages: new Set(Store.flat(questions, q => q.steps).filter(s => s.ok && s.name === "read_page").map(s => s.args.url)).size

    function counted(n, what) { return `${n} ${what}${n === 1 ? "" : "s"}`; }

    spacing: 4

    TextButton {
        visible: !steps.live && !steps.inside
        widest: steps.width
        text: steps.items.some(s => s.parts?.length) && !steps.questions.length ? "Research stopped"
            : steps.questions.length ? `Researched ${steps.counted(steps.questions.length, "question")}${steps.pages ? `, read ${steps.counted(steps.pages, "page")}` : ""}`
            : steps.items.length === 1 ? steps.items[0].label : `Looked at ${steps.items.length} things`
        color: hovered ? Theme.text : Theme.dim
        glyph: steps.open ? "down" : "right"
        onClicked: steps.open = !steps.open
    }
    Repeater {
        model: steps.live || steps.inside || steps.open ? steps.lines.length : 0
        Column {
            id: step
            required property int index
            readonly property var modelData: steps.lines[index] ?? ({ label: "", result: "" })
            readonly property var own: modelData.steps ?? null // of a question
            readonly property bool running: modelData.ok === undefined || modelData.ok === null
            property bool unfolded: false
            width: steps.width
            spacing: 6

            Row {
                spacing: 8
                Icon {
                    y: 2
                    name: step.running ? "search" : step.modelData.ok ? "check" : step.own ? "warning" : "retry"
                    size: 14
                    color: Theme.dim
                    opacity: step.running && step.own && !step.own.length ? 0.4 : 1
                }
                Column {
                    Text {
                        text: step.modelData.label + (step.running || step.modelData.ok || step.own ? "" : step.modelData.repeat ? "  (already done)" : "  (tried again)")
                        textFormat: Text.PlainText
                        width: Math.min(implicitWidth, steps.width - 30)
                        color: tap.containsMouse ? Theme.text : Theme.dim
                        elide: Text.ElideRight
                        wrapMode: step.own ? Text.Wrap : Text.NoWrap
                        maximumLineCount: step.own ? 3 : 1
                        MouseArea {
                            id: tap
                            anchors.fill: parent
                            hoverEnabled: !Theme.phone
                            enabled: !step.running || Boolean(step.own?.length)
                            cursorShape: Qt.PointingHandCursor
                            onClicked: step.unfolded = !step.unfolded
                        }
                    }
                    Text {
                        visible: step.running && Boolean(step.own?.length) && !step.unfolded
                        text: visible ? step.own[step.own.length - 1].label : ""
                        textFormat: Text.PlainText
                        width: Math.min(implicitWidth, steps.width - 30)
                        color: Theme.dim
                        opacity: 0.7
                        font.pixelSize: Theme.small
                        elide: Text.ElideRight
                    }
                }
            }
            Loader {
                active: step.unfolded && Boolean(step.own?.length)
                visible: active
                x: 22
                width: steps.width - 22
                source: "Steps.qml"
                onLoaded: {
                    item.inside = true;
                    item.items = Qt.binding(() => step.own ?? []);
                }
            }
            Loader {
                active: step.unfolded && !step.running
                visible: active
                x: 22
                width: steps.width - 22
                sourceComponent: Rectangle {
                    height: result.height + 20
                    radius: 10
                    color: Theme.soft
                    TextEdit {
                        id: result
                        x: 14
                        y: 10
                        width: parent.width - 28
                        text: step.modelData.result ?? ""
                        textFormat: TextEdit.PlainText
                        color: Theme.text
                        font.pixelSize: Theme.small
                        wrapMode: TextEdit.Wrap
                        readOnly: true
                        selectByMouse: true
                        selectionColor: Theme.selection
                        selectedTextColor: Theme.text
                    }
                }
            }
        }
    }
}
