// SPDX-License-Identifier: AGPL-3.0-or-later
// Reading what a model can do from its own file, so settings can follow the model.
#pragma once

#include <QString>
#include <optional>

struct ModelFacts {
    std::optional<qint64> context; // the longest context it was trained for
    std::optional<qint64> layers;
    std::optional<qint64> bytesPerToken; // memory each token of context takes
    bool tools = false, thinking = false;
};

/// What the model file says about itself, or nothing if it can't be read.
std::optional<ModelFacts> modelFacts(const QString &path);
