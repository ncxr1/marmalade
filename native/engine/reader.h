// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads documents with anydoc (../reader).
#pragma once

#include <QByteArray>
#include <QList>
#include <QString>

struct Document {
    enum Is { Read, Scan, Locked, Damaged, Unknown };
    Is is = Unknown; // unknown: not a kind it reads, so it may be plain text
    QString text = {};
    QList<int> pages = {}; // the ones that are scans
    int count = 0;
};

Document readDocument(const QByteArray &data, const QString &ending);
