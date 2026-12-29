// SPDX-License-Identifier: AGPL-3.0-or-later
// Whether a market has been open, from Time Regulator.
//
// Prices only move while their market does, so this decides when they are fetched again. What is sent is an exchange's
// code and the time of the last fetch, and nothing about the user.
#pragma once

#include <QString>
#include <optional>

namespace Hours {
inline constexpr int EVERY = 5 * 60; // seconds: how often at most, while a market is open
/// Whether a price fetched then is worth fetching again.
bool due(const QString &zone, const QString &kind, const QString &fetchedAt);
/// Whether the market in this time zone is open now. Nothing if there is no saying.
std::optional<bool> isOpen(const QString &zone);
}
