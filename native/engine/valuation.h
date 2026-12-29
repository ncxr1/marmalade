// SPDX-License-Identifier: AGPL-3.0-or-later
// What a share may be worth, from assumptions somebody has to make. Rates are fractions.
#pragma once

namespace Valuation {
/// For banks and insurers, whose cash flow says little: today's book value a share plus every later year's profit above
/// what shareholders require.
double fromReturns(double book, double returns, double paidOut, double discount, double longGrowth);
/// For other companies: all later free cash flow in today's money, less net debt, a share.
double fromCash(double cash, double growth, double discount, double longGrowth, double netDebt, double shares);
}
