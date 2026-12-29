// SPDX-License-Identifier: AGPL-3.0-or-later
// Looking into the questions of a report side by side.
//
// Whoever writes the report picks the questions. Each one is looked into in a conversation of its own, so what it reads
// doesn't crowd out the rest, and only its findings come back.
#pragma once

#include "agent.h"

struct Researchers {
    QString system; // what each is told
    Tools tools;
    int together = 4; // at work at once

    void operator()(QJsonObject &step, Agent::Turn &turn, const Agent::Tell &tell) const;
};
