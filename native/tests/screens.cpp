// SPDX-License-Identifier: AGPL-3.0-or-later
// Opens the real window against a pretend server.
#include <QQmlApplicationEngine>
#include <QQmlExpression>
#include <QQmlExtensionPlugin>
#include <QQuickItem>
#include <QQuickStyle>
#include <QQuickWindow>
#include <QTemporaryDir>
#include <QTest>
#include <functional>
#include <memory>

#include "server.h"

Q_IMPORT_QML_PLUGIN(MarmaladePlugin)
using namespace Qt::StringLiterals;

class Screens : public QObject {
    Q_OBJECT

    Server m_server;
    std::unique_ptr<QQmlApplicationEngine> m_engine;
    static inline QStringList s_problems;

    /// The first part on the screen of this kind, such as Transactions.
    QObject *part(const QString &kind, QObject *in = nullptr)
    {
        if (!in)
            in = m_engine->rootObjects().first();
        if (QString::fromLatin1(in->metaObject()->className()).startsWith(kind + u"_QML"_s))
            return in;
        QObjectList inside = in->children();
        if (auto *item = qobject_cast<QQuickItem *>(in)) {
            for (QQuickItem *child : item->childItems()) {
                if (child->parent() != in)
                    inside << child;
            }
        } else if (auto *window = qobject_cast<QQuickWindow *>(in)) {
            inside << window->contentItem();
        }
        for (QObject *child : std::as_const(inside)) {
            if (QObject *found = part(kind, child))
                return found;
        }
        return nullptr;
    }
    QVariant run(const QString &code, const QString &kind = {})
    {
        QObject *window = kind.isEmpty() ? m_engine->rootObjects().first() : part(kind);
        if (!window) {
            s_problems << u"There is no "_s + kind;
            return {};
        }
        QQmlExpression expression(qmlContext(window), window, code);
        const QVariant value = expression.evaluate();
        if (expression.hasError())
            s_problems << expression.error().toString();
        return value;
    }
    QString text(const QString &code, const QString &kind = {}) { return run(code, kind).toString(); }

private slots:
    void initTestCase()
    {
        QVERIFY(m_server.listen(QHostAddress::LocalHost));
        qputenv("MARMALADE_PORT", QByteArray::number(m_server.serverPort()));
        m_server.read(QStringLiteral(SAMPLES));
        qInstallMessageHandler([](QtMsgType type, const QMessageLogContext &, const QString &message) {
            if (type != QtDebugMsg && type != QtInfoMsg && message.contains(u".qml"))
                s_problems << message;
        });
        QQuickStyle::setStyle(u"Basic"_s);
        m_engine = std::make_unique<QQmlApplicationEngine>();
        m_engine->loadFromModule("Marmalade", "Main");
        QCOMPARE(m_engine->rootObjects().size(), 1);
        QTRY_COMPARE(text(u"Store.modelName"_s), u"Some model"_s);
        QTRY_COMPARE(run(u"Store.chats.length"_s).toInt(), 1);
    }

    void cleanup()
    {
        // Nothing on the screens may go wrong quietly.
        const QStringList problems = std::exchange(s_problems, {});
        QVERIFY2(problems.isEmpty(), qPrintable(problems.join(u'\n')));
    }

