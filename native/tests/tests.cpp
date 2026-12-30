// SPDX-License-Identifier: AGPL-3.0-or-later
#include <QFontDatabase>
#include <QFile>
#include <QImage>
#include <QPainter>
#include <QTemporaryDir>
#include <QTest>

#include "chart.h"
#include "format.h"
#include "markdown.h"
#include "paper.h"
#include "writer.h"

using namespace Qt::StringLiterals;

class Tests : public QObject {
    Q_OBJECT

private slots:
    void blocks()
    {
        const auto found = md::parse(u"### Costs:\n\n1. **Flour**: 2 cups\n2. Sugar\n   - white\n\nBake it.\n\n> Careful\n> now\n\n---\n```\nx = 1"_s);
        QCOMPARE(found.size(), 6);
        QCOMPARE(found[0].level, 3);
        QCOMPARE(found[1].items.size(), 2);
        QCOMPARE(found[1].items[1].inside.at(0).items.at(0).text, u"white"_s);
        QCOMPARE(found[2].text, u"Bake it."_s);
        QCOMPARE(found[3].text, u"Careful\nnow"_s);
        QCOMPARE(found[4].kind, md::Block::Rule);
        QCOMPARE(found[5].text, u"x = 1"_s); // not closed yet
    }

    void figuresStandOnTheRight()
    {
        const auto table = md::parse(u"| Bank | P/E | ROE | Note |\n|---|---|---|---|\n| PB | 8.41× | **6.50%** | cheap |\n| KEY | 8.30 | — | 2 deals |"_s).at(0);
        QCOMPARE(table.right, (QList<bool>{false, true, true, false}));
        QCOMPARE(table.rows[1][3], u"2 deals"_s);
    }

    void links()
    {
        const md::Look look{u"#c00"_s, u"#666"_s, u"#eee"_s, 16};
        QCOMPARE(md::inlineHtml(u"**A** <b> [x](https://a.example/b_(c)) *y*"_s, look),
                 u"<b>A</b> &lt;b&gt; <a href=\"https://a.example/b_(c)\" style=\"color:#c00\">x</a> <i>y</i>"_s);
        // Only web pages can be opened.
        QVERIFY(!md::inlineHtml(u"[x](javascript:alert(1)) [y](file:///etc/passwd)"_s, look).contains(u"<a "));
        QCOMPARE(md::links(u"[a](https://a.example) [b](https://a.example) [c](https://c.example)"_s).size(), 2);
    }

    void factsInALine()
    {
        const auto found = md::facts(u"**As of 26 December 2026 | Price: $62.64 (+0.7% today) | Market cap: $7.50bn**"_s);
        QCOMPARE(found.size(), 3);
        QCOMPARE(found[1].label, u"Price"_s);
        QCOMPARE(found[1].value, u"$62.64"_s);
        QCOMPARE(found[1].note, u"+0.7% today"_s);
        QVERIFY(md::facts(u"One | two | three"_s).isEmpty());
        QVERIFY(md::facts(u"Plain text: with a colon."_s).isEmpty());
    }

    void reports()
    {
        const auto report = md::read(u"# PB\n## A bank\nPrice: 1 | Yield: 2 | Beta: 3\n## 1. Summary\ntext\n### Part\nmore\n---\n## 2. Business\na\n## 3. Risks\nb\n## 4. Verdict\nc"_s);
        QVERIFY(report.report);
        QCOMPARE(report.title, u"PB"_s);
        QCOMPARE(report.subtitle, u"A bank"_s);
        QCOMPARE(report.lead.size(), 1);
        QCOMPARE(report.sections.size(), 4);
        QCOMPARE(report.sections[0].number, u"1"_s);
        QCOMPARE(report.sections[0].title, u"Summary"_s);
        QCOMPARE(report.sections[0].blocks.size(), 3); // without the line
        QVERIFY(!md::read(u"## Short\nJust one part."_s).report);
        // A title makes it a report while it is written, so that nothing jumps.
        QVERIFY(md::read(u"# PB\n## 1. Sum"_s, true).report);
        QVERIFY(!md::read(u"It is $5."_s, true).report);
        // The first part isn't taken for a title when there is none.
        const auto bare = md::read(u"## 1. A\nx\n## 2. B\nx\n## 3. C\nx\n## 4. D\nx"_s);
        QCOMPARE(bare.title, QString());
        QCOMPARE(bare.sections.size(), 4);
    }

    void chartsInTheText()
    {
        const auto blocks = md::parse(u"Sales grew.\n[chart: Sales by year]\nThen they fell."_s);
        QCOMPARE(blocks.size(), 3);
        QCOMPARE(blocks[1].kind, md::Block::Chart);
        QCOMPARE(blocks[1].text, u"Sales by year"_s);
        // Its line doesn't show while it is being written.
        QCOMPARE(md::read(u"Sales grew.\n[chart: Sal"_s, true).lead.size(), 1);
        QCOMPARE(md::read(u"Sales grew.\n[cha"_s, true).lead.size(), 1);
        QCOMPARE(md::read(u"As [the bank](https://a.exam"_s, true).lead.size(), 1);
    }

