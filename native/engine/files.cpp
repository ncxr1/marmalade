// SPDX-License-Identifier: AGPL-3.0-or-later
#include "files.h"

#include <QRegularExpression>
#include <QSet>
#include <QStringDecoder>
#include <algorithm>
#include <cmath>
#include <numeric>

#include "place.h"
#include "problem.h"
#include "reader.h"

using namespace Qt::StringLiterals;

namespace {

/// The text of a file that is nothing but text.
std::optional<QString> plain(const QByteArray &data)
{
    const bool wide = data.startsWith("\xff\xfe") || data.startsWith("\xfe\xff");
    QStringDecoder decoder(wide ? QStringDecoder::Utf16 : QStringDecoder::Utf8);
    const QString text = decoder.decode(data);
    if (decoder.hasError() || text.contains(QChar(0)))
        return std::nullopt;
    return text;
}

/// A text in pieces that end where a line or a sentence does, if there is one.
void split(const QString &name, const QString &text, QList<Files::Passage> &found)
{
    for (qsizetype start = 0; start < text.size();) {
        qsizetype end = start + Files::PASSAGE;
        if (end < text.size()) {
            const qsizetype half = start + Files::PASSAGE / 2;
            const QStringView piece = QStringView(text).sliced(half, end - half);
            const qsizetype line = piece.lastIndexOf(u'\n'), sentence = piece.lastIndexOf(u". ");
            end = line >= 0 ? half + line + 1 : sentence >= 0 ? half + sentence + 2 : end;
        }
        found << Files::Passage{name, start, text.mid(start, end - start)};
        start = end;
    }
}

} // namespace

QString Files::tidy(const QString &given)
{
    const QString name = QString(given).replace(u'\\', u'/').section(u'/', -1, -1, QString::SectionSkipEmpty);
    QString line;
    for (const char32_t letter : name.toUcs4())
        line += QChar::isPrint(letter) ? QString::fromUcs4(&letter, 1) : u" "_s;
    line = line.simplified().left(200);
    return line == u"." || line == u".." ? QString() : line;
}

QString Files::read(const QString &name, const QByteArray &data)
{
    const Document document = readDocument(data, name.contains(u'.') ? name.section(u'.', -1) : QString());
    const auto refuse = [&name](const QString &why) { throw Problem{422, name + u' ' + why}; };
    QString text = document.text;
    switch (document.is) {
    case Document::Read:
        break;
    case Document::Scan: {
        QStringList pages;
        for (const int page : document.pages.mid(0, 10))
            pages << QString::number(page);
        const bool some = !document.pages.isEmpty() && document.pages.size() < document.count;
        refuse(u"can't be read. "_s + (some ? u"These pages are scans or pictures: %1."_s.arg(pages.join(u", ")) : u"It is a scan."_s));
        break;
    }
    case Document::Locked:
        refuse(u"is locked with a password. Save a copy without one and add that."_s);
        break;
    case Document::Damaged:
        refuse(u"can't be read. It may be damaged."_s);
        break;
    case Document::Unknown:
        if (const auto found = plain(data))
            text = *found;
        else
            refuse(u"can't be read. PDF, Word, Excel, PowerPoint, CSV and text files work."_s);
    }
    text = text.trimmed();
    if (text.isEmpty())
        throw Problem{422, u"There is no text in %1."_s.arg(name)};
    return text;
}

QJsonObject Files::add(const Db &db, const QString &space, const QString &name, qint64 size, const QString &text)
{
    return *db.row("INSERT INTO files (project_id, name, size, text, added_at) VALUES (?, ?, ?, ?, ?) "
                   "ON CONFLICT (project_id, name) DO UPDATE SET size = excluded.size, text = excluded.text, "
                   "added_at = excluded.added_at RETURNING id, name, size, added_at",
                   {space, name, size, text, stamp()});
}

std::optional<QString> Files::textOf(const Db &db, const QString &space, const QString &name)
{
    const auto row = db.row("SELECT text FROM files WHERE project_id = ? AND name = ? COLLATE NOCASE", {space, name.trimmed()});
    return row ? std::optional(row->value(u"text"_s).toString()) : std::nullopt;
}

QList<Files::Passage> Files::search(const Db &db, const QString &space, const QString &words)
{
    QList<Passage> pieces;
    for (const Db::Row &row : db.rows("SELECT name, text FROM files WHERE project_id = ?", {space}))
        split(row[u"name"].toString(), row[u"text"].toString(), pieces);
    QStringList lowered;
    for (const Passage &piece : std::as_const(pieces))
        lowered << (piece.file + u'\n' + piece.text).toLower();
    static const QRegularExpression word(u"\\w+"_s, QRegularExpression::UseUnicodePropertiesOption);
    QSet<QString> wanted;
    for (const auto &match : word.globalMatch(words.toLower()))
        wanted << match.captured();
    QList<double> scores(pieces.size(), 0);
    for (const QString &one : std::as_const(wanted)) {
        QList<qsizetype> having;
        for (qsizetype at = 0; at < lowered.size(); ++at)
            if (lowered[at].contains(one))
                having << at;
        for (const qsizetype at : std::as_const(having))
            scores[at] += std::log(double(pieces.size() + 1) / double(having.size()));
    }
    QList<qsizetype> ranked(pieces.size());
    std::iota(ranked.begin(), ranked.end(), 0);
    std::ranges::stable_sort(ranked, [&scores](qsizetype a, qsizetype b) { return scores[a] > scores[b]; });
    QList<Passage> found;
    for (const qsizetype at : std::as_const(ranked))
        if (scores[at] > 0)
            found << pieces[at];
    return found;
}