    void anAnswerArrives()
    {
        m_server.stream = "event: delta\ndata: {\"content\": \"\", \"reasoning\": \"Hmm\"}\n\n"
                          "event: step\ndata: {\"id\": \"a\", \"name\": \"get_quote\", \"label\": \"Looking\"}\n\n"
                          "event: step\ndata: {\"id\": \"a\", \"name\": \"get_quote\", \"label\": \"Looking\", \"ok\": true, \"result\": \"5\", \"view\": "
                          "{\"type\": \"chart\", \"chart\": \"line\", \"title\": \"P\", \"unit\": \"money\", \"labels\": [\"2026-01-01\", \"2026-01-02\"], "
                          "\"series\": [{\"name\": \"P\", \"values\": [1, 2]}]}}\n\n"
                          "event: delta\ndata: {\"content\": \"It costs **$5** — caf\u00e9\", \"reasoning\": \"\"}\n\n"
                          "event: figures\ndata: {\"checked\": 1, \"missing\": [\"$5\"], \"links\": []}\n\nevent: trimmed\ndata: {}\n\n";
        m_server.hold = true;
        run(u"Store.go('c1')"_s);
        QTRY_COMPARE(run(u"Store.thread.messages.length"_s).toInt(), 1);
        QCOMPARE(text(u"Store.openMode"_s), u"finance"_s);
        run(u"Store.send('c1', ' What does it cost? ', {}, null)"_s);
        QTRY_COMPARE(text(u"Store.thread.reply ? Store.thread.reply.content : ''"_s), u"It costs **$5** — café"_s);
        QVERIFY(m_server.asked.contains(u"POST /api/conversations/c1/messages {\"content\":\"What does it cost?\"}"_s));
        QCOMPARE(run(u"Store.thread.reply.steps.length"_s).toInt(), 1);
        QCOMPARE(text(u"Store.thread.reply.reasoning"_s), u"Hmm"_s);
        QCOMPARE(run(u"Store.thread.messages.length"_s).toInt(), 2);

        // Stopping keeps what was there until the saved copy is loaded.
        run(u"Client.stop('c1')"_s);
        QTRY_VERIFY(run(u"Store.thread.reply === null"_s).toBool());
        QCOMPARE(run(u"Store.thread.messages.length"_s).toInt(), 3);
        QCOMPARE(text(u"Store.thread.problem"_s), QString());
        QVERIFY(text(u"Store.thread.note"_s).startsWith(u"This chat is long"));
        QTRY_COMPARE(run(u"Store.thread.messages.length"_s).toInt(), 1);
        m_server.hold = false;
    }

    void aNewChat()
    {
        m_server.stream = "event: error\ndata: {\"message\": \"The model is busy.\"}\n\n";
        m_server.answers[u"POST /api/conversations"_s] = json("{'id':'c2','title':'New','mode':'chat','project_id':null,'updated_at':'2026-01-02T10:00:00Z'}");
        m_server.answers[u"GET /api/conversations/c2"_s] = json("{'messages':[]}");
        run(u"Store.go('')"_s);
        run(u"Store.send('', 'Hello', { mode: 'chat', place: '', project_id: 's1' }, id => Store.go(id))"_s);
        QTRY_COMPARE(text(u"Store.open"_s), u"c2"_s);
        QVERIFY(m_server.asked.contains(u"POST /api/conversations {\"mode\":\"chat\",\"place\":\"\",\"project_id\":\"s1\"}"_s));
        QTRY_COMPARE(text(u"Store.thread.problem"_s), u"The model is busy."_s);
        QVERIFY(run(u"Store.thread.reply === null"_s).toBool());
    }

    void aProblemIsShown()
    {
        run(u"Store.go('gone')"_s);
        QTRY_COMPARE(text(u"Store.thread.problem"_s), u"That is not here."_s);
        run(u"Store.go('')"_s);
    }

    void theMarkGlides()
    {
        const auto side = u"Sidebar"_s;
        run(u"Store.goPage('money')"_s);
        QTRY_COMPARE(run(u"mark.way"_s, side).toDouble(), 1.0);
        QCOMPARE(text(u"mark.key"_s, side), u"Money"_s);
        const double money = run(u"mark.y"_s, side).toDouble();
        run(u"Store.go('c1')"_s);
        QCOMPARE(text(u"mark.key"_s, side), u"c1"_s);
        QVERIFY(run(u"mark.way < 1 && mark.y"_s, side).toDouble() < money + 40); // it sets off from there
        QTRY_COMPARE(run(u"mark.way"_s, side).toDouble(), 1.0);
        const double chat = run(u"mark.y"_s, side).toDouble();
        QVERIFY(chat > money);
        // The rows are made anew, and one comes above it. It stays with its own, without gliding.
        run(u"Store.chats = [Object.assign({}, Store.chats.find(c => c.id === 'c1'), { id: 'c9' }), ...Store.chats]"_s);
        QCOMPARE(run(u"mark.way"_s, side).toDouble(), 1.0);
        QTRY_VERIFY(run(u"mark.y"_s, side).toDouble() > chat + 20);
        run(u"Store.chats = Store.chats.filter(c => c.id !== 'c9')"_s);
        QTRY_COMPARE(run(u"mark.y"_s, side).toDouble(), chat);
        run(u"Store.go('')"_s);
    }

