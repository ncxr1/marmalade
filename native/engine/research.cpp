// SPDX-License-Identifier: AGPL-3.0-or-later
#include "research.h"

#include <QMutex>
#include <thread>
#include <vector>

using namespace Qt::StringLiterals;

namespace {

constexpr int ROUNDS = 8; // how many times each researcher may look things up
constexpr double SHARE = 0.3; // of the conversation that the findings of one round of research may fill
constexpr int MOST_WORDS = 700;
constexpr int CHARS_PER_WORD = 9; // with the links

QString briefOf(const Agent::Turn &turn, const QStringList &questions, qsizetype number, int words)
{
    QString asked, others;
    for (const QJsonObject &message : turn.history)
        if (message[u"role"] == u"user"_s)
            asked = message[u"content"].toString();
    for (qsizetype at = 0; at < questions.size(); ++at)
        if (at != number)
            others += u"\n- "_s + questions[at];
    QStringList parts{u"The report is for this request:\n"_s + asked.left(4000), u"Your question:\n"_s + questions[number]};
    if (!others.isEmpty())
        parts << u"Others look into these, so leave them alone:"_s + others;
    parts << u"Give your findings in at most %1 words."_s.arg(words);
    return parts.join(u"\n\n");
}

/// The findings so far, for whoever writes the report.
QString together(const QList<QJsonObject> &parts)
{
    QStringList out, charts;
    for (const QJsonObject &part : parts) {
        for (const QJsonValue &step : part[u"steps"].toArray())
            if (const QString title = u"[chart: %1]"_s.arg(step[u"view"][u"title"].toString());
                step[u"view"][u"type"] == u"chart"_s && !charts.contains(title))
                charts << title;
        if (part[u"ok"].isNull())
            continue;
        out << u"## "_s + part[u"label"].toString() + u'\n' + part[u"result"].toString();
        if (const QStringList missing = part[u"missing"].toVariant().toStringList(); !missing.isEmpty())
            out << u"These figures couldn't be traced, so leave out: %1."_s.arg(missing.join(u", "));
    }
    if (!charts.isEmpty())
        out << u"Charts that were made: "_s + charts.join(u' ');
    return out.join(u"\n\n");
}

QJsonArray packed(const QList<QJsonObject> &all)
{
    QJsonArray list;
    for (const QJsonObject &one : all)
        list << one;
    return list;
}

} // namespace

void Researchers::operator()(QJsonObject &step, Agent::Turn &turn, const Agent::Tell &tell) const
{
    const QStringList questions = step[u"args"][u"questions"].toVariant().toStringList();
    const int room = int(int(turn.context * SHARE * Agent::CHARS_PER_TOKEN) / questions.size()), words = qMin(MOST_WORDS, room / CHARS_PER_WORD);
    QList<QJsonObject> parts;
    for (const QString &question : questions)
        parts << QJsonObject{{u"label"_s, question}, {u"ok"_s, QJsonValue::Null}, {u"result"_s, u""_s}, {u"missing"_s, QJsonArray()}, {u"steps"_s, QJsonArray()}};
    step[u"ok"] = QJsonValue::Null;
    step[u"parts"] = packed(parts);
    tell(u"step"_s, step);
    tell(u"status"_s, {{u"text"_s, u"Researching"_s}});

    QMutex mutex; // for everything below, and for the turn and the screen
    qsizetype next = 0;
    QList<Problem> problems;
    std::exception_ptr ended;
    const QString id = step[u"id"].toString();
    const Agent::Turn base = turn; // the turn itself changes on the way

    const auto lookInto = [&](qsizetype number) {
        Agent::Turn own;
        {
            const QMutexLocker locker(&mutex);
            const QString brief = briefOf(base, questions, number, words);
            own = {.target = base.target,
                   .system = system,
                   .history = {QJsonObject{{u"role"_s, u"user"_s}, {u"content"_s, brief}}},
                   .tools = tools,
                   .setup = turn.setup,
                   .rounds = ROUNDS,
                   .temperature = base.temperature,
                   .thinking = base.thinking,
                   .context = turn.context,
                   .toolsInText = base.toolsInText,
                   .given = {brief},
                   .secondTry = false}; // the one who writes hears which figures to leave out
        }
        const auto tellPart = [&](QJsonObject change) {
            change[u"id"] = id;
            change[u"part"] = number;
            tell(u"part"_s, change);
        };
        QString trouble;
        const auto keep = [&](bool finished) {
            const QMutexLocker locker(&mutex);
            QJsonObject &part = parts[number];
            part[u"steps"] = packed(own.steps);
            if (!finished)
                return;
            const QString found = own.content.trimmed();
            part[u"ok"] = !found.isEmpty();
            part[u"result"] = found.isEmpty() ? u"This wasn't answered. %1"_s.arg(trouble).trimmed() : found.left(room * 5 / 4);
            part[u"missing"] = own.checked[u"missing"].toArray();
            turn.setup.seen.unite(own.setup.seen);
            turn.context = qMin(turn.context, own.context);
            tellPart({{u"ok"_s, part[u"ok"]}, {u"result"_s, part[u"result"]}, {u"missing"_s, part[u"missing"]}});
        };
        try {
            Agent::run(own, [&](const QString &kind, const QJsonObject &data) {
                const QMutexLocker locker(&mutex);
                if (kind == u"step")
                    tellPart({{u"step"_s, data}});
            });
        } catch (const Problem &problem) {
            const QMutexLocker locker(&mutex);
            problems << problem;
            trouble = problem.said;
        } catch (...) {
            keep(false);
            throw;
        }
        keep(true);
    };
    const auto work = [&] {
        while (true) {
            qsizetype number;
            {
                const QMutexLocker locker(&mutex);
                if (ended || next == questions.size())
                    return;
                number = next++;
            }
            try {
                lookInto(number);
            } catch (...) {
                const QMutexLocker locker(&mutex);
                ended = std::current_exception();
            }
        }
    };
    std::vector<std::thread> workers;
    for (qsizetype at = 1; at < qMin(qsizetype(together), questions.size()); ++at)
        workers.emplace_back(work);
    work();
    for (std::thread &worker : workers)
        worker.join();

    // Filled in either way, so a stopped answer keeps what was found.
    step[u"parts"] = packed(parts);
    step[u"result"] = ::together(parts);
    if (ended)
        std::rethrow_exception(ended);
    if (problems.size() == parts.size())
        throw problems.first();
    step[u"ok"] = true;
    QJsonObject done = step;
    done.remove(u"parts"_s);
    tell(u"step"_s, done);
    tell(u"status"_s, {{u"text"_s, u"Going through the findings"_s}});
}
