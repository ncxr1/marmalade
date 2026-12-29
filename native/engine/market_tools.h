// SPDX-License-Identifier: AGPL-3.0-or-later
// The assistant's tools for prices, companies and the user's own investments, and the one that runs a program.
#pragma once

#include "tools.h"

namespace MarketTools {
Result portfolio(const QJsonObject &args, Setup &setup);
const Tool &program();
const Tools &all();
}
