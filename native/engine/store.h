// SPDX-License-Identifier: AGPL-3.0-or-later
// Saving and loading chats and spaces, in the shape the screens get them in.
#pragma once

#include <QJsonArray>
#include <QJsonObject>
#include <optional>

#include "db.h"

namespace Store {
inline constexpr QStringView NEW_CHAT = u"New chat";

QJsonObject create(const Db &db, const QString &mode, const QString &place, const QString &space, bool research);
QJsonArray list(const Db &db, const QString &search);
/// A chat, with its messages.
std::optional<QJsonObject> chat(const Db &db, const QString &id);
/// Null leaves something as it is.
void change(const Db &db, const QString &id, const QVariant &title, const QVariant &mode = {}, const QVariant &research = {});
void move(const Db &db, const QString &id, const QString &space); // empty takes it out of the one it is in
bool remove(const Db &db, const QString &id);
/// Drops a message and everything after it.
void removeFrom(const Db &db, const QString &chat, qint64 message);
/// The message's number. Nothing if the chat was deleted in the meantime.
std::optional<qint64> addMessage(const Db &db, const QString &chat, const QString &role, const QString &content,
                                 const QString &reasoning = QStringLiteral(""), const QJsonArray &steps = {}, const QJsonObject &figures = {});

QJsonArray spaces(const Db &db);
std::optional<QJsonObject> space(const Db &db, const QString &id);
QJsonArray files(const Db &db, const QString &space);
}
