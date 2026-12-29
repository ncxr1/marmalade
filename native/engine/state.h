// SPDX-License-Identifier: AGPL-3.0-or-later
// Where everything stands right now: the settings, the engine, and what they come to.
#pragma once

#include "db.h"
#include "model.h"
#include "plan.h"
#include "settings.h"
#include "websearch.h"

/// What is really on, after every setting it depends on is taken into account.
struct Abilities {
    bool thinking = false;
    bool tools = true; // the model has its own way to call tools. If not, it is told to write them out
    bool marketData = false;
    bool codeTool = false; // it can run programs it writes
    bool autoSync = false;
    int context = 0;
    bool web = false; // the web can be searched
    bool library = false; // filings, transcripts and economic figures, with the user's own key
    QJsonObject json() const;
};

struct Now {
    Settings settings;
    EngineInfo engine;
    Target target;
    Abilities abilities;
    QList<Web::Service> web; // what the web is searched with, best first
    QString library; // the key to the finance library
    Situation situation;
};

namespace State {
/// The engine the settings point at, with the key saved for it.
Target target(const Settings &settings);
Now now();
/// Who runs the model, when that isn't this device. Empty when it is.
QString away(const Settings &settings);
/// Everything the settings screen shows: the choices and what they come to.
QJsonObject everything();
/// Asked for every few seconds, so it leaves out anything slow.
QJsonObject engine();
/// What is in use right now. Asked for every few seconds while it is on screen.
QJsonObject hardware();
/// What the settings allow with this model and the engine that runs it.
Abilities abilities(const Now &now);
/// Whether Marmalade should start or restart its engine before the next answer.
bool needsStart(const Settings &settings, bool online);
/// Keeps a key for a search or data service, once it has been seen to work.
void saveKey(const QString &service, const QString &key);
void removeKey(const QString &service);
}
