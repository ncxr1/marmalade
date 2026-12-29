// SPDX-License-Identifier: AGPL-3.0-or-later
#include "reader.h"

#include <QStringList>

extern "C" {
struct Found { // as in reader/src/lib.rs
    int is;
    quint8 *data;
    size_t size, count;
};
Found marmalade_read(const quint8 *data, size_t size, const quint8 *ending, size_t endingSize);
void marmalade_done(Found found);
}

Document readDocument(const QByteArray &data, const QString &ending)
{
    // An empty one still needs an address to point at.
    static const quint8 nothing = 0;
    const auto start = [](const QByteArray &bytes) { return bytes.isEmpty() ? &nothing : reinterpret_cast<const quint8 *>(bytes.constData()); };
    const QByteArray last = ending.toLower().toUtf8();
    const Found found = marmalade_read(start(data), size_t(data.size()), start(last), size_t(last.size()));
    Document document{Document::Is(found.is), QString::fromUtf8(reinterpret_cast<const char *>(found.data), qsizetype(found.size)), {}, int(found.count)};
    marmalade_done(found);
    if (document.is == Document::Scan)
        for (const QString &page : document.text.split(u',', Qt::SkipEmptyParts))
            document.pages << page.toInt();
    return document;
}
