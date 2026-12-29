// SPDX-License-Identifier: AGPL-3.0-or-later
// Finding, starting and stopping the local engine, llama.cpp.
//
// Marmalade only ever stops an engine that it started itself. Only one runs at a time: starting a new one waits for the
// old one to exit first.
#pragma once

#include <QProcess>
#include <functional>

#include "http.h"
#include "plan.h"

namespace Llama {
QString modelsDir();
/// Shows that folder in the computer's own file manager.
void openModelsDir();
QList<LocalModel> models();
/// The model that is set, or the only one there is.
std::optional<LocalModel> chosen(const Settings &settings);
/// Which kind of llama.cpp is installed: CUDA, Vulkan, or nothing.
QString build();

/// Starts it with the chosen model as planned from the settings, in place of the one Marmalade started before.
Plan start(const QString &file = {});
/// Waits until it has exited.
void stop();
/// Waits for a model that is loading.
void waitUntilReady(const Stop &stop);
/// Whether one that Marmalade started is running.
bool managed();
/// Notes that it is in use, for stopping it when idle.
void touch();
/// Stops one that nothing used for this many minutes, to give its memory back.
bool stopIfIdle(int minutes);

/// If it has exited by itself, the last lines of its log.
QString exitProblem();
/// Why it no longer matches the settings, or nothing if it does.
QString restartReason(const Settings &settings);
/// The processes of the engine on this computer, whoever started it.
QSet<qint64> processes(const Settings &settings);
/// Free memory as it would be with it stopped, since starting a model stops the old one first.
Memory memory();
/// Addresses of engines that are installed here and that the user starts themself.
QStringList others();
/// Where it listens.
QString address();
/// The one Marmalade started.
struct Running {
    QString model;
    Plan plan;
    qint64 process;
};
std::optional<Running> running();
/// Opens a folder with a program of the computer. The checks replace it.
inline std::function<bool(const QString &, const QStringList &)> open = [](const QString &program, const QStringList &given) {
    return QProcess::startDetached(program, given);
};
}
