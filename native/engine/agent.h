// SPDX-License-Identifier: AGPL-3.0-or-later
// Answering one message: asking the model, running the tools it calls, and asking again until it has what it needs.
#pragma once

#include <functional>

#include "figures.h"
#include "tools.h"

namespace Agent {
inline constexpr double CHARS_PER_TOKEN = 3.2; // on the low side, because figures take more tokens than words

/// Something for the screen: status, delta, aside, step, part, trimmed, cut_off, figures, done or error.
using Tell = std::function<void(const QString &, const QJsonObject &)>;
using Steps = QList<QJsonObject>;

/// One question and everything needed to answer it.
struct Turn {
    Target target;
    QString system;
    QList<QJsonObject> history; // ends with the user's message
    Tools tools;
    Setup setup;
    int rounds = 0;
    double temperature = 0;
    std::optional<bool> thinking;
    int context = 0;
    bool toolsInText = false;
    QStringList given; // what the user wrote and earlier results
    QList<Figures::Said> said; // its earlier answers
    bool check = true; // whether its figures are checked against what was looked up
    bool isLong = false; // whether it writes a whole report
    bool secondTry = true; // whether an answer with figures from nowhere goes back to it
    /// Looks into the questions of a research step, which it fills in as it goes.
    std::function<void(QJsonObject &, Turn &, const Tell &)> crew = {};

    // Filled in while it runs, so a stopped answer can still be saved.
    QString content = {}, reasoning = {};
    Steps steps = {};
    QJsonObject checked = {};
};

/// Throws a Problem when the model can't answer, and Stopped when the user stops it.
void run(Turn &turn, const Tell &tell);

/// How many characters one lookup may take up.
int resultRoom(int context);
/// A saved message the way the engine expects it, with the lookups it was based on.
QList<QJsonObject> past(const QString &role, const QString &content, const Steps &steps, bool keepSteps);
/// What was looked up. Findings aren't, as a model wrote those.
QStringList results(const Steps &steps);
/// What research brought back, each with the figures in it that couldn't be traced.
QList<Figures::Said> findings(const Steps &steps);

// For the checks.
std::pair<QList<QJsonObject>, bool> fit(const QList<QJsonObject> &messages, int room);
std::optional<QString> unstuck(const QString &text);
const Tool *findTool(const QString &name, const Tools &tools);
}
