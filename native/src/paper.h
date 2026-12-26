// SPDX-License-Identifier: AGPL-3.0-or-later
// Saves an answer as a PDF with Marmalade's name on every page.
#pragma once

#include <QDate>
#include <QList>
#include <QString>
#include <QStringList>

#include "chart.h"

struct Paper {
    QString title; // used if the answer has none of its own
    QString content;
    QDate date;
    QList<Chart> charts;
    QStringList figures; // the answer's own, which weren't in anything it looked up

    /// Returns what went wrong, or nothing.
    QString save(const QString &path) const;
};
