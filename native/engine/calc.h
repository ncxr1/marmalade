// SPDX-License-Identifier: AGPL-3.0-or-later
// A calculator the model can use, so arithmetic is done by code and not by the model.
#pragma once

#include <QString>

/// Works out one expression. Throws a Problem that says why when it can't.
double calculate(const QString &expression);
