// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick

Column {
    id: page

    required property var money
    readonly property string currency: money.totals.currency
    readonly property var often: [["weekly", "Weekly"], ["every two weeks", "Every two weeks"], ["monthly", "Monthly"], ["quarterly", "Every three months"], ["yearly", "Yearly"]]
    readonly property bool roomy: width > 820
    signal filter(var change)

    width: parent ? parent.width : 0
    spacing: 14

    BillSheet {
        id: sheet
        often: page.often
        currency: page.currency
    }
    Item {
        width: parent.width
        height: Theme.phone ? summary.height + 54 : 34
        Text {
            id: summary
            anchors.verticalCenter: Theme.phone ? undefined : parent.verticalCenter
            width: parent.width - (Theme.phone ? 0 : 150)
            text: page.money.recurring.length
                ? `${page.money.recurring.length} recurring ${page.money.recurring.length === 1 ? "payment" : "payments"}, about ${Store.amount(page.money.recurring.reduce((sum, r) => sum + r.monthly, 0), page.currency)} a month.`
                : "Utilities, subscriptions and anything paid regularly show up here."
            color: Theme.dim
            wrapMode: Text.Wrap
        }
        PillButton {
            anchors { right: Theme.phone ? undefined : parent.right; bottom: parent.bottom }
            text: "Add recurring"
            onClicked: sheet.show(null)
        }
    }
    Column {
        width: parent.width
        Repeater {
            model: page.money.recurring
            Item {
                id: line
                required property var modelData
                readonly property string tag: modelData.was !== null ? `Was ${Store.amount(modelData.was, page.currency)}`
                    : modelData.quiet && modelData.last ? `Last paid ${Writer.date(modelData.last)}, so it isn't in the total` : ""
                width: page.width
                height: Theme.phone ? 66 : 54
                Column {
                    anchors.verticalCenter: parent.verticalCenter
                    width: parent.width - (Theme.phone ? cost.width + 60 : page.roomy ? 640 : 300)
                    spacing: 1
                    TextButton {
                        width: Math.min(implicitWidth, parent.width)
                        clip: true
                        text: line.modelData.merchant
                        enabled: Boolean(line.modelData.last)
                        onClicked: page.filter({ search: line.modelData.merchant })
                    }
                    Text {
                        visible: text !== ""
                        width: parent.width
                        text: [Theme.phone && line.modelData.next ? `Next ${Writer.date(line.modelData.next)}` : "", line.tag].filter(Boolean).join(". ")
                        color: Theme.dim
                        font.pixelSize: Theme.tiny
                        elide: Text.ElideRight
                    }
                }
                Text {
                    visible: page.roomy
                    anchors.verticalCenter: parent.verticalCenter
                    x: parent.width - 620
                    width: 150
                    text: line.modelData.category || "–"
                    color: Theme.dim
                    elide: Text.ElideRight
                }
                Text {
                    visible: page.roomy
                    anchors.verticalCenter: parent.verticalCenter
                    x: parent.width - 460
                    text: line.modelData.cadence === "once" ? "Once so far" : page.often.find(o => o[0] === line.modelData.cadence)?.[1] ?? "Varies"
                    color: Theme.dim
                }
                Text {
                    visible: !Theme.phone
                    anchors.verticalCenter: parent.verticalCenter
                    x: parent.width - 290
                    text: line.modelData.next ? Writer.date(line.modelData.next) : "–"
                    color: Theme.text
                }
                Text {
                    id: cost
                    anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 44 }
                    text: Store.amount(line.modelData.amount, page.currency)
                    color: Theme.text
                    font.features: ({ "tnum": 1 })
                }
                IconButton {
                    anchors { verticalCenter: parent.verticalCenter; right: parent.right }
                    glyph: "edit"
                    size: 14
                    text: "Change"
                    onClicked: sheet.show(line.modelData)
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