    void boldStillArriving()
    {
        QCOMPARE(md::closeBold(u"It is **very imp"_s), u"It is **very imp**"_s);
        QCOMPARE(md::closeBold(u"It is **"_s), u"It is "_s);
        QCOMPARE(md::closeBold(u"It is **done** now"_s), u"It is **done** now"_s);
    }

    void numbers()
    {
        QCOMPARE(format::cell(-1234.5, u"money"_s), u"-$1,234.50"_s);
        QCOMPARE(format::cell(4.0, u"percent"_s), u"4.0%"_s);
        QCOMPARE(format::cell(1250000, u"big"_s), u"1.3M"_s);
        QCOMPARE(format::cell(u"2026-03"_s, u"text"_s), u"Mar 2026"_s);
        QCOMPARE(format::cell({}, u"money"_s), QString());
        QCOMPARE(format::axis(1500, u"money"_s, 20000), u"$1.5K"_s);
        QCOMPARE(format::ticks(75, 167), (QList<double>{75, 100, 125, 150, 175}));
        QCOMPARE(format::ticks(0, 0), (QList<double>{0, 1}));
        QCOMPARE(format::spaced(10, 100, 30), (QList<int>{1, 5, 9}));
        QCOMPARE(format::money(-0.004, u"EUR"_s), u"€0.00"_s);
        QCOMPARE(format::money(1234.5, u"CHF"_s, 0), u"CHF 1,235"_s);
        QCOMPARE(format::percent(0.1234, 1, true), u"+12.3%"_s);
        QCOMPARE(format::percent(-0.00001, 1, true), u"0.0%"_s);
        QCOMPARE(format::fact(5.02e12, u"money"_s, u"USD"_s), u"$5.02T"_s);
        QCOMPARE(format::fact(0.0123, u"price"_s, u"USD"_s), u"$0.0123"_s);
        QCOMPARE(format::fact(1.25, u"percent"_s, u"USD"_s), u"1.25%"_s);
        QCOMPARE(format::fact(u"2027-01-28"_s, u"date"_s, u"USD"_s), u"Jan 28, 2027"_s);
    }

    void aTableInOrder()
    {
        const auto rows = [](const QList<QStringList> &given) {
            QVariantList out;
            for (const QStringList &row : given)
                out << QVariant(QVariantList(row.begin(), row.end()));
            return out;
        };
        const auto order = [](const QVariantList &found) {
            QList<int> out;
            for (const QVariant &one : found)
                out << one.toInt();
            return out;
        };
        Writer writer;
        const QVariantList table = rows({{u"Birch &amp; Co"_s, u"$1,200.00"_s, u"Mar 2026"_s, u"9.5%"_s},
                                         {u"elm 10"_s, u"-$5.00"_s, u"Dec 2025"_s, u"—"_s},
                                         {u"Elm 9"_s, u"$1.3M"_s, u"Jan 2026"_s, u"(12%)"_s},
                                         {u"<b>Total</b>"_s, u"<b>$9M</b>"_s, u""_s, u"100%"_s}});
        const auto by = [&](int column, bool down, const QString &search = {}) { return order(writer.arrange(table, {}, column, down, search)); };
        QCOMPARE(by(-1, false), (QList<int>{0, 1, 2, 3}));
        QCOMPARE(by(0, false), (QList<int>{0, 2, 1, 3})); // 9 before 10, and the total stays last
        QCOMPARE(by(1, true), (QList<int>{2, 0, 1, 3}));
        QCOMPARE(by(2, false), (QList<int>{1, 2, 0, 3}));
        QCOMPARE(by(3, false), (QList<int>{2, 0, 1, 3})); // what isn't known goes last
        QCOMPARE(by(3, true), (QList<int>{0, 2, 1, 3}));
        QCOMPARE(by(1, false, u"ELM"_s), (QList<int>{1, 2}));
        QCOMPARE(by(-1, false, u"& mar"_s), (QList<int>{0}));
        QCOMPARE(by(0, false, u"amp;"_s), QList<int>{});
        // The values count when they are known, not how they are written.
        const QVariantList values{QVariantList{u"A"_s, 1249.0}, QVariantList{u"B"_s, 1201.0}, QVariantList{u"C"_s, QVariant()}};
        const QVariantList shown = rows({{u"A"_s, u"1.2K"_s}, {u"B"_s, u"1.2K"_s}, {u"C"_s, u""_s}});
        QCOMPARE(order(writer.arrange(shown, values, 1, false, {})), (QList<int>{1, 0, 2}));
    }

