// SPDX-License-Identifier: AGPL-3.0-or-later
#include "markdown.h"

#include <QMap>
#include <QRegularExpression>
#include <QSet>
#include <algorithm>

using namespace Qt::StringLiterals;
using Re = QRegularExpression;

namespace md {
namespace {

const Re INLINE(uR"((\*\*[^*\n]+\*\*|`[^`\n]+`|\[[^\]\n]+\]\(https?://(?:[^\s()]|\([^\s()]*\))+\)|\*[^*\s][^*\n]*\*))"_s);
const Re LINK(uR"(\[([^\]\n]+)\]\((https?://(?:[^\s()]|\([^\s()]*\))+)\))"_s);
const Re HEADING(uR"(^(#{1,4})\s+(.*)$)"_s);
const Re BULLET(uR"(^\s*[-*•]\s+(.*)$)"_s);
const Re NUMBER(uR"(^\s*(\d+)[.)]\s+(.*)$)"_s);
const Re QUOTE(uR"(^\s*>\s?(.*)$)"_s);
const Re RULE(uR"(^\s*(-{3,}|\*{3,}|_{3,})\s*$)"_s);
const Re CHART(uR"(^\s*\[chart:\s*(.+?)\s*\]\s*$)"_s, Re::CaseInsensitiveOption);
const Re DIVIDER(uR"(^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$)"_s);
const Re FIGURE(uR"(^[~≈<>]?\s?[-−+]?\s?[$€£]?\d[\d,.]*\s?(%|×|x|[KMBTkmbt]n?|pp|bps?)?$)"_s);
const Re NUMBERED(uR"(^(\d+)[.)]\s+(.*)$)"_s);

bool has(const Re &pattern, const QString &line) { return pattern.match(line).hasMatch(); }

qsizetype indent(const QString &line)
{
    qsizetype n = 0;
    while (n < line.size() && line[n].isSpace())
        ++n;
    return n;
}

QStringList cells(const QString &line)
{
    QString inner = line.trimmed();
    if (inner.startsWith(u'|'))
        inner.remove(0, 1);
    if (inner.endsWith(u'|'))
        inner.chop(1);
    QStringList out = inner.split(u'|');
    for (QString &cell : out)
        cell = cell.trimmed();
    return out;
}

bool startsTable(const QStringList &lines, qsizetype at)
{
    return lines[at].contains(u'|') && at + 1 < lines.size() && lines[at + 1].contains(u'-') && has(DIVIDER, lines[at + 1]);
}

/// The lines that belong to a list item because they are indented under it.
QStringList under(const QStringList &lines, qsizetype from, qsizetype own)
{
    qsizetype end = from;
    qsizetype least = 1000;
    for (qsizetype i = from; i < lines.size(); ++i) {
        if (lines[i].trimmed().isEmpty())
            continue;
        if (indent(lines[i]) < own + 2)
            break;
        end = i + 1;
        least = std::min(least, indent(lines[i]));
    }
    QStringList found = lines.mid(from, end - from);
    for (QString &line : found)
        line = line.mid(least);
    return found;
}

/// Whether a column holds figures, so that they are lined up on the right.
bool figures(const QList<QStringList> &rows, qsizetype column)
{
    int found = 0;
    for (const QStringList &row : rows) {
        const QString cell = plain(row[column]);
        if (cell.isEmpty() || cell == u"—" || cell == u"–" || cell == u"-" || cell.compare(u"n/a", Qt::CaseInsensitive) == 0)
            continue;
        if (!has(FIGURE, cell))
            return false;
        ++found;
    }
    return found > 0;
}

QString link(const QString &label, const QString &url, const Look &look)
{
    return u"<a href=\"%1\" style=\"color:%2\">%3</a>"_s.arg(url.toHtmlEscaped(), look.link, inlineHtml(label, look));
}

} // namespace

QString plain(const QString &text)
{
    QString out = text;
    out.replace(LINK, u"\\1"_s);
    return out.remove(u"**"_s).remove(u'`').remove(u'*').trimmed();
}

Blocks parse(const QString &source)
{
    Blocks blocks;
    QString whole = source;
    const QStringList lines = whole.replace(u"\r\n"_s, u"\n"_s).split(u'\n');
    const auto fence = [&](qsizetype i) { return lines[i].trimmed().startsWith(u"```"); };
    qsizetype i = 0;
    while (i < lines.size()) {
        const QString &line = lines[i];
        if (line.trimmed().isEmpty()) {
            ++i;
            continue;
        }
        Block block;
        if (fence(i)) {
            QStringList code;
            for (++i; i < lines.size() && !fence(i); ++i)
                code << lines[i];
            ++i; // the closing fence, if it has arrived yet
            block.kind = Block::Code;
            block.text = code.join(u'\n');
        } else if (startsTable(lines, i)) {
            block.kind = Block::Table;
            block.head = cells(line);
            const QStringList marks = cells(lines[i + 1]);
            for (i += 2; i < lines.size() && lines[i].contains(u'|'); ++i) {
                QStringList row = cells(lines[i]);
                row.resize(block.head.size());
                block.rows << row;
            }
            for (qsizetype c = 0; c < block.head.size(); ++c)
                block.right << (marks.value(c).endsWith(u':') || (c > 0 && figures(block.rows, c)));
        } else if (has(RULE, line)) {
            block.kind = Block::Rule;
            ++i;
        } else if (const auto chart = CHART.match(line); chart.hasMatch()) {
            block.kind = Block::Chart;
            block.text = chart.captured(1);
            ++i;
        } else if (has(QUOTE, line)) {
            QStringList quote;
            for (; i < lines.size() && has(QUOTE, lines[i]); ++i)
                quote << QUOTE.match(lines[i]).captured(1);
            block.kind = Block::Quote;
            block.text = quote.join(u'\n');
        } else if (const auto heading = HEADING.match(line); heading.hasMatch()) {
            block.kind = Block::Heading;
            block.level = int(heading.capturedLength(1));
            block.text = heading.captured(2);
            ++i;
        } else if (has(BULLET, line) || has(NUMBER, line)) {
            block.kind = Block::List;
            block.ordered = has(NUMBER, line);
            const Re &pattern = block.ordered ? NUMBER : BULLET;
            if (block.ordered)
                block.start = NUMBER.match(line).captured(1).toInt();
            while (i < lines.size() && has(pattern, lines[i])) {
                const QStringList inner = under(lines, i + 1, indent(lines[i]));
                block.items.push_back({pattern.match(lines[i]).captured(block.ordered ? 2 : 1), parse(inner.join(u'\n'))});
                i += 1 + inner.size();
                // Blank lines between items do not end the list when another item follows.
                while (i + 1 < lines.size() && lines[i].trimmed().isEmpty() && has(pattern, lines[i + 1]))
                    ++i;
            }
        } else {
            QStringList text{line};
            for (++i; i < lines.size() && !lines[i].trimmed().isEmpty() && !has(HEADING, lines[i]) && !has(QUOTE, lines[i])
                 && !has(BULLET, lines[i]) && !has(NUMBER, lines[i]) && !startsTable(lines, i) && !fence(i) && !has(CHART, lines[i]);
                 ++i)
                text << lines[i];
            block.text = text.join(u'\n');
        }
        blocks.push_back(std::move(block));
    }
    return blocks;
}

Document read(const QString &source, bool live)
{
    constexpr int SEVERAL = 4;
    Document out;
    static const Re placing(uR"((^|\n)\s*\[(c|ch|cha|char|chart|chart:[^\]\n]*)?$)"_s);
    out.lead = parse(live ? closeBold(QString(source).remove(placing)) : source);
    QMap<int, int> levels; // how many headings of each level
    QMap<int, int> numbered;
    for (const Block &block : out.lead) {
        if (block.kind != Block::Heading)
            continue;
        ++levels[block.level];
        numbered[block.level] += has(NUMBERED, plain(block.text));
    }
    int level = 0;
    for (const auto [at, count] : levels.asKeyValueRange()) {
        if (count >= SEVERAL) {
            level = at;
            break;
        }
    }
    const bool titled = !out.lead.empty() && out.lead.front().kind == Block::Heading;
    // While it is being written, an answer that starts with a title is taken to become a report.
    if (!level && live && titled)
        level = out.lead.front().level + (has(NUMBERED, plain(out.lead.front().text)) ? 0 : 1);
    if (!level)
        return out;

    out.report = true;
    const bool counted = numbered.value(level) >= 3;
    const Blocks all = std::move(out.lead);
    out.lead.clear();
    for (std::size_t i = 0; i < all.size(); ++i) {
        const Block &block = all[i];
        const QString text = plain(block.text);
        if (block.kind == Block::Rule)
            continue; // each section has a line of its own
        if (block.kind == Block::Heading && block.level <= level) {
            const auto parts = NUMBERED.match(text);
            const bool odd = counted && !parts.hasMatch();
            if (i == 0 && (block.level < level || odd)) {
                out.title = text;
                continue;
            }
            if (i == 1 && !out.title.isEmpty() && odd) {
                out.subtitle = text;
                continue;
            }
            out.sections << (parts.hasMatch() ? Section{parts.captured(1), parts.captured(2), {}} : Section{{}, text, {}});
            continue;
        }
        (out.sections.isEmpty() ? out.lead : out.sections.last().blocks).push_back(block);
    }
    return out;
}

QList<Fact> facts(const QString &text)
{
    static const Re named(uR"(^([^:]{2,40}):\s+(.+)$)"_s);
    static const Re asOf(uR"(^(As of)\s+(.+)$)"_s, Re::CaseInsensitiveOption);
    static const Re noted(uR"(^(.+?)\s*\((.+)\)$)"_s);
    if (text.contains(u'\n'))
        return {};
    QString bare = text;
    const QStringList parts = bare.remove(u"**"_s).split(u" | "_s);
    if (parts.size() < 3)
        return {};
    QList<Fact> out;
    int with = 0;
    for (const QString &part : parts) {
        if (part.size() > 120)
            return {};
        Fact fact{{}, part.trimmed(), {}};
        auto match = named.match(fact.value);
        if (!match.hasMatch())
            match = asOf.match(fact.value);
        if (match.hasMatch()) {
            ++with;
            fact = {match.captured(1).trimmed(), match.captured(2).trimmed(), {}};
        }
        if (const auto note = noted.match(fact.value); note.hasMatch() && !fact.value.contains(u"]("))
            fact = {fact.label, note.captured(1), note.captured(2)};
        out << fact;
    }
    return with >= 2 ? out : QList<Fact>{};
}

QList<Link> links(const QString &source)
{
    QList<Link> out;
    QSet<QString> seen;
    for (const auto &match : LINK.globalMatch(source)) {
        const QString url = match.captured(2);
        if (!seen.contains(url))
            out << Link{plain(match.captured(1)), url};
        seen << url;
    }
    return out;
}

QString inlineHtml(const QString &text, const Look &look)
{
    QString out;
    qsizetype done = 0;
    const auto add = [&](const QString &part) {
        QString safe = part.toHtmlEscaped();
        safe.replace(u"[E]"_s, u"<font color=\"%1\">[E]</font>"_s.arg(look.dim));
        out += safe.replace(u'\n', u"<br>"_s);
    };
    for (const auto &match : INLINE.globalMatch(text)) {
        add(text.mid(done, match.capturedStart() - done));
        done = match.capturedEnd();
        const QString part = match.captured();
        if (part.startsWith(u"**"))
            out += u"<b>%1</b>"_s.arg(inlineHtml(part.mid(2, part.size() - 4), look));
        else if (part.startsWith(u'`'))
            out += u"<code style=\"background:%1\">%2</code>"_s.arg(look.soft, part.mid(1, part.size() - 2).toHtmlEscaped());
        else if (const auto to = LINK.match(part); to.hasMatch())
            out += link(to.captured(1), to.captured(2), look);
        else
            out += u"<i>%1</i>"_s.arg(inlineHtml(part.mid(1, part.size() - 2), look));
    }
    add(text.mid(done));
    return out;
}

QString html(const Blocks &blocks, const Look &look)
{
    QString out;
    const QString gap = QString::number(look.size * 5 / 8);
    const QString space = u"margin-top:0;margin-bottom:%1px;line-height:130%"_s.arg(gap);
    for (const Block &block : blocks) {
        switch (block.kind) {
        case Block::Heading: {
            const int size = look.size + (block.level <= 2 ? 3 : block.level == 3 ? 1 : 0);
            out += u"<h4 style=\"font-size:%1px;margin-top:%2px;margin-bottom:%3px\">%4</h4>"_s.arg(size)
                       .arg(look.size)
                       .arg(look.size * 3 / 8)
                       .arg(inlineHtml(block.text, look));
            break;
        }
        case Block::Code:
            out += u"<pre style=\"background:%1;white-space:pre-wrap;margin-bottom:%2px\">%3</pre>"_s.arg(
                look.soft, gap, block.text.toHtmlEscaped());
            break;
        case Block::Rule:
            out += u"<hr>"_s;
            break;
        case Block::Quote:
            out += u"<p style=\"%1;margin-left:14px;color:%2\">%3</p>"_s.arg(space, look.dim, inlineHtml(block.text, look));
            break;
        case Block::List: {
            const QString tag = block.ordered ? u"ol"_s : u"ul"_s;
            out += u"<%1 start=\"%2\" style=\"margin-top:0;margin-bottom:%3px\">"_s.arg(tag).arg(block.start).arg(gap);
            for (const Item &item : block.items)
                out += u"<li style=\"margin-bottom:%1px;line-height:126%\">%2%3</li>"_s.arg(look.size / 4).arg(
                    inlineHtml(item.text, look), html(item.inside, look));
            out += u"</%1>"_s.arg(tag);
            break;
        }
        case Block::Table: // drawn on their own
        case Block::Chart:
            break;
        case Block::Paragraph:
            out += u"<p style=\"%1\">%2</p>"_s.arg(space, inlineHtml(block.text, look));
            break;
        }
    }
    return out;
}

QString closeBold(const QString &text)
{
    static const Re stars(uR"(\*\*\s*$)"_s);
    const QString line = text.mid(text.lastIndexOf(u'\n') + 1);
    if (line.count(u"**"_s) % 2 == 0)
        return text;
    if (has(stars, line))
        return QString(text).remove(stars);
    QString out = text;
    while (!out.isEmpty() && out.back().isSpace())
        out.chop(1);
    return out + u"**"_s;
}

} // namespace md
