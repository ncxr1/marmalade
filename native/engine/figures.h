// SPDX-License-Identifier: AGPL-3.0-or-later
// Checking an answer's figures against what was actually looked up.
//
// A small model sometimes misremembers a number or does arithmetic in its head. After each answer, every amount and
// percentage in it is searched for in the tool results and in what the user wrote. One that isn't there is worked out
// again from the figures around it that are. Any that still can't be traced are named under the answer.
#pragma once

#include <QList>
#include <QStringList>

namespace Figures {
/// An earlier answer and the figures in it that weren't traced.
struct Said {
    QString text;
    QStringList doubted;
};

/// The figures in the answer that can't be traced to the sources, as written. `said` holds the assistant's earlier
/// answers, so a made-up number doesn't become a known one by being repeated.
QStringList unmatched(const QString &answer, const QStringList &sources, const QList<Said> &said = {});
/// How many there are to check.
int count(const QString &answer);
}