    void aReportIsLaidOut()
    {
        const QString report = u"# PB\\nPrice: $5 | Yield: 2% | Beta: 1\\n## A\\ntext\\n## B\\n| X | Y |\\n|---|---|\\n| a | 1 |\\n## C\\n- one\\n## D\\nend"_s;
        run(u"Store.put('c9', { loaded: true, messages: [{ id: 5, role: 'assistant', content: '%1', reasoning: '', steps: [], created_at: '', "
             "figures: { checked: 0, missing: [], links: ['https://x.example'] } }] })"_s.arg(report));
        run(u"Store.go('c9')"_s);
        QCOMPARE(run(u"Writer.read(Store.thread.messages[0].content, false, Theme.colors).sections.length"_s).toInt(), 4);
        QTest::qWait(200);
        run(u"Store.go('')"_s);
    }

    void research()
    {
        m_server.answers[u"POST /api/conversations"_s] = json("{'id':'c3','title':'R','mode':'chat','research':true,'project_id':null,'updated_at':'2026-01-02T10:00:00Z'}");
        m_server.answers[u"PATCH /api/conversations/c3"_s] = json("{}");
        m_server.stream = "event: step\ndata: {\"id\": \"call1\", \"name\": \"research\", \"label\": \"Researching\"}\n\n"
                          "event: step\ndata: {\"id\": \"call1\", \"name\": \"research\", \"label\": \"Researching\", \"ok\": null, \"parts\": ["
                          "{\"label\": \"One?\", \"ok\": null, \"result\": \"\", \"steps\": []}, {\"label\": \"Two?\", \"ok\": null, \"result\": \"\", \"steps\": []}]}\n\n"
                          "event: status\ndata: {\"text\": \"Researching\"}\n\n"
                          "event: part\ndata: {\"id\": \"call1\", \"part\": 1, \"step\": {\"id\": \"call1\", \"name\": \"read_page\", \"label\": \"Reading a.example\"}}\n\n"
                          "event: part\ndata: {\"id\": \"call1\", \"part\": 1, \"step\": {\"id\": \"call1\", \"name\": \"read_page\", \"label\": \"Reading a.example\", "
                          "\"args\": {\"url\": \"https://a.example\"}, \"ok\": true, \"result\": \"x\", \"view\": {\"type\": \"chart\", \"chart\": \"line\", "
                          "\"title\": \"Sales\", \"unit\": \"money\", \"labels\": [\"2026-01-01\", \"2026-01-02\"], \"series\": [{\"name\": \"S\", \"values\": [1, 2]}]}}}\n\n"
                          "event: part\ndata: {\"id\": \"call1\", \"part\": 1, \"ok\": true, \"result\": \"It grew.\", \"missing\": []}\n\n";
        m_server.hold = true;
        run(u"Store.go('')"_s);
        QVERIFY(!run(u"research"_s, u"Composer"_s).toBool());
        run(u"researchChosen(true)"_s, u"Composer"_s);
        QVERIFY(run(u"research"_s, u"Composer"_s).toBool());
        run(u"send('Look into it')"_s, u"Chat"_s);
        QTRY_COMPARE(text(u"Store.thread.reply?.steps[0]?.parts?.[1].result ?? ''"_s), u"It grew."_s);
        QVERIFY(m_server.asked.contains(u"POST /api/conversations {\"mode\":\"chat\",\"place\":\"\",\"project_id\":null,\"research\":true}"_s));
        QCOMPARE(text(u"Store.thread.reply.status"_s), u"Researching"_s);
        QCOMPARE(run(u"Store.thread.reply.steps[0].parts[0].steps.length"_s).toInt(), 0);
        QCOMPARE(run(u"Store.thread.reply.steps[0].parts[1].steps.length"_s).toInt(), 1);
        QTest::qWait(150);
        QCOMPARE(run(u"lines.length"_s, u"Steps"_s).toInt(), 2);
        QCOMPARE(run(u"pages"_s, u"Steps"_s).toInt(), 1);
        QCOMPARE(run(u"questions.length"_s, u"Steps"_s).toInt(), 1); // the other isn't done

        // The saved answer has a PDF, and its chart stands in the text. An answer without research has no PDF.
        run(u"Client.stop('c3')"_s);
        QTRY_VERIFY(run(u"Store.thread.reply === null"_s).toBool());
        m_server.hold = false;
        run(u"Store.put('c3', { loaded: true, messages: [Object.assign({}, Store.threads.c3.messages[1], { id: 7, content: '# R\\nIt grew.\\n[chart: sales]' })] })"_s);
        QTest::qWait(150);
        QVERIFY(run(u"researched"_s, u"AssistantMessage"_s).toBool());
        QCOMPARE(run(u"charts.length"_s, u"AssistantMessage"_s).toInt(), 1);
        QVERIFY(part(u"ChartView"_s));
        run(u"researchChosen(false)"_s, u"Composer"_s);
        QTRY_VERIFY(m_server.asked.contains(u"PATCH /api/conversations/c3 {\"research\":false}"_s));
        QVERIFY(!run(u"research"_s, u"Composer"_s).toBool());
        run(u"Store.go('')"_s);

        // Only icons when the names would end up under the send button.
        auto *window = qobject_cast<QQuickWindow *>(m_engine->rootObjects().first());
        const QSize size = window->size();
        window->resize(560, size.height());
        QTRY_VERIFY(run(u"tight"_s, u"Composer"_s).toBool());
        window->resize(1180, size.height());
        QTRY_VERIFY(!run(u"tight"_s, u"Composer"_s).toBool());
        window->resize(size);
    }

