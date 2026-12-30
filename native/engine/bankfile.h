// SPDX-License-Identifier: AGPL-3.0-or-later
// Reads the files that banks and brokerages let people download: OFX, QFX and CSV.
#pragma once

#include <QByteArray>
#include <QJsonObject>
#include <QStringList>
#include <optional>

#include "simplefin.h"

namespace BankFile {

/// One account in a file, and what the file says about it.
struct Found {
    QString source; // the same for every file of this account, without giving away its number
    QString kind;   // as in accounts, or empty when the file doesn't say
    bool balanced = false; // whether it has a balance
    SimpleFin::Account account;
};

/// The rows of a CSV file.
struct Sheet {
    QStringList head;
    QList<QStringList> rows;
};

/// Which column of a CSV file is what, or -1. Money is in one column, in two (out and in), or in one with another
/// column that says which way it went.
struct Columns {
    int date = -1, text = -1, amount = -1, out = -1, in = -1, mark = -1, balance = -1;
    bool flipped = false;  // money out is written as a plain number
    bool dayFirst = false; // 3/4 is April 3
    bool unsure = false;   // no date in the file tells which of the two it is
    bool complete() const { return date >= 0 && (amount >= 0 || out >= 0 || in >= 0); }
    QJsonObject json() const;
    static Columns from(const QJsonObject &given, int count);
};

/// The text of a file, or nothing when it isn't text.
std::optional<QString> textOf(const QByteArray &data);
bool isOfx(const QString &text);
QList<Found> readOfx(const QString &text);
Sheet readSheet(const QString &text);
Columns guess(const Sheet &sheet);
/// The transactions in a sheet, and how many rows had no date or amount.
std::pair<Found, int> readRows(const Sheet &sheet, const Columns &columns);

std::optional<QDate> dateIn(const QString &text, bool dayFirst);
/// An amount however it is written, such as "$1,234.50", "(12.00)" or "1.234,50-".
std::optional<double> amountIn(const QString &text, bool commaDecimals = false);
}
