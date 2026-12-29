// SPDX-License-Identifier: AGPL-3.0-or-later
// What the settings come to on this computer, with this model.
//
// Settings depend on each other: how much conversation fits depends on the model, on which chip it runs and on how much
// memory is free. This is the one place that is worked out. The engine is started from the plan, chat reads it, and the
// settings screen shows it, so all three always agree.
#pragma once

#include <QJsonArray>

#include "gguf.h"
#include "hardware.h"
#include "settings.h"

inline constexpr int FINANCE_CONTEXT = 8192; // what the finance tools and their results need at least

struct LocalModel {
    QString file, name;
    qint64 size = 0; // bytes
    std::optional<ModelFacts> facts;
};

/// How a model would be started.
struct Plan {
    bool fits = false;
    QString device; // gpu, split or cpu
    int layers = 0; // on the graphics card
    int context = 0;
    int needed = 0; // MiB
    QString summary, problem;
    QJsonObject json() const;
};
Plan planFor(const LocalModel &model, const Settings &settings, const Memory &memory);

/// Everything outside the settings file that the settings depend on.
struct Situation {
    std::optional<LocalModel> model;
    std::optional<Plan> plan;
    bool bank = false; // whether one is connected
    bool holdings = false; // whether there are any
    bool box = false; // whether the model's programs can be run
};
/// Where one setting changes what another does, and a change that would settle it.
QJsonArray notesOn(const Settings &settings, const Situation &situation);