    void money()
    {
        run(u"Store.goPage('money')"_s);
        QTRY_VERIFY(part(u"MoneyOverview"_s));
        QCOMPARE(text(u"Store.amount(1234.5)"_s), u"$1,234.50"_s);
        QCOMPARE(text(u"Store.change(5, 'CAD')"_s), u"+CA$5.00"_s);
        QCOMPARE(run(u"Store.amountFrom('$1,234.50')"_s).toDouble(), 1234.5);
        QVERIFY(run(u"Store.amountFrom('12 or so') === null"_s).toBool());

        run(u"tab = 'transactions'"_s, u"MoneyPage"_s);
        QTRY_COMPARE(run(u"found ? found.items.length : 0"_s, u"Transactions"_s).toInt(), 2);
        run(u"filterChosen({ category: 'Dining' })"_s, u"Transactions"_s);
        QTRY_VERIFY(m_server.asked.contains(u"GET /api/money/transactions?category=Dining&limit=100"_s));
        m_server.answers[u"PATCH /api/money/transactions/1"_s] = "{}";
        run(u"choose(found.items[0], 'Utilities', false)"_s, u"Transactions"_s);
        QTRY_COMPARE(text(u"offer ? offer.category : ''"_s, u"Transactions"_s), u"Utilities"_s);
        QVERIFY(m_server.asked.contains(u"PATCH /api/money/transactions/1 {\"category\":\"Utilities\",\"every\":false}"_s));

        run(u"tab = 'budgets'"_s, u"MoneyPage"_s);
        QCOMPARE(run(u"rows[0].limit"_s, u"Budgets"_s).toInt(), 90);
        QCOMPARE(run(u"rows[0].usual"_s, u"Budgets"_s).toInt(), 100);

        run(u"tab = 'bills'"_s, u"MoneyPage"_s);
        run(u"show(null)"_s, u"BillSheet"_s);
        run(u"save()"_s, u"BillSheet"_s);
        QCOMPARE(text(u"problem"_s, u"BillSheet"_s), u"Choose who it's paid to."_s);
        m_server.answers[u"PUT /api/money/bills"_s] = "{}";
        run(u"show(Store.money.recurring[1])"_s, u"BillSheet"_s);
        run(u"due = '2027-02-01'; save()"_s, u"BillSheet"_s);
        QTRY_VERIFY(m_server.asked.contains(u"PUT /api/money/bills {\"amount\":900,\"cadence\":\"monthly\",\"due\":\"2027-02-01\",\"merchant\":\"Rent\"}"_s));
        QTRY_VERIFY(!run(u"visible"_s, u"BillSheet"_s).toBool());

        run(u"tab = 'accounts'"_s, u"MoneyPage"_s);
        QTRY_VERIFY(part(u"Accounts"_s));
        m_server.answers[u"PATCH /api/money/accounts/2"_s] = "{}";
        run(u"show(Store.money.accounts[1]); kind = 'other'; away = true; save()"_s, u"AccountSheet"_s);
        QTRY_VERIFY(m_server.asked.contains(u"PATCH /api/money/accounts/2 {\"hidden\":true,\"kind\":\"other\"}"_s));
        run(u"tab = 'overview'; Store.assistant = true"_s, u"MoneyPage"_s);
        QTRY_COMPARE(text(u"chatId"_s, u"MoneyPage"_s), u"c1"_s); // the page's own chat
        QTest::qWait(300);
        run(u"Store.assistant = false"_s);
    }