    void aTableOnDisk()
    {
        QTemporaryDir home;
        const QByteArray before = qgetenv("HOME");
        const QByteArray config = qgetenv("XDG_CONFIG_HOME");
        qputenv("HOME", home.path().toUtf8());
        qputenv("XDG_CONFIG_HOME", home.path().toUtf8());
        const QVariantList rows{QVariantList{u"Name"_s, u"Amount"_s}, QVariantList{u"=SUM(A1), \"x\""_s, -12.5},
                                QVariantList{u"-1+cmd"_s, u"-$5.00"_s}};
        Writer writer;
        const QString first = writer.saveCsv(u"Transactions"_s, rows)[u"path"_s].toString();
        const QString second = writer.saveCsv(u"Transactions"_s, rows)[u"path"_s].toString();
        qputenv("HOME", before);
        config.isNull() ? qunsetenv("XDG_CONFIG_HOME") : qputenv("XDG_CONFIG_HOME", config);
        QVERIFY(first.startsWith(home.path()) && first.endsWith(u"/Transactions.csv"));
        QVERIFY(second.endsWith(u"/Transactions (2).csv")); // nothing is written over
        QFile file(first);
        QVERIFY(file.open(QIODevice::ReadOnly));
        // A text that looks like a formula stays a text, and numbers stay numbers.
        QCOMPARE(file.readAll(), QByteArray("Name,Amount\r\n\"'=SUM(A1), \"\"x\"\"\",-12.5\r\n'-1+cmd,-$5.00\r\n"));
    }

    void charts_data()
    {
        QTest::addColumn<QString>("kind");
        QTest::addColumn<QStringList>("labels");
        QTest::newRow("line") << u"line"_s << QStringList{u"2026-01-01"_s, u"2026-02-01"_s, u"2026-03-01"_s};
        QTest::newRow("bar") << u"bar"_s << QStringList{u"2026-01"_s, u"2026-02"_s, u"2026-03"_s};
        QTest::newRow("stacked") << u"stacked"_s << QStringList{u"2026-01"_s, u"2026-02"_s, u"2026-03"_s};
        QTest::newRow("names") << u"bar"_s << QStringList{u"A long shop name"_s, u"Another long name"_s, u"One more of them"_s};
    }

    void charts()
    {
        QFETCH(QString, kind);
        QFETCH(QStringList, labels);
        const QVariantList values{5.0, -2.0, 9.0};
        const Chart chart = Chart::from({{u"chart"_s, kind}, {u"title"_s, u"T"_s}, {u"unit"_s, u"money"_s}, {u"labels"_s, labels},
                                         {u"series"_s, QVariantList{QVariantMap{{u"name"_s, u"A"_s}, {u"values"_s, values}},
                                                                    QVariantMap{{u"name"_s, u"B"_s}, {u"values"_s, QVariantList{1.0, 6.0, -4.0}}}}}});
        QImage image(300, int(chart.heightFor(300, qApp->font())), QImage::Format_ARGB32);
        image.fill(Qt::white);
        QPainter painter(&image);
        chart.paint(painter, 300, qApp->font(), {Qt::gray, Qt::gray, Qt::black, Qt::black, Qt::white, {Qt::red, Qt::blue}}, 1);
        painter.end();
        int red = 0;
        for (int y = 30; y < image.height(); ++y) {
            for (int x = 0; x < image.width(); ++x)
                red += image.pixelColor(x, y).red() > 200 && image.pixelColor(x, y).blue() < 80;
        }
        QVERIFY2(red > 20, qPrintable(QString::number(red)));
        QCOMPARE(chart.indexAt(-50, 300), 0);
        QCOMPARE(chart.indexAt(900, 300), 2);
    }

    void pdf()
    {
        const QTemporaryDir folder;
        const QString path = folder.filePath(u"a.pdf"_s);
        QString text = u"# Some Bank\nPrice: $5 | Yield: 2% | Beta: 1.1\n"_s;
        for (int n = 1; n < 9; ++n)
            text += u"## %1. Part\nSome words with [a source](https://a.example/%1).\n\n| A | B |\n|---|---|\n| x | 1 |\n\n"_s.arg(n) + u"Long text. "_s.repeated(120) + u"\n\n"_s;
        const Paper paper{u"Chat"_s, text, QDate(2026, 12, 26), {Chart{u"line"_s, u"Price"_s, u"money"_s, {u"2026-01-01"_s, u"2026-02-01"_s}, {{u"P"_s, {1, 2}}}}}, {u"$9"_s}};
        QCOMPARE(paper.save(path), QString());
        QFile file(path);
        QVERIFY(file.open(QIODevice::ReadOnly));
        const QByteArray made = file.readAll();
        QVERIFY(made.startsWith("%PDF"));
        QVERIFY(made.count("/Type /Page\n") >= 4);
        for (int n = 1; n < 9; ++n) // in the text and in the list of sources
            QVERIFY2(made.count("https://a.example/" + QByteArray::number(n)) >= 2, qPrintable(QString::number(n)));
        QVERIFY(!paper.save(u"/nowhere/a.pdf"_s).isEmpty());

        // A chart stands where the text has a place for it, which is on another page here.
        Paper placed = paper;
        placed.content += u"[chart: price]\n"_s;
        QCOMPARE(placed.save(path), QString());
        QVERIFY(QFile(path).size() != made.size());
    }
};

QTEST_MAIN(Tests)
#include "tests.moc"
