// SPDX-License-Identifier: AGPL-3.0-or-later
// Runs a Python program the model wrote, sealed off from the computer (backend/marmalade/sandbox.py).
#pragma once

#include "http.h"

namespace Box {
struct Ran {
    QString output; // trimmed to what a model should read
    bool ok = false;
};
/// Without its sealed Python nothing runs: there is no way around the box.
bool available();
Ran run(const QString &code, const Stop &stop = {});
}
