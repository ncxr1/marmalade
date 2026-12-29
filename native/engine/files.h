// SPDX-License-Identifier: AGPL-3.0-or-later
// A space's files. They are read on this device and only their text is kept.
#pragma once

#include <QByteArray>
#include <QList>
#include <optional>

#include "db.h"

namespace Files {
inline constexpr int PASSAGE = 700; // characters in what a search shows of a file

struct Passage {
    QString file;
    qsizetype start; // where it begins in the file's text
    QString text;
};

/// A file's own name, without folders or anything that can't be written on a line.
QString tidy(const QString &name);
/// What a file says. Never sent anywhere: a scan needs a service to read it, so it's refused.
QString read(const QString &name, const QByteArray &data);
/// Keeps a file's text. A file with the same name takes the place of the older one.
QJsonObject add(const Db &db, const QString &space, const QString &name, qint64 size, const QString &text);
std::optional<QString> textOf(const Db &db, const QString &space, const QString &name);
/// The pieces of a space's files that fit the words, best first. A word that few pieces have says more than one that
/// most of them have.
QList<Passage> search(const Db &db, const QString &space, const QString &words);
}
