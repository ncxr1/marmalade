// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include <QString>

/// Something that can't be done. What it says is meant for the user.
struct Problem {
    int status;
    QString said;
};

/// Thrown where work ends because the user stopped it.
struct Stopped {};