    void portfolio()
    {
        run(u"Store.goPage('portfolio')"_s);
        QTRY_VERIFY(part(u"Holdings"_s));
        QCOMPARE(text(u"rows[0].symbol"_s, u"Holdings"_s), u"AAA"_s);
        run(u"by('gain')"_s, u"Holdings"_s);
        QCOMPARE(text(u"rows[2].name"_s, u"Holdings"_s), u"Cash"_s); // no gain goes last
        QCOMPARE(run(u"parts.length"_s, u"Split"_s).toInt(), 8);
        QCOMPARE(text(u"parts[7].name"_s, u"Split"_s), u"Other"_s);
        run(u"open = 'Other'"_s, u"Split"_s);
        QTRY_COMPARE(run(u"found ? found.portfolio.length : 0"_s, u"Performance"_s).toInt(), 2);
        run(u"period = '1d'"_s, u"Performance"_s);
        QTRY_COMPARE(text(u"foundPeriod"_s, u"Performance"_s), u"1d"_s);

        run(u"show(Store.portfolio.portfolio.positions[0])"_s, u"HoldingSheet"_s);
        QTRY_VERIFY(run(u"details !== null && points !== null"_s, u"HoldingSheet"_s).toBool());
        QCOMPARE(text(u"month(growth.quarter)"_s, u"HoldingSheet"_s), u"Sep 2026"_s);
        run(u"whole = true"_s, u"HoldingSheet"_s);
        QTest::qWait(100);
        run(u"close()"_s, u"HoldingSheet"_s);
        run(u"open()"_s, u"TypedHoldings"_s);
        QTest::qWait(100);
        run(u"close()"_s, u"TypedHoldings"_s);
    }

    void aSpace()
    {
        run(u"Store.goSpace('s1')"_s);
        QTRY_COMPARE(run(u"files.length"_s, u"SpacePage"_s).toInt(), 1);
        QTemporaryDir folder;
        for (const char *name : {"one.txt", "two.txt"}) {
            QFile file(folder.filePath(QString::fromLatin1(name)));
            QVERIFY(file.open(QIODevice::WriteOnly) && file.write(name) > 0);
        }
        // Files stay with the space they were added to, wherever the user goes meanwhile.
        m_server.answers[u"POST /api/projects/s1/files"_s] = "{}";
        run(u"add(['file://%1/one.txt', 'file://%1/two.txt'])"_s.arg(folder.path()), u"SpacePage"_s);
        run(u"Store.goSpace('s2')"_s);
        QTRY_VERIFY(m_server.asked.contains(u"POST /api/projects/s1/files two.txt"_s));
        QVERIFY(m_server.asked.contains(u"POST /api/projects/s1/files one.txt"_s));
        QTRY_COMPARE(run(u"reading.length + files.length"_s, u"SpacePage"_s).toInt(), 0);
    }

