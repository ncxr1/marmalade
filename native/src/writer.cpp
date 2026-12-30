// SPDX-License-Identifier: AGPL-3.0-or-later
#include "writer.h"

#include <QDesktopServices>
#include <QClipboard>
#include <QCollator>
#include <QDateTime>
#include <QDir>
#include <QFontMetricsF>
#include <QGuiApplication>
#include <QRegularExpression>
#include <QStandardPaths>
#include <QTextDocument>
#include <algorithm>
#include <cmath>
#include <numeric>
#include <optional>

#include "format.h"
#include "markdown.h"
#include "paper.h"
#ifdef Q_OS_ANDROID
#include "phone.h"
#endif

using namespace Qt::StringLiterals;

namespace {

QVariantList parts(const md::Blocks &blocks, const md::Look &look)
{
    QVariantList out;
    md::Blocks text;
    const auto flush = [&] {
        if (!text.empty())
            out << QVariantMap{{u"kind"_s, u"text"_s}, {u"html"_s, md::html(text, look)}};
        text.clear();
    };
    for (const md::Block &block : blocks) {
        const QList<md::Fact> facts = block.kind == md::Block::Paragraph ? md::facts(block.text) : QList<md::Fact>{};
        if (block.kind == md::Block::Table) {
            flush();
            QVariantList head, rows, right;
            for (const QString &cell : block.head)
                head << md::inlineHtml(cell, look);
            for (const QStringList &row : block.rows) {
                QVariantList cells;
                for (const QString &cell : row)
                    cells << md::inlineHtml(format::label(cell), look);
                rows << QVariant(cells);
            }
            for (const bool one : block.right)
                right << one;
            out << QVariantMap{{u"kind"_s, u"table"_s}, {u"head"_s, head}, {u"rows"_s, rows}, {u"right"_s, right}};
        } else if (block.kind == md::Block::Chart) {
            flush();
            out << QVariantMap{{u"kind"_s, u"chart"_s}, {u"title"_s, block.text}};
        } else if (!facts.isEmpty()) {
            flush();
            QVariantList items;
            for (const md::Fact &fact : facts)
                items << QVariantMap{{u"label"_s, fact.label}, {u"value"_s, md::inlineHtml(format::label(fact.value), look)}, {u"note"_s, fact.note}};
            out << QVariantMap{{u"kind"_s, u"facts"_s}, {u"items"_s, items}};
        } else {
            text.push_back(block);
        }
    }
    flush();
    return out;
}

/// A file name in Downloads that isn't taken.
QString freePath(QString name, const QString &ending)
{
    static const QRegularExpression odd(u"[^\\w .,&()-]+"_s, QRegularExpression::UseUnicodePropertiesOption);
    name = name.replace(odd, u" "_s).simplified().left(80).trimmed();
    if (name.isEmpty() || name.startsWith(u'.'))
        name.prepend(u"Marmalade"_s);
#ifdef Q_OS_ANDROID
    const QDir folder(QStandardPaths::writableLocation(QStandardPaths::CacheLocation) + u"/made"_s); // from there to Downloads
#else
    const QDir folder(QStandardPaths::writableLocation(QStandardPaths::DownloadLocation));
#endif
    folder.mkpath(u"."_s);
    QString path = folder.filePath(name + u'.' + ending);
    for (int n = 2; QFileInfo::exists(path); ++n)
        path = folder.filePath(u"%1 (%2).%3"_s.arg(name).arg(n).arg(ending));
    return path;
}

/// Where a file ended up that was made at a free path.
QString placed(const QString &path, [[maybe_unused]] const QString &type)
{
#ifdef Q_OS_ANDROID
    const QString place = Phone::toDownloads(path, type);
    QFile::remove(path);
    return place;
#else
    return path;
#endif
}

/// The number that a cell such as "-$1,234.50", "(4.2%)" or "1.3M" stands for.
std::optional<double> figure(const QString &text)
{
    static const QRegularExpression form(
        u"^(\\()?([-+\u2212]?)\\s*(?:[A-Z]{0,3}\\p{Sc}|[A-Z]{3}\\s)?\\s*([-+\u2212]?)(\\d[\\d,]*(?:\\.\\d+)?|\\.\\d+)"
        "\\s*(?:([KMBT])|%|[x\u00d7]|[A-Z]{3})?(\\))?$"_s);
    const auto match = form.match(text.trimmed());
    if (!match.hasMatch())
        return {};
    double value = match.captured(4).remove(u',').toDouble();
    if (const QString size = match.captured(5); !size.isEmpty())
        value *= std::pow(1000, u"KMBT"_s.indexOf(size) + 1);
    const auto minus = [&](int n) { return match.captured(n) == u"-"_s || match.captured(n) == u"\u2212"_s; };
    const bool below = minus(2) || minus(3) || (!match.captured(1).isEmpty() && !match.captured(6).isEmpty());
    return below ? -value : value;
}

/// A day such as "Dec 31, 2026", or a month such as "Dec 2026", as a number to sort by.
std::optional<double> day(const QString &text)
{
    for (const QString &form : {u"yyyy-MM-dd"_s, u"yyyy-MM"_s, u"MMM d, yyyy"_s, u"MMMM d, yyyy"_s, u"MMM yyyy"_s, u"MMMM yyyy"_s}) {
        if (const QDate date = QLocale::c().toDate(text.trimmed(), form); date.isValid())
            return double(date.toJulianDay());
    }
    return {};
}

bool blank(const QString &text)
{
    static const QRegularExpression nothing(u"^(?:[-\u2013\u2014]|n/a)?$"_s, QRegularExpression::CaseInsensitiveOption);
    return nothing.match(text.trimmed()).hasMatch();
}

} // namespace

