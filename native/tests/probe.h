// SPDX-License-Identifier: AGPL-3.0-or-later
// Lets the checks reach single pieces of the engine.
#pragma once

#include <QByteArray>
#include <QString>

/// Calls a piece with a JSON list of what it takes. Gives {"value": …} or {"error": …}.
QByteArray probe(const QString &name, const QByteArray &given);
