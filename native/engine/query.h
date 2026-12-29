// SPDX-License-Identifier: AGPL-3.0-or-later
// The read-only view of the money tables that the model can ask questions of.
#pragma once

#include <QStringList>
#include <QVariant>

struct Table {
    QStringList columns;
    QList<QVariantList> rows;
    bool more = false; // rows were cut
};

/// Runs one SELECT over the money tables. Throws a Problem that tells the model what to change.
Table query(const QString &sql, bool live = false);