QVariantMap Writer::read(const QString &text, bool live, const QVariantMap &colors) const
{
    const auto name = [&](const QString &key) { return colors[key].value<QColor>().name(); };
    const md::Look look{name(u"brand"_s), name(u"dim"_s), name(u"soft"_s), 16};
    const md::Document doc = md::read(text, live);
    QVariantList sections;
    for (const md::Section &section : doc.sections)
        sections << QVariantMap{{u"number"_s, section.number}, {u"title"_s, section.title}, {u"parts"_s, parts(section.blocks, look)}};
    return {{u"report"_s, doc.report}, {u"title"_s, doc.title}, {u"subtitle"_s, doc.subtitle},
            {u"lead"_s, parts(doc.lead, look)}, {u"sections"_s, sections}};
}

bool Writer::hasTable(const QString &text) const
{
    return std::ranges::any_of(md::parse(text), [](const md::Block &block) { return block.kind == md::Block::Table; });
}

QStringList Writer::charts(const QString &text) const
{
    QStringList out;
    for (const md::Block &block : md::parse(text)) {
        if (block.kind == md::Block::Chart)
            out << block.text.toLower();
    }
    return out;
}

QVariantList Writer::columns(const QStringList &head, const QVariantList &rows, const QVariantList &right, double width, int size) const
{
    constexpr double PADDING = 18;
    static const QRegularExpression tags(u"<[^>]*>"_s);
    static const QRegularExpression space(u"\\s+"_s);
    QFont font = QGuiApplication::font();
    font.setPixelSize(size);
    font.setBold(true); // some cells are
    const QFontMetricsF metrics(font);
    const qsizetype count = head.size();
    QList<double> natural(count, 0), least(count, 0);
    const auto measure = [&](qsizetype c, const QString &html) {
        QString text = html;
        text.remove(tags);
        natural[c] = std::max(natural[c], metrics.horizontalAdvance(text) + PADDING);
        for (const QString &word : text.split(space))
            least[c] = std::max(least[c], metrics.horizontalAdvance(word) + PADDING);
    };
    for (qsizetype c = 0; c < count; ++c) {
        measure(c, head[c]);
        for (const QVariant &row : rows)
            measure(c, row.toList().value(c).toString());
        if (right.value(c).toBool())
            least[c] = natural[c]; // figures stay on one line
    }
    const double wanted = std::accumulate(natural.begin(), natural.end(), 0.0);
    const double needed = std::accumulate(least.begin(), least.end(), 0.0);
    QVariantList out;
    for (qsizetype c = 0; c < count; ++c) {
        double room = least[c];
        if (wanted <= width)
            room = natural[c] + (width - wanted) / double(count);
        else if (needed < width)
            room = least[c] + (natural[c] - least[c]) * (width - needed) / (wanted - needed);
        out << std::floor(room); // whole pixels, so that together they never go past the edge
    }
    return out;
}

QString Writer::plain(const QString &html) const
{
    static const QRegularExpression tags(u"<[^>]*>"_s);
    QString text = html;
    text.remove(tags);
    return text.replace(u"&lt;"_s, u"<"_s).replace(u"&gt;"_s, u">"_s).replace(u"&quot;"_s, u"\""_s).replace(u"&nbsp;"_s, u" "_s)
        .replace(u"&#39;"_s, u"'"_s).replace(u"&amp;"_s, u"&"_s);
}

