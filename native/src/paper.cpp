// SPDX-License-Identifier: AGPL-3.0-or-later
#include "paper.h"

#include <QAbstractTextDocumentLayout>
#include <QGuiApplication>
#include <QImage>
#include <QLocale>
#include <QPainter>
#include <QPdfWriter>
#include <QRegularExpression>
#include <QTextBlock>
#include <QTextCursor>
#include <QTextDocument>
#include <QTextTable>
#include <QUrl>
#include <algorithm>
#include <cmath>
#include <numeric>

#include "format.h"
#include "markdown.h"

using namespace Qt::StringLiterals;

namespace {

// Everything is laid out in pixels of 1/96 inch, and drawn as shapes and text, not as a picture.
constexpr double SIDE = 64, HEAD = 56, FOOT = 74;
constexpr int TEXT = 13;
const QString BRAND = u"#c2470a"_s;
const QString INK = u"#171717"_s;
const QString DIM = u"#666666"_s;
const QString LINE = u"#e7e7e7"_s;
const md::Look LOOK{BRAND, DIM, u"#f4f4f4"_s, TEXT};
const ChartColors COLORS{QColor(LINE), QColor(0xd4d4d4), QColor(DIM), QColor(INK), Qt::white,
                         {0x257de0, 0xf47230, 0x00b894, 0xf2a600, 0xee7fac, 0x008a17, 0x6a4ce2, 0xec4647}};

QFont inter(int size, bool bold = false)
{
    QFont font = QGuiApplication::font();
    font.setPixelSize(size);
    font.setWeight(bold ? QFont::Bold : QFont::Normal);
    font.setHintingPreference(QFont::PreferNoHinting);
    return font;
}

const QImage &logo()
{
    static const QImage image(u":/logo.svg"_s);
    return image;
}

/// Things in the text that are drawn: the heading of the first page, and the charts.
class Drawings : public QObject, public QTextObjectInterface {
    Q_OBJECT
    Q_INTERFACES(QTextObjectInterface)

public:
    enum { Type = QTextFormat::UserObject + 1, Which = QTextFormat::UserProperty + 1 };
    Drawings(QList<Chart> charts, QString date, double width) : m_charts(std::move(charts)), m_date(std::move(date)), m_width(width) {}

    QSizeF intrinsicSize(QTextDocument *, int, const QTextFormat &format) override
    {
        const int which = format.intProperty(Which);
        return {m_width, which < 0 ? 58 : m_charts[which].heightFor(m_width, inter(12)) + 6};
    }

