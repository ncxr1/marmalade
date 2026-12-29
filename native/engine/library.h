// SPDX-License-Identifier: AGPL-3.0-or-later
// Filings, earnings calls and economic figures from Firecrawl's finance library.
#pragma once

#include <QJsonArray>
#include <QJsonObject>

#include "http.h"

namespace Library {
inline constexpr QStringView HOME = u"https://api.firecrawl.dev";

QString key(); // empty when there is none
/// Throws Web::Trouble if the key doesn't open the library. Costs nothing.
void check(const QString &key);
/// The sources that fit a need, each with its price and what it has to be given.
QList<QJsonObject> find(const QString &key, const QString &need, const Stop &stop);
QString price(const QJsonObject &offer);
/// What a source says, as text, and what it cost. The same question is only paid for once.
std::pair<QString, double> fetch(const QString &key, const QString &provider, const QString &capability, const QJsonObject &options,
                                 const Stop &stop);
}
