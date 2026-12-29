// SPDX-License-Identifier: AGPL-3.0-or-later
// The SimpleFIN client (https://www.simplefin.org/protocol.html): read-only bank data.
//
// A setup token is traded once for an access address that carries its own credentials. That address is a secret: it is
// kept with the keys and never appears in an error or an answer.
#pragma once

#include <QDate>
#include <QJsonObject>
#include <QList>
#include <optional>

#include "http.h"
#include "problem.h"

namespace SimpleFin {
inline constexpr int OVERLAP = 7; // days; banks post late, so each sync looks back over the last ones
inline constexpr int DAILY_REQUESTS = 20; // SimpleFIN expects 24 or fewer

/// Something went wrong. What it says is meant for the user and holds no secrets.
struct Trouble : Problem {
    explicit Trouble(const QString &said) : Problem{409, said} {}
};

struct Transaction {
    QString id, date;
    double amount;
    QString description;
    bool pending;
};

struct Holding {
    QString symbol, name;
    double shares;
    std::optional<double> value, costPerShare;
};

struct Account {
    QString id, institution, name, currency;
    double balance;
    std::optional<double> available;
    QString balanceDate;
    QList<Transaction> transactions;
    QList<Holding> holdings;
};

struct Answer {
    QList<Account> accounts;
    QStringList notices;
};

bool isCash(const QString &symbol, const QString &name);
/// The address inside a setup token.
QString claimUrl(const QString &token);
/// Trades a setup token for the access address. A token works once.
QString claim(const QString &token);
/// Turns an answer, in version 1 or 2 of the protocol, into accounts and notices.
Answer read(const QJsonObject &body, const QDate &today);
/// Everything since a day, or as far back as the bank goes the first time, and how many requests it took.
std::pair<Answer, int> fetch(const QString &access, const QDate &since, const QDate &today, const Stop &stop = {});
}
