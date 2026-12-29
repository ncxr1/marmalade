// SPDX-License-Identifier: AGPL-3.0-or-later
// What memory this computer has free for a model, and what is using it.
#pragma once

#include <QHash>
#include <QList>
#include <QSet>
#include <QString>
#include <optional>

/// In MiB. What isn't known is left empty.
struct Memory {
    std::optional<int> ramFree, ramTotal, gpuFree, gpuTotal;
};

struct Card {
    QString name;
    std::optional<int> load; // percent of the time it was busy
    int used = 0, total = 0; // MiB of its memory
    int free = 0; // less than the rest, as the driver keeps some for itself
    QHash<qint64, int> processes; // MiB of that memory, by process
    bool operator==(const Card &) const = default;
};

namespace Hardware {
/// A reading stays good for a few seconds, unless a fresh one is asked for.
Memory memory(bool fresh = false);
/// Free for use, and in all. In use is the difference, which is what `free` shows.
std::pair<std::optional<int>, std::optional<int>> ram();
/// The NVIDIA cards as they are now, with every program on them, drawing or computing.
QList<Card> cards();
QList<Card> readReport(const QByteArray &xml);
/// These processes and every process they started.
QSet<qint64> family(const QSet<qint64> &roots);
/// MiB of memory these processes hold.
int resident(const QSet<qint64> &processes);
/// The processes taking connections on this port. Only the user's own can be seen.
QSet<qint64> listening(int port);
/// Threads for the engine: the real cores, not the doubled count, and never every one.
int threads();
/// For the checks, which have a pretend computer.
struct Pretend {
    std::optional<Memory> memory;
    std::optional<std::pair<int, int>> ram;
    std::optional<QList<Card>> cards;
};
inline Pretend pretend = {};
}
