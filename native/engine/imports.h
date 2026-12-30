// SPDX-License-Identifier: AGPL-3.0-or-later
// Bringing in a file from a bank: first what is in it, then saving what isn't here yet.
#pragma once

#include <QByteArray>
#include <QJsonObject>

#include "db.h"
#include "given.h"

namespace Imports {
/// Reads a file and remembers it until the next one. Gives what is in it and where each account would go.
QJsonObject open(const Db &db, const QString &name, const QByteArray &data);
/// The same for the open file, with other columns.
QJsonObject look(const Db &db, const QString &id, const Given &given);
/// Saves the open file into the accounts that were chosen.
QJsonObject save(const Db &db, const QString &id, const Given &given);
}
