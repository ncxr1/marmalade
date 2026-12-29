// SPDX-License-Identifier: AGPL-3.0-or-later
// Turning a bank's description into a merchant and a category, by rules on this device.
#pragma once

#include <QStringList>

namespace Categories {
inline const QString INCOME = QStringLiteral("Income"), TRANSFER = QStringLiteral("Transfers"), OTHER = QStringLiteral("Other");
const QStringList &all();
/// What is neither spending nor money lost.
inline const QStringList NOT_SPENDING{INCOME, QStringLiteral("Investments"), TRANSFER};
inline constexpr const char *NOT_SPENDING_SQL = "'Income', 'Investments', 'Transfers'";

/// A stable, readable merchant name: 'SQ *BLUE BOTTLE 0412 OAKLAND CA' is 'Blue Bottle'.
QString merchantOf(const QString &description);
/// A first guess at the category. Rules the user makes come before this.
QString guess(const QString &description, double amount, const QString &accountKind);
}
