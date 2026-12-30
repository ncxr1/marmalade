// SPDX-License-Identifier: AGPL-3.0-or-later
import QtQuick
import QtQuick.Controls.Basic

Column {
    id: page

    required property var money
    signal connecting
    signal byFile
    readonly property var groups: [...sheet.kinds.map(([kind, name]) => ({ name, accounts: money.accounts.filter(a => a.kind === kind && !a.hidden) })),
        { name: "Hidden", accounts: money.accounts.filter(a => a.hidden) }].filter(g => g.accounts.length)

    width: parent ? parent.width : 0
    spacing: 22

    AccountSheet { id: sheet }
    Flow {
        width: parent.width
        spacing: 8
        PillButton {
            text: "Add account"
            onClicked: sheet.show(null)
        }
        PillButton {
            text: "Import file"
            onClicked: page.byFile()
        }
        PillButton {
            visible: !page.money.connection
            text: "Connect bank"
            onClicked: page.connecting()
        }
    }
    Repeater {
        model: page.groups
        Column {
            id: group
            required property var modelData
            width: page.width
            Text {
                text: group.modelData.name
                color: Theme.dim
                font.pixelSize: Theme.small
                bottomPadding: 6
            }
            Repeater {
                model: group.modelData.accounts
                AbstractButton {
                    id: line
                    required property var modelData
                    width: page.width
                    height: Theme.phone ? 62 : 54
                    hoverEnabled: !Theme.phone
                    onClicked: sheet.show(modelData)
                    background: Rectangle {
                        color: line.hovered ? Theme.soft : "transparent"
                        radius: 9
                        Rectangle {
                            anchors.bottom: parent.bottom
                            width: parent.width
                            height: 1
                            color: Theme.line
                        }
                    }
                    contentItem: Item {
                        Column {
                            anchors.verticalCenter: parent.verticalCenter
                            x: 8
                            width: parent.width - amount.width - 32
                            spacing: 1
                            Text {
                                width: parent.width
                                text: line.modelData.name
                                textFormat: Text.PlainText
                                color: Theme.text
                                elide: Text.ElideRight
                            }
                            Text {
                                width: parent.width
                                text: line.modelData.institution
                                textFormat: Text.PlainText
                                color: Theme.dim
                                font.pixelSize: Theme.tiny
                                elide: Text.ElideRight
                            }
                        }
                        Text {
                            id: amount
                            anchors { verticalCenter: parent.verticalCenter; right: parent.right; rightMargin: 8 }
                            text: Store.amount(line.modelData.balance, line.modelData.currency)
                            color: Store.hidden ? Theme.text : Store.tone(line.modelData.balance)
                            font.bold: true
                            font.features: ({ "tnum": 1 })
                        }
                    }
                    HoverHandler { cursorShape: Qt.PointingHandCursor }
                }
            }
        }
    }
}