    void settings()
    {
        for (const auto source : {"external", "managed"}) {
            m_server.answers[u"GET /api/settings"_s].replace("\"external\"", QByteArray("\"") + source + "\"");
            run(u"Store.refreshSettings()"_s);
            QTRY_COMPARE(text(u"Store.settings.engine_source"_s), QString::fromLatin1(source));
            for (const auto section : {"general", "chat", "model", "hardware", "sources", "finance", "data"}) {
                run(u"Store.section = '%1'"_s.arg(QString::fromLatin1(section)));
                QTest::qWait(120);
                QVERIFY(run(u"opened"_s, u"Settings"_s).toBool());
            }
        }
        run(u"Store.section = ''"_s);
    }

    void colors()
    {
        // Words on a filled button can be read in both themes.
        for (const auto choice : {"light", "dark"}) {
            run(u"Theme.choice = '%1'"_s.arg(QString::fromLatin1(choice)));
            const auto ink = run(u"Theme.actionInk"_s).value<QColor>(), fill = run(u"Theme.action"_s).value<QColor>();
            QVERIFY(qAbs(ink.lightness() - fill.lightness()) > 150);
        }
    }

    void holding()
    {
        // What has to be held does nothing on a click.
        run(u"Store.section = 'finance'"_s);
        QTRY_VERIFY(part(u"Confirm"_s));
        run(u"open()"_s, u"Confirm"_s);
        QTRY_VERIFY(run(u"opened"_s, u"Confirm"_s).toBool());
        auto *window = qobject_cast<QQuickWindow *>(m_engine->rootObjects().first());
        QQuickItem *button = window->activeFocusItem();
        QVERIFY(button && button->property("hold").toBool());
        QTest::qWait(300); // until the window has its size
        const QPoint at = button->mapToScene(QPointF(button->width() / 2, button->height() / 2)).toPoint();
        QTest::mouseClick(window, Qt::LeftButton, {}, at);
        QTest::qWait(150);
        QVERIFY(run(u"opened"_s, u"Confirm"_s).toBool());
        QVERIFY(!m_server.asked.contains(u"DELETE /api/money/connection"_s));
        m_server.answers[u"DELETE /api/money/connection"_s] = json("{}");
        QTest::mouseMove(window, at);
        QTest::mousePress(window, Qt::LeftButton, {}, at);
        QTRY_VERIFY(button->property("pressed").toBool());
        QTRY_VERIFY(m_server.asked.contains(u"DELETE /api/money/connection"_s));
        QTest::mouseRelease(window, Qt::LeftButton, {}, at);
        QVERIFY(!run(u"visible"_s, u"Confirm"_s).toBool() || !run(u"opened"_s, u"Confirm"_s).toBool());
        run(u"Store.section = ''"_s);
    }

    void hiddenAmounts()
    {
        m_server.answers[u"GET /api/settings"_s].replace("\"hide_amounts\": false", "\"hide_amounts\": true");
        run(u"Store.refreshSettings()"_s);
        QTRY_VERIFY(run(u"Store.hidden"_s).toBool());
        QCOMPARE(text(u"Store.amount(5)"_s), u"••••"_s);
        QCOMPARE(text(u"Store.change(5)"_s), u"••••"_s);
        run(u"Store.goPage('money')"_s);
        QTest::qWait(200);
        // Nothing that is drawn may still name an amount.
        std::function<void(QQuickItem *)> look = [&](QQuickItem *item) {
            if (!item->isVisible())
                return;
            QVERIFY2(!item->property("text").toString().contains(u'$'), qPrintable(item->property("text").toString()));
            for (QQuickItem *child : item->childItems())
                look(child);
        };
        look(qobject_cast<QQuickItem *>(part(u"MoneyPage"_s)));
        run(u"Store.goPage('portfolio')"_s);
        QTest::qWait(200);
        QCOMPARE(text(u"cell(rows[0], 'value')[0]"_s, u"Holdings"_s), u"••••"_s);
    }
};

QTEST_MAIN(Screens)
#include "screens.moc"