    void drawObject(QPainter *painter, const QRectF &rect, QTextDocument *, int, const QTextFormat &format) override
    {
        const int which = format.intProperty(Which);
        painter->save();
        painter->translate(rect.topLeft());
        if (which >= 0) {
            m_charts[which].paint(*painter, m_width, inter(12), COLORS);
        } else {
            painter->setRenderHint(QPainter::SmoothPixmapTransform);
            painter->drawImage(QRectF(0, 0, 30, 30), logo());
            painter->setPen(QColor(INK));
            painter->setFont(inter(19, true));
            painter->drawText(QRectF(40, 0, 300, 30), Qt::AlignVCenter, u"Marmalade"_s);
            painter->setPen(QColor(DIM));
            painter->setFont(inter(12));
            painter->drawText(QRectF(0, 0, m_width, 30), Qt::AlignRight | Qt::AlignVCenter, m_date);
            painter->fillRect(QRectF(0, 40, m_width, 3), QColor(0xe5610b));
        }
        painter->restore();
    }

private:
    QList<Chart> m_charts;
    QString m_date;
    double m_width;
};

QString mark(int which) { return u"<p style=\"margin:0\">\ue000%1\ue001</p>"_s.arg(which); }

QString row(const QStringList &cells, const QList<bool> &right, const QString &tag, const QString &line)
{
    QString out = u"<tr>"_s;
    for (qsizetype c = 0; c < cells.size(); ++c)
        out += u"<%1 align=\"%2\" valign=\"%3\" style=\"border-bottom:1px solid %4;font-size:12px;%5\">%6</%1>"_s.arg(
            tag, right.value(c) ? u"right"_s : u"left"_s, tag == u"th" ? u"bottom"_s : u"top"_s, line,
            tag == u"th" ? u"font-weight:700;color:%1"_s.arg(DIM) : QString(), md::inlineHtml(format::label(cells[c]), LOOK));
    return out + u"</tr>"_s;
}

QString table(const md::Block &block)
{
    QString out = u"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"5\" style=\"border-collapse:collapse;"
                  "margin-top:4px;margin-bottom:14px\"><thead>"_s
        + row(block.head, block.right, u"th"_s, BRAND) + u"</thead>"_s;
    for (const QStringList &cells : block.rows)
        out += row(cells, block.right, u"td"_s, LINE);
    return out + u"</table>"_s;
}

/// Key figures side by side, four to a line.
QString strip(const QList<md::Fact> &facts)
{
    constexpr qsizetype ACROSS = 4;
    QString out = u"<table width=\"100%\" cellspacing=\"0\" cellpadding=\"9\" bgcolor=\"#fdf0e7\" "
                  "style=\"margin-top:4px;margin-bottom:14px\">"_s;
    for (qsizetype i = 0; i < facts.size(); i += ACROSS) {
        out += u"<tr>"_s;
        for (qsizetype c = i; c < i + ACROSS && (c < facts.size() || i > 0); ++c) {
            const md::Fact fact = facts.value(c);
            out += u"<td valign=\"top\" width=\"%1%\">"_s.arg(100 / std::min(ACROSS, facts.size()));
            if (!fact.label.isEmpty())
                out += u"<span style=\"font-size:10px;color:%1\">%2</span><br>"_s.arg(DIM, md::inlineHtml(fact.label, LOOK));
            out += u"<span style=\"font-size:14px;font-weight:700\">%1</span>"_s.arg(md::inlineHtml(format::label(fact.value), LOOK));
            if (!fact.note.isEmpty())
                out += u"<br><span style=\"font-size:10px;color:%1\">%2</span>"_s.arg(DIM, md::inlineHtml(fact.note, LOOK));
            out += u"</td>"_s;
        }
        out += u"</tr>"_s;
    }
    return out + u"</table>"_s;
}

QString drawn(const QList<Chart> &charts, int which)
{
    return u"<h4 style=\"font-size:12px;margin-top:8px;margin-bottom:4px\">%1</h4>"_s.arg(charts[which].title.toHtmlEscaped()) + mark(which);
}

/// Charts that the text has a place for stand there, and are taken off the list of those still to place.
QString body(const md::Blocks &blocks, const QList<Chart> &charts, QList<int> &left)
{
    QString out;
    for (const md::Block &block : blocks) {
        const QList<md::Fact> facts = block.kind == md::Block::Paragraph ? md::facts(block.text) : QList<md::Fact>{};
        if (block.kind == md::Block::Chart) {
            const auto one = std::ranges::find_if(left, [&](int n) { return !charts[n].title.compare(block.text, Qt::CaseInsensitive); });
            if (one != left.end()) {
                out += drawn(charts, *one);
                left.erase(one);
            }
        } else {
            out += block.kind == md::Block::Table ? table(block) : !facts.isEmpty() ? strip(facts) : md::html({block}, LOOK);
        }
    }
    return out;
}

/// Moves a heading to the next page when what it is about starts there, and ends a table on the page
/// of its last row: Qt repeats the head on every page the table reaches, even with just the space under it.
void settle(QTextDocument &doc, double page)
{
    const QAbstractTextDocumentLayout *layout = doc.documentLayout();
    const auto pageOf = [&](double y) { return int(std::floor(y / page)); };
    for (QTextBlock block = doc.begin(); block.isValid(); block = block.next()) {
        const QTextBlock next = block.next();
        if (QTextTable *table = QTextCursor(block).currentTable(); table && table->lastCursorPosition().block() == block) {
            QTextTableFormat format = table->format();
            double end = 0;
            for (int c = 0; c < table->columns(); ++c)
                end = std::max(end, layout->blockBoundingRect(table->cellAt(table->rows() - 1, c).lastCursorPosition().block()).bottom());
            if (format.headerRowCount() && pageOf(layout->frameBoundingRect(table).bottom()) != pageOf(end)) {
                format.setBottomMargin(0);
                table->setFormat(format);
                doc.markContentsDirty(0, doc.characterCount());
            }
        }
        if (!block.blockFormat().headingLevel() || !next.isValid())
            continue;
        const double top = layout->blockBoundingRect(block).top();
        QTextBlock first = next;
        while (first.blockFormat().headingLevel() && first.next().isValid())
            first = first.next();
        // A chart or the first two lines have to fit under it.
        const double needed = std::min(layout->blockBoundingRect(first).height(), first.text().contains(QChar::ObjectReplacementCharacter) ? page : 40.0);
        if (pageOf(layout->blockBoundingRect(first).top() + needed) == pageOf(top) || std::fmod(top, page) < 30)
            continue;
        QTextBlockFormat format = block.blockFormat();
        format.setPageBreakPolicy(QTextFormat::PageBreak_AlwaysBefore);
        QTextCursor(block).setBlockFormat(format);
        doc.markContentsDirty(0, doc.characterCount()); // Qt loses track of the rest otherwise
    }
}

} // namespace

