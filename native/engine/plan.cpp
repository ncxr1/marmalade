// SPDX-License-Identifier: AGPL-3.0-or-later
#include "plan.h"

#include <cmath>

#include "place.h"

using namespace Qt::StringLiterals;

namespace {

constexpr double MIB = 1024 * 1024;
constexpr int STEPS[] = {4096, 8192, 16384, 32768, 65536, 131072};
constexpr int AUTO_MOST = 32768; // past this a laptop spends minutes reading the conversation back
constexpr int SMALLEST = 4096;
constexpr int OVERHEAD = 500; // MiB the engine needs beyond the model and the conversation
constexpr int LEAVE_RAM = 1500; // MiB kept free so the rest of the computer stays usable
constexpr qint64 USUAL_BYTES = 200'000; // for each token, when the model file doesn't say

QString sizeLabel(qint64 tokens)
{
    return tokens >= 1024 ? QString::number(tokens / 1024) + u'K' : QString::number(tokens);
}

QString gb(double mib)
{
    return QString::number(mib / 1024, 'f', 1) + u" GB"_s;
}

} // namespace

QJsonObject Plan::json() const
{
    return {{u"fits"_s, fits},     {u"device"_s, device},   {u"gpu_layers"_s, layers},
            {u"context"_s, context}, {u"needed"_s, needed}, {u"summary"_s, summary},
            {u"problem"_s, problem.isEmpty() ? QJsonValue(QJsonValue::Null) : QJsonValue(problem)}};
}

Plan planFor(const LocalModel &model, const Settings &settings, const Memory &memory)
{
    const ModelFacts facts = model.facts.value_or(ModelFacts());
    const double weights = double(model.size) / MIB, each = double(facts.bytesPerToken.value_or(USUAL_BYTES)) / MIB;
    const int longest = int(facts.context.value_or(STEPS[5])), layers = int(facts.layers.value_or(0));
    const int chosen = settings.number(u"context"); // 0 is as long as fits
    const QString device = settings.text(u"device");
    const auto needed = [&](int context) { return int(std::nearbyint(weights + context * each + OVERHEAD)); };
    // The longest conversation that fits, up to the one that was asked for. 0 when none does.
    const auto largest = [&](double room) {
        if (chosen) {
            const int wanted = qMin(chosen, longest);
            return needed(wanted) <= room ? wanted : 0;
        }
        int best = longest < SMALLEST && needed(longest) <= room ? longest : 0;
        for (const int step : STEPS)
            if (step <= qMin(longest, AUTO_MOST) && needed(step) <= room)
                best = step;
        return best;
    };
    const double card = memory.gpuFree.value_or(0), ram = memory.ramFree ? *memory.ramFree - LEAVE_RAM : 1 << 30;
    const int asked = chosen ? qMin(chosen, longest) : SMALLEST;

    if (device != u"cpu" && memory.gpuTotal.value_or(0)) {
        if (const int context = largest(card))
            return {true, u"gpu"_s, 999, context, needed(context),
                    u"Runs on the graphics card with a %1 conversation, using about %2."_s.arg(sizeLabel(context), gb(needed(context)))};
        // Part on the card, the rest in memory.
        if (const int context = largest(card + ram); context && layers && device == u"auto") {
            const int count = int(qMax(0.0, card - OVERHEAD) / ((weights + context * each) / layers));
            if (count >= qMax(1, layers / 8))
                return {true, u"split"_s, count, context, needed(context),
                        u"Too big for the graphics card alone, so %1 of %2 layers run there and the rest on the CPU, with a %3 conversation."_s
                            .arg(count).arg(layers).arg(sizeLabel(context))};
        }
        if (device == u"gpu")
            return {false, u"gpu"_s, 0, asked, needed(asked), u"Does not fit on the graphics card right now."_s,
                    u"%1 needs about %2 and the graphics card has %3 free. Set it to run automatically, or choose a smaller model."_s.arg(
                        model.name, gb(needed(asked)), gb(card))};
    }
    if (const int context = largest(ram))
        return {true, u"cpu"_s, 0, context, needed(context),
                u"Runs on the CPU with a %1 conversation, using about %2 of memory."_s.arg(sizeLabel(context), gb(needed(context)))};
    const bool shorter = chosen && needed(SMALLEST) <= ram;
    return {false, u"cpu"_s, 0, asked, needed(asked), u"Does not fit in memory right now."_s,
            u"%1 with a %2 conversation needs about %3 and %4 can be used. "_s.arg(model.name, sizeLabel(asked), gb(needed(asked)), gb(qMax(0.0, ram)))
                + (shorter ? u"Set conversation length to automatic."_s : u"Close some apps or choose a smaller model."_s)};
}

QJsonArray notesOn(const Settings &settings, const Situation &situation)
{
    QJsonArray all;
    const auto add = [&all](const QString &setting, const QString &kind, const QString &text, const QJsonObject &fix = {}) {
        const QJsonValue null = QJsonValue::Null;
        all << QJsonObject{{u"setting"_s, setting},
                           {u"kind"_s, kind},
                           {u"text"_s, text},
                           {u"fix_label"_s, fix.isEmpty() ? null : QJsonValue(u"Set to automatic"_s)},
                           {u"fix"_s, fix.isEmpty() ? null : QJsonValue(fix)}};
    };
    const QString info = u"info"_s, warning = u"warning"_s;
    const QJsonObject fits{{u"context"_s, 0}};
    const int chosen = settings.number(u"context");
    if (!settings.outside() && situation.model && situation.model->facts) {
        const ModelFacts &facts = *situation.model->facts;
        const QString &name = situation.model->name;
        if (!facts.thinking)
            add(u"thinking"_s, info, name + u" can't think first, so this has no effect."_s);
        if (!facts.tools)
            add(u"default_mode"_s, info, name + u" wasn't made for looking things up, so Finance may be less reliable."_s);
        if (facts.context && chosen > *facts.context)
            add(u"context"_s, info, u"%1 can follow %2 at most, so that is what it gets."_s.arg(name, sizeLabel(*facts.context)), fits);
    }
    if (!settings.outside() && situation.plan) {
        const Plan &plan = *situation.plan;
        if (!plan.problem.isEmpty()) {
            if (chosen && plan.problem.contains(u"conversation length"))
                add(u"context"_s, warning, plan.problem, fits);
            else if (settings.text(u"device") == u"gpu")
                add(u"device"_s, warning, plan.problem, {{u"device"_s, u"auto"_s}});
            else
                add(u"model_file"_s, warning, plan.problem);
        } else if (plan.context < FINANCE_CONTEXT) {
            add(u"context"_s, warning, u"This is short for Finance mode. Long results will be cut."_s, chosen ? fits : QJsonObject());
        }
    }
    if (situation.holdings && !settings.on(u"market_data") && !PHONE)
        add(u"market_data"_s, info, u"Your portfolio shows the prices from your last sync until this is on."_s);
    if (!situation.bank)
        add(u"auto_sync"_s, info, u"Starts once you connect a bank."_s);
    if (settings.on(u"code_tool") && !situation.box && !PHONE)
        add(u"code_tool"_s, info, u"The part that runs it is missing. Calculations use the built-in calculator instead."_s);
    return all;
}
