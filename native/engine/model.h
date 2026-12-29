// SPDX-License-Identifier: AGPL-3.0-or-later
// Talking to whatever runs the model, through the OpenAI-compatible API that engines and online services share. What differs
// between them is settled in wire.cpp.
#pragma once

#include <functional>

#include "http.h"
#include "wire.h"

/// One model an engine has. What it doesn't say is left empty.
struct Offer {
    QString id, name;
    std::optional<int> context;
    std::optional<bool> tools, thinking;
    bool operator==(const Offer &) const = default;
    QJsonObject json() const;
};

/// What the engine that is answering right now says about itself.
struct EngineInfo {
    bool online = false;
    QString model;
    std::optional<int> context;
    std::optional<bool> tools, thinking;
    QString modelId; // the engine's own name for the model
    QList<Offer> offers;
    QString problem; // why it isn't online
    bool operator==(const EngineInfo &) const = default;
};

namespace Model {
/// Has the model answer. Gives every bit of it to `heard`, until that says it was enough. If the model turns the request
/// down, it is asked again in a way it takes, and that way is remembered.
void stream(const Request &request, const Stop &stop, const std::function<bool(const Delta &)> &heard);
/// Remembers that a model follows no more than this.
void learnLength(const Target &target, int length);
/// Whether the engine answers, which model it uses and what that model can do.
///
/// The screen asks every few seconds. That is fine for an engine on this device, but an online service only gets the
/// question once in a while. Nobody waits for it: what it said last holds until the new answer is in.
EngineInfo info(const Target &target);
QList<Offer> parseModels(const QJsonValue &data);
}
