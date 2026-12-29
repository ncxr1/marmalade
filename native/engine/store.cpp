// SPDX-License-Identifier: AGPL-3.0-or-later
#include "store.h"

#include <QJsonDocument>

#include "place.h"

using namespace Qt::StringLiterals;

namespace {

QJsonObject shown(Db::Row chat)
{
    chat[u"research"] = chat[u"research"].toInt() != 0;
    return chat;
}

QJsonArray listOf(const QList<Db::Row> &rows)
{
    QJsonArray all;
    for (const Db::Row &row : rows)
        all << row;
    return all;
}

QByteArray packed(const auto &value)
{
    return QJsonDocument(value).toJson(QJsonDocument::Compact);
}

} // namespace

QJsonObject Store::create(const Db &db, const QString &mode, const QString &place, const QString &space, bool research)
{
    const QString id = newId(), now = stamp();
    db.run("INSERT INTO conversations (id, title, mode, place, project_id, research, created_at, updated_at) "
           "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
           {id, NEW_CHAT.toString(), mode, place, space.isEmpty() ? QVariant() : space, research, now, now});
    return shown(*db.row("SELECT * FROM conversations WHERE id = ?", {id}));
}

QJsonArray Store::list(const Db &db, const QString &search)
{
    QList<Db::Row> rows;
    if (search.isEmpty()) {
        rows = db.rows("SELECT * FROM conversations ORDER BY updated_at DESC");
    } else {
        QString safe = search;
        safe.replace(u'\\', u"\\\\"_s).replace(u'%', u"\\%"_s).replace(u'_', u"\\_"_s);
        const QString like = u'%' + safe + u'%';
        rows = db.rows("SELECT * FROM conversations c WHERE title LIKE ? ESCAPE '\\' OR EXISTS (SELECT 1 FROM messages "
                       "WHERE conversation_id = c.id AND content LIKE ? ESCAPE '\\') ORDER BY updated_at DESC",
                       {like, like});
    }
    QJsonArray all;
    for (const Db::Row &row : rows)
        all << shown(row);
    return all;
}

std::optional<QJsonObject> Store::chat(const Db &db, const QString &id)
{
    const auto row = db.row("SELECT * FROM conversations WHERE id = ?", {id});
    if (!row)
        return std::nullopt;
    QJsonArray messages;
    for (Db::Row message : db.rows("SELECT * FROM messages WHERE conversation_id = ? ORDER BY id", {id})) {
        message.remove(u"conversation_id"_s);
        message[u"steps"] = QJsonDocument::fromJson(message[u"steps"].toString().toUtf8()).array();
        if (const QString figures = message[u"figures"].toString(); !figures.isEmpty())
            message[u"figures"] = QJsonDocument::fromJson(figures.toUtf8()).object();
        messages << message;
    }
    QJsonObject found = shown(*row);
    found[u"messages"] = messages;
    return found;
}

void Store::change(const Db &db, const QString &id, const QVariant &title, const QVariant &mode, const QVariant &research)
{
    db.run("UPDATE conversations SET title = coalesce(?, title), mode = coalesce(?, mode), "
           "research = coalesce(?, research) WHERE id = ?",
           {title, mode, research, id});
}

void Store::move(const Db &db, const QString &id, const QString &space)
{
    db.run("UPDATE conversations SET project_id = ? WHERE id = ?", {space.isEmpty() ? QVariant() : space, id});
}

bool Store::remove(const Db &db, const QString &id)
{
    return db.run("DELETE FROM conversations WHERE id = ?", {id}) > 0;
}

void Store::removeFrom(const Db &db, const QString &chat, qint64 message)
{
    db.run("DELETE FROM messages WHERE conversation_id = ? AND id >= ?", {chat, message});
}

std::optional<qint64> Store::addMessage(const Db &db, const QString &chat, const QString &role, const QString &content,
                                        const QString &reasoning, const QJsonArray &steps, const QJsonObject &figures)
{
    const QString now = stamp();
    Together all(db);
    if (!db.run("UPDATE conversations SET updated_at = ? WHERE id = ?", {now, chat}))
        return std::nullopt;
    db.run("INSERT INTO messages (conversation_id, role, content, reasoning, steps, figures, created_at) "
           "VALUES (?, ?, ?, ?, ?, ?, ?)",
           {chat, role, content, reasoning, QString::fromUtf8(packed(steps)),
            figures.isEmpty() ? QVariant() : QString::fromUtf8(packed(figures)), now});
    const qint64 id = db.lastId();
    all.keep();
    return id;
}

QJsonArray Store::spaces(const Db &db)
{
    return listOf(db.rows("SELECT * FROM projects ORDER BY name COLLATE NOCASE"));
}

std::optional<QJsonObject> Store::space(const Db &db, const QString &id)
{
    return db.row("SELECT * FROM projects WHERE id = ?", {id});
}

QJsonArray Store::files(const Db &db, const QString &space)
{
    return listOf(db.rows("SELECT id, name, size, added_at FROM files WHERE project_id = ? ORDER BY name COLLATE NOCASE", {space}));
}
