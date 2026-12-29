// SPDX-License-Identifier: AGPL-3.0-or-later
// Marmalade's engine: everything behind the screens. The screens ask it for things by a method and a path.
#pragma once

#include <QByteArray>
#include <QHash>
#include <QJsonObject>
#include <QUrlQuery>
#include <functional>

#include "alerts.h"
#include "http.h"

struct Ask {
    QString method;
    QString path; // without what comes after a question mark
    QUrlQuery query = {};
    QByteArray body = {};
    QHash<QByteArray, QByteArray> headers = {}; // by their name in lower case
};

struct Reply {
    int status = 200;
    QByteArray body = {}; // JSON
};

namespace Engine {
inline constexpr qint64 LARGEST_FILE = 100 * 1024 * 1024; // a file is held in memory while it is read

/// Whether it answers this. Can be asked from any thread, like the answer.
bool knows(const QString &method, const QString &path);
Reply answer(const Ask &ask);

/// The chat that gets a new answer from this, which `write` gives once the ask went well. Empty for anything else.
QString chatToAnswer(const QString &method, const QString &path);
/// Writes that answer, telling the screen as it goes. Takes as long as the model does.
void write(const QString &chat, const Stop &stop, const std::function<void(const QString &, const QJsonObject &)> &tell);

/// What happens by itself, such as the daily sync. At the end the programs Marmalade started are ended too.
void begin();
void end();
/// The same without the app being open: syncs if a day has passed, and gives what the user should know.
QList<Alert> check();

/// For the checks of the screens, which have a pretend engine.
struct Pretend {
    std::function<Reply(const Ask &)> answer;
    std::function<void(const Stop &, const std::function<void(const QString &, const QJsonObject &)> &)> write;
};
inline Pretend pretend = {};
}
