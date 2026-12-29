// SPDX-License-Identifier: AGPL-3.0-or-later
#include "valuation.h"

#include <cmath>

#include "problem.h"

namespace {

constexpr int YEARS = 5; // how long the assumptions hold before growth settles

double later(double discount, double longGrowth)
{
    if (discount <= longGrowth)
        throw Problem{422, QStringLiteral("The discount rate has to be higher than the long-run growth.")};
    return discount - longGrowth;
}

} // namespace

double Valuation::fromReturns(double book, double returns, double paidOut, double discount, double longGrowth)
{
    const double spread = later(discount, longGrowth);
    double worth = book;
    for (int year = 1; year <= YEARS; ++year) {
        worth += book * (returns - discount) / std::pow(1 + discount, year);
        book *= 1 + returns * (1 - paidOut);
    }
    return worth + book * (returns - discount) / spread / std::pow(1 + discount, YEARS);
}

double Valuation::fromCash(double cash, double growth, double discount, double longGrowth, double netDebt, double shares)
{
    const double spread = later(discount, longGrowth);
    double worth = 0;
    for (int year = 1; year <= YEARS; ++year) {
        cash *= 1 + growth;
        worth += cash / std::pow(1 + discount, year);
    }
    worth += cash * (1 + longGrowth) / spread / std::pow(1 + discount, YEARS);
    return (worth - netDebt) / shares;
}
