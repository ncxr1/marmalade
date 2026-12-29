// SPDX-License-Identifier: AGPL-3.0-or-later
// What still needs Python: Yahoo Finance's figures and the sealed box for programs the model writes. It is started the
// first time something needs it, and ends when nothing has for a while (backend/marmalade/helper.py).
#pragma once

#include <QJsonArray>
#include <QJsonValue>
#include <functional>

#include "http.h"

namespace Helper {
/// Has it do one thing. Throws a Problem with what went wrong.
QJsonValue ask(const QString &what, const QJsonArray &given, const Stop &stop = {});
/// Whether it can be there at all.
bool available();
/// Ends it after five minutes without work.
void rest();
void end();
/// For the checks, which have a pretend Yahoo.
inline std::function<QJsonValue(const QString &, const QJsonArray &)> instead = {};
}
