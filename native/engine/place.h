// SPDX-License-Identifier: AGPL-3.0-or-later
// Where Marmalade keeps things, and what kind of device this is.
#pragma once

#include <QDir>
#include <QJsonValue>
#include <QString>

#ifdef Q_OS_ANDROID
inline constexpr bool PHONE = true; // which leaves out the portfolio, prices and local models
#else
inline constexpr bool PHONE = false;
#endif

/// The data folder. MARMALADE_DATA_DIR puts it somewhere else.
QDir dataDir();
/// Replaces a file in one step, readable only by this user.
bool writePrivate(const QString &path, const QByteArray &data);
/// The time, the way it is kept with chats and files.
QString stamp();
QString stampSeconds();
QString newId();
/// JSON as short as it gets.
QString compact(const QJsonValue &value);
/// Whatever JSON the text holds, or undefined.
QJsonValue readJson(const QString &text);
/// Whether there is something in it, the way services and models leave things out.
bool filled(const QJsonValue &value);
/// Text as it is, and anything else written out. Empty when there is nothing in it.
QString textOf(const QJsonValue &value);