QString Paper::save(const QString &path) const
{
    const md::Document read = md::read(content);
    const QString name = read.title.isEmpty() ? title : read.title;
    QPdfWriter writer(path);
    const bool letter = QLocale().measurementSystem() == QLocale::ImperialUSSystem || QLocale().territory() == QLocale::Canada;
    writer.setPageSize(QPageSize(letter ? QPageSize::Letter : QPageSize::A4));
    writer.setPageMargins(QMarginsF());
    writer.setResolution(600);
    writer.setTitle(name);
    writer.setCreator(u"Marmalade"_s);
    const double scale = writer.resolution() / 96.0;
    const QSizeF sheet = QSizeF(writer.width(), writer.height()) / scale;
    const QSizeF room(sheet.width() - 2 * SIDE, sheet.height() - HEAD - FOOT);

    QString html = mark(-1) + u"<h1 style=\"font-size:24px;margin-top:0;margin-bottom:%2px\">%1</h1>"_s.arg(name.toHtmlEscaped()).arg(read.subtitle.isEmpty() ? 12 : 3);
    if (!read.subtitle.isEmpty())
        html += u"<p style=\"font-size:14px;color:%1;margin-top:0;margin-bottom:12px\">%2</p>"_s.arg(DIM, read.subtitle.toHtmlEscaped());
    QList<int> left(charts.size());
    std::iota(left.begin(), left.end(), 0);
    const QString lead = body(read.lead, charts, left);
    QString sections;
    for (const md::Section &section : read.sections) {
        const QString number = section.number.isEmpty() ? QString() : u"<span style=\"color:%1\">%2</span>&nbsp;&nbsp;"_s.arg(BRAND, section.number);
        sections += u"<h2 style=\"font-size:18px;margin-top:26px;margin-bottom:8px\">%1%2</h2>"_s.arg(number, section.title.toHtmlEscaped())
            + body(section.blocks, charts, left);
    }
    QString rest;
    for (const int which : left)
        rest += drawn(charts, which);
    html += (read.report ? lead + rest : rest + lead) + sections;
    if (const QList<md::Link> links = md::links(content); !links.isEmpty()) {
        html += u"<h2 style=\"font-size:18px;margin-top:26px;margin-bottom:8px\">Sources</h2>"_s;
        for (const md::Link &link : links)
            html += u"<p style=\"font-size:11px;margin-top:0;margin-bottom:5px\">%1<br><a href=\"%2\" style=\"color:%3\">%2</a></p>"_s.arg(
                link.label.toHtmlEscaped(), link.url.toHtmlEscaped(), BRAND);
    }
    if (!figures.isEmpty())
        html += u"<p style=\"font-size:11px;color:%1;margin-top:14px\">Its own figures, not from anything it looked up: %2</p>"_s.arg(
            DIM, figures.join(u", "_s).toHtmlEscaped());

    QTextDocument doc;
    doc.setDefaultFont(inter(TEXT));
    doc.setDocumentMargin(0);
    doc.setIndentWidth(20);
    doc.setUseDesignMetrics(true);
    doc.setHtml(html);
    const QLocale us(QLocale::English, QLocale::UnitedStates);
    Drawings drawings(charts, us.toString(date, u"MMMM d, yyyy"_s), room.width());
    doc.documentLayout()->registerHandler(Drawings::Type, &drawings);
    static const QRegularExpression placed(u"\ue000(-?\\d+)\ue001"_s);
    for (QTextCursor at = doc.find(placed); !at.isNull(); at = doc.find(placed, at)) {
        QTextCharFormat format;
        format.setObjectType(Drawings::Type);
        format.setProperty(Drawings::Which, placed.match(at.selectedText()).captured(1).toInt());
        at.insertText(QString(QChar::ObjectReplacementCharacter), format);
    }
    doc.setPageSize(room);
    settle(doc, room.height());

    QPainter painter;
    if (!painter.begin(&writer))
        return u"The PDF couldn't be saved in %1."_s.arg(path);
    painter.scale(scale, scale);
    const int pages = doc.pageCount();
    for (int page = 0; page < pages; ++page) {
        if (page)
            writer.newPage();
        painter.save();
        painter.translate(SIDE, HEAD - page * room.height());
        const QRectF seen(0, page * room.height(), room.width(), room.height());
        painter.setClipRect(seen);
        QAbstractTextDocumentLayout::PaintContext context;
        context.palette.setColor(QPalette::Text, QColor(INK));
        context.clip = seen;
        doc.documentLayout()->draw(&painter, context);
        painter.restore();

        const double y = sheet.height() - FOOT + 26;
        painter.fillRect(QRectF(SIDE, y, room.width(), 1), QColor(LINE));
        painter.drawImage(QRectF(SIDE, y + 10, 15, 15), logo());
        painter.setPen(QColor(BRAND));
        painter.setFont(inter(11, true));
        painter.drawText(QRectF(SIDE + 21, y + 8, 100, 19), Qt::AlignVCenter, u"Marmalade"_s);
        painter.setPen(QColor(DIM));
        painter.setFont(inter(10));
        const QFontMetricsF metrics(painter.font());
        painter.drawText(QRectF(SIDE + 110, y + 8, room.width() - 220, 19), Qt::AlignCenter,
                         metrics.elidedText(name, Qt::ElideRight, room.width() - 220));
        painter.drawText(QRectF(SIDE, y + 8, room.width(), 19), Qt::AlignRight | Qt::AlignVCenter,
                         u"Page %1 of %2"_s.arg(page + 1).arg(pages));
    }
    return painter.end() ? QString() : u"The PDF couldn't be saved in %1."_s.arg(path);
}

#include "paper.moc"
