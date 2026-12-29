// SPDX-License-Identifier: AGPL-3.0-or-later
// Messages and the answers to them.
#pragma once

#include "agent.h"
#include "given.h"

namespace Chat {
/// Keeps a new message, or an earlier one written differently, dropping what came after.
void take(const QString &chat, const Given &given);
/// Makes room for another answer to the last question.
void again(const QString &chat);
/// Answers the last message and saves that. Whatever was written when it is stopped is kept.
void reply(const QString &chat, const Stop &stop, const Agent::Tell &tell);
}
