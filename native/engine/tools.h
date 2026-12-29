// SPDX-License-Identifier: AGPL-3.0-or-later
// What the assistant can look up and work out: on the web in any chat, and in Finance also in the user's own accounts.
//
// Every tool answers with text for the model and, where it helps, a table or chart for the screen. Charts are always
// drawn from the looked-up rows, never from numbers the model typed.
#pragma once

#include <functional>

#include "state.h"

struct Result {
    QString text; // for the model
    QJsonValue view = QJsonValue::Null; // for the screen
    QJsonObject args = {}; // what it was given, if it had to be tidied
};

/// What the tools may use right now.
struct Setup {
    Abilities abilities;
    int rows = 40; // how many rows of a table the model gets to read
    int room = 8000; // how many characters of a result it gets to read
    QList<Web::Service> web;
    // The only addresses it may open: what the user wrote and what a search or page showed. One it makes up itself
    // could carry something about the user to somebody else's website.
    QSet<QString> seen;
    QString library; // the key to the finance library
    QString space; // whose files it may read
    Stop stop;
};

struct Tool {
    QString name, description;
    QJsonObject parameters;
    /// Throws a Problem that tells the model what to change.
    std::function<Result(const QJsonObject &, Setup &)> run;
    std::function<QString(const QJsonObject &)> label; // what the user sees while it runs
    QStringList required = {};
    QJsonObject schema() const;
};
using Tools = QList<Tool>;

namespace Toolbox {
/// The tools the current settings allow in a chat. `files` is whether its space has any.
Tools available(const Abilities &abilities, bool finance, bool files);
/// The tools of whoever writes a report, and those of the researchers. The writer only works things out, so that
/// everything else is really researched.
std::pair<Tools, Tools> forResearch(const Tools &tools);
}
