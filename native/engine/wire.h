// SPDX-License-Identifier: AGPL-3.0-or-later
// How a question is written for a model, and how its answer is read.
//
// Models and the services that run them differ in small ways: which options they take, how they show their thoughts, how
// they ask for a lookup. All of that is settled here, from what a model says and does and never from its name, so the
// rest of Marmalade deals with one kind of model.
#pragma once

#include <QHash>
#include <QJsonArray>
#include <QJsonObject>
#include <QList>
#include <QSet>
#include <QString>
#include <optional>

#include "problem.h"

/// The conversation is longer than the model can take.
struct TooLong : Problem {
    explicit TooLong(std::optional<int> most);
    std::optional<int> limit; // in tokens, if the engine said
};

/// A piece of a tool call. The engine sends the arguments bit by bit.
struct ToolPart {
    int index = -1; // -1: the engine didn't say
    QString id, name, arguments;
    QJsonObject extra; // what the engine wants back with it
};

struct Delta {
    QString content, reasoning;
    QList<ToolPart> tools;
    bool cutOff = false; // the reply hit the length limit
    bool thought = false; // all it said until now was thinking, not the answer
    QString source; // the field the reasoning came in
};

/// Which engine to talk to.
struct Target {
    QString url;
    QString model; // by the engine's own name for it
    QString key;
    bool operator==(const Target &) const = default;
    QHash<QByteArray, QByteArray> headers() const;
};

/// One question to the engine.
struct Request {
    Target target;
    QList<QJsonObject> messages;
    double temperature = 0.3;
    std::optional<bool> thinking; // nothing: the model has no such choice
    int maxTokens = 4096;
    QList<QJsonObject> tools;
    bool mayCall = true; // false: the tools are only there for the earlier calls to make sense
    bool toolsInText = false; // the model says it has no way of its own to call tools
};

inline const QStringList THOUGHT_FIELDS{QStringLiteral("reasoning_content"), QStringLiteral("reasoning")};

/// How a model takes its questions. It starts with everything, and `adapt` takes away what the model turned down.
struct Manner {
    enum Form { Native, Text, Plain }; // with tool calls, with calls and results as text, also without a system message
    QSet<QString> without; // options it doesn't take
    QString limit = QStringLiteral("max_tokens"); // or max_completion_tokens
    int effort = 0; // which of the efforts it takes
    QString thoughts = QStringLiteral("own"); // which come back to it with its lookups: own, all or none
    Form form = Native;
};

namespace Wire {
QJsonObject write(const Request &request, const Manner &manner);
bool isTooLong(const QString &said);
/// The conversation length named in a refusal.
std::optional<int> statedLimit(const QString &said);
/// How to ask instead after a refusal, or nothing if asking differently won't help. Every step takes something away, so
/// this always comes to an end.
std::optional<Manner> adapt(const Manner &manner, const QJsonObject &sent, int status, const QString &said);
/// The message inside an error answer, whichever way it is packed.
QString serviceSays(const QString &body);
/// What one streamed `data:` payload adds, if anything.
std::optional<Delta> parseChunk(const QByteArray &data);
/// The tool calls in what a model wrote, in any of the ways models write them.
QList<ToolPart> writtenCalls(const QString &text, const QSet<QString> &names);
}

/// Sorts what a model streams into thoughts, answer and calls. Text that could still turn out to be the start of a mark
/// is held back until it is clear.
class Reader {
public:
    explicit Reader(const QSet<QString> &names) : m_names(names) {}
    QList<Delta> read(const Delta &delta);
    QList<Delta> end();

private:
    enum State { Start, Thinking, Answer, Calling };
    ToolPart placed(ToolPart part);
    void sort(QList<Delta> &out);
    void start();
    void thinking(QList<Delta> &out);
    void answer(QList<Delta> &out);
    QSet<QString> m_names; // the tools it was offered
    QString m_rest, m_close;
    State m_state = Start;
    bool m_hasThought = false;
    QStringList m_slots; // the ids of the calls so far
    QHash<int, int> m_slotOf; // by the engine's own index
};