QVariantList Writer::arrange(const QVariantList &rows, const QVariantList &values, int column, bool down, const QString &search) const
{
    const QStringList wanted = search.split(u' ', Qt::SkipEmptyParts);
    QList<qsizetype> order;
    for (qsizetype r = 0; r < rows.size(); ++r) {
        QStringList words;
        if (!wanted.isEmpty()) {
            for (const QVariant &cell : rows[r].toList())
                words << plain(cell.toString());
        }
        const QString line = words.join(u'\n');
        if (std::ranges::all_of(wanted, [&](const QString &word) { return line.contains(word, Qt::CaseInsensitive); }))
            order << r;
    }
    if (column >= 0) {
        // A last row that alone starts in bold sums up the others, and stays under them.
        const auto bold = [&](qsizetype r) { return rows[r].toList().value(0).toString().startsWith(u"<b>"_s); };
        const bool sum = rows.size() > 2 && bold(rows.size() - 1) && std::ranges::count_if(order, bold) == 1;
        const qsizetype sorted = order.size() - (sum && order.contains(rows.size() - 1) ? 1 : 0);

        QHash<qsizetype, QString> texts;
        QHash<qsizetype, double> figures, days;
        for (qsizetype i = 0; i < sorted; ++i) {
            const qsizetype r = order[i];
            const QVariant value = values.isEmpty() ? rows[r].toList().value(column) : values.value(r).toList().value(column);
            const QString text = values.isEmpty() ? plain(value.toString()) : value.toString();
            if (blank(text))
                continue;
            texts[r] = text;
            if (const auto one = figure(text))
                figures[r] = *one;
            if (const auto one = day(text))
                days[r] = *one;
        }
        // Numbers and days are sorted as such when most of the column is.
        const bool numbers = figures.size() * 2 > texts.size(), dates = !numbers && days.size() * 2 > texts.size();
        const auto &known = numbers ? figures : days;
        QCollator collator;
        collator.setNumericMode(true);
        collator.setCaseSensitivity(Qt::CaseInsensitive);
        const auto has = [&](qsizetype r) { return numbers || dates ? known.contains(r) : texts.contains(r); };
        std::stable_sort(order.begin(), order.begin() + sorted, [&](qsizetype a, qsizetype b) {
            if (!has(a) || !has(b))
                return has(a) && !has(b); // cells without a value go last either way
            if (down)
                std::swap(a, b);
            return numbers || dates ? known[a] < known[b] : collator.compare(texts[a], texts[b]) < 0;
        });
    }
    QVariantList out;
    for (const qsizetype r : order)
        out << r;
    return out;
}

QString Writer::cell(const QVariant &value, const QString &unit) const { return format::cell(value, unit); }

QString Writer::money(double value, const QString &currency, int digits) const { return format::money(value, currency, digits); }
QString Writer::percent(double rate, int digits, bool sign) const { return format::percent(rate, digits, sign); }
QString Writer::number(double value, int digits) const { return format::number(value, digits); }
QString Writer::date(const QString &iso) const { return format::label(iso.left(iso.size() == 7 ? 7 : 10)); }
QString Writer::fact(const QVariant &value, const QString &unit, const QString &currency) const
{
    return format::fact(value, unit, currency);
}

QVariantMap Writer::saveCsv(const QString &name, const QVariantList &rows) const
{
    QString text;
    for (const QVariant &row : rows) {
        QStringList cells;
        for (const QVariant &value : row.toList()) {
            QString cell = value.toString();
            // A spreadsheet would run a text that starts like a formula. A lone figure is no formula.
            if (value.typeId() == QMetaType::QString && !cell.isEmpty() && !figure(cell) && u"=+-@\t"_s.contains(cell[0]))
                cell.prepend(u'\'');
            if (cell.contains(u'"') || cell.contains(u',') || cell.contains(u'\n'))
                cell = u'"' + cell.replace(u'"', u"\"\""_s) + u'"';
            cells << cell;
        }
        text += cells.join(u',') + u"\r\n"_s;
    }
    const QString path = freePath(name, u"csv"_s);
    QFile file(path);
    const QByteArray bytes = text.toUtf8();
    const bool saved = file.open(QIODevice::WriteOnly) && file.write(bytes) == bytes.size();
    file.close();
    const QString place = saved ? placed(path, u"text/csv"_s) : QString();
    return {{u"path"_s, place}, {u"problem"_s, !place.isEmpty() ? QString() : u"The file couldn't be saved in %1."_s.arg(path)}};
}

void Writer::tidy(QQuickTextDocument *document) const
{
    document->textDocument()->setIndentWidth(24);
    document->textDocument()->setDocumentMargin(0);
}

void Writer::copy(const QString &text) const { QGuiApplication::clipboard()->setText(text); }

QVariantMap Writer::savePdf(const QString &title, const QString &content, const QString &created, const QVariantList &charts,
                            const QStringList &figures) const
{
    const md::Document doc = md::read(content);
    const QDateTime when = QDateTime::fromString(created, Qt::ISODate).toLocalTime();
    Paper paper{title, content, when.isValid() ? when.date() : QDate::currentDate(), {}, figures};
    for (const QVariant &view : charts)
        paper.charts << Chart::from(view.toMap());

    const QString path = freePath(doc.title.isEmpty() ? title : doc.title, u"pdf"_s);
    QString problem = paper.save(path);
    const QString place = problem.isEmpty() ? placed(path, u"application/pdf"_s) : QString();
    if (place.isEmpty() && problem.isEmpty())
        problem = u"The PDF couldn't be saved in Downloads."_s;
    return {{u"path"_s, place}, {u"name"_s, QFileInfo(path).fileName()}, {u"problem"_s, problem}};
}

bool Writer::openPdf(const QString &path) const
{
#ifdef Q_OS_ANDROID
    return Phone::open(path, u"application/pdf"_s);
#else
    return QDesktopServices::openUrl(QUrl::fromLocalFile(path));
#endif
}
