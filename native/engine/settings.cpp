// SPDX-License-Identifier: AGPL-3.0-or-later
#include "settings.h"

#include <QFile>
#include <QJsonDocument>
#include <QMutex>
#include <QRegularExpression>
#include <QUrl>
#include <cmath>

#include "place.h"
#include "problem.h"

using namespace Qt::StringLiterals;

namespace {

QRecursiveMutex guard;

QString path()
{
    return dataDir().filePath(u"settings.json"_s);
}

QString localEngine()
{
    QString url = qEnvironmentVariable("MARMALADE_ENGINE_URL", u"http://127.0.0.1:8081/v1"_s);
    while (url.endsWith(u'/'))
        url.chop(1);
    return url;
}

/// The base address, however much of it was typed or pasted.
QString tidyAddress(const QString &typed)
{
    if (!typed.contains(u'.') && !typed.contains(u':'))
        return typed;
    QString url = typed.trimmed();
    if (!url.contains(u"://"_s))
        url.prepend(isLocal(u"http://"_s + url) ? u"http://"_s : u"https://"_s);
    const auto bare = [&url] {
        while (url.endsWith(u'/'))
            url.chop(1);
    };
    bare();
    for (const QString &ending : {u"/chat/completions"_s, u"/models"_s})
        if (url.endsWith(ending))
            url.chop(ending.size());
    if (QUrl(url).path().remove(u'/').isEmpty()) {
        bare();
        url += u"/v1"_s;
    }
    return url;
}

struct Choice {
    const char *name;
    QJsonValue start;
    QStringList of = {}; // the words it can be
    double least = 0, most = 0; // or the numbers
    bool optional = false;
};

const QList<Choice> &choices()
{
    static const QList<Choice> all{
        // Appearance
        {"theme", u"system"_s, {u"system"_s, u"light"_s, u"dark"_s}},
        {"hide_amounts", false},
        // Chat
        {"default_mode", u"chat"_s, {u"chat"_s, u"finance"_s}},
        {"reply_length", u"normal"_s, {u"short"_s, u"normal"_s, u"detailed"_s}},
        {"instructions", u""_s},
        {"temperature", 0.3, {}, 0, 1.5},
        {"thinking", false},
        // Engine
        {"engine_source", PHONE ? u"external"_s : u"managed"_s, {u"managed"_s, u"external"_s}},
        {"engine_url", QJsonValue()},
        {"engine_model", QJsonValue::Null, {}, 0, 0, true}, // which one to use, from an engine that offers several
        {"engine_models", QJsonObject()}, // by address, as last used
        {"model_file", QJsonValue::Null, {}, 0, 0, true},
        {"device", u"auto"_s, {u"auto"_s, u"gpu"_s, u"cpu"_s}},
        {"context", 0, {}, 0, 1048576}, // 0 is as long as fits
        {"start_on_open", false},
        {"stop_when_idle", 0, {}, 0, 240}, // minutes, 0 is never
        // Looking things up
        {"web_search", false},
        {"search_service", u"auto"_s, {u"auto"_s, u"own"_s, u"tinyfish"_s, u"exa"_s, u"tavily"_s, u"free"_s}},
        // Finance
        {"market_data", false},
        {"auto_sync", true},
        {"code_tool", true},
        {"tool_rounds", 8, {}, 1, 20},
    };
    return all;
}

} // namespace

bool isLocal(const QString &url)
{
    const QString host = QUrl(url).host();
    return host == u"localhost" || host == u"127.0.0.1" || host == u"::1";
}

Settings::Settings()
{
    for (const Choice &one : choices())
        m_all[QLatin1StringView(one.name)] = one.start;
    m_all[u"engine_url"] = localEngine();
}

QString Settings::take(const QString &name, QJsonValue value)
{
    const auto found = std::ranges::find_if(choices(), [&](const Choice &one) { return name == QLatin1StringView(one.name); });
    if (found == choices().end())
        return u"There is no setting called %1."_s.arg(name);
    if (value.isNull() && found->optional) {
        m_all[name] = value;
        return {};
    }
    if (!found->of.isEmpty()) {
        if (!found->of.contains(value.toString()))
            return u"%1: It should be one of %2."_s.arg(name, found->of.join(u", "));
    } else if (found->start.isDouble()) {
        const bool whole = std::floor(found->most) == found->most;
        const double given = value.toDouble();
        if (!value.isDouble() || given < found->least || given > found->most || (whole && std::floor(given) != given))
            return u"%1: It should be a number from %2 to %3."_s.arg(name).arg(found->least).arg(found->most);
        if (name == u"context" && given > 0)
            value = qMax(given, 2048.0);
    } else if (found->start.isBool()) {
        if (!value.isBool())
            return u"%1: It should be on or off."_s.arg(name);
        if (name == u"market_data" && PHONE)
            value = false;
    } else if (found->start.isObject()) {
        if (!value.isObject())
            return u"%1: That isn't a list of models."_s.arg(name);
    } else {
        if (!value.isString())
            return u"%1: It should be text."_s.arg(name);
        if (name == u"instructions" && value.toString().size() > 4000)
            return u"%1: That is over 4,000 characters."_s.arg(name);
        if (name == u"engine_url") {
            static const QRegularExpression address(u"^https?://\\S+$"_s);
            value = tidyAddress(value.toString());
            if (!address.match(value.toString()).hasMatch())
                return u"%1: That isn't an address."_s.arg(name);
        }
    }
    m_all[name] = value;
    return {};
}

Settings Settings::load()
{
    Settings found;
    QFile file(path());
    if (!file.open(QIODevice::ReadOnly))
        return found;
    const QJsonObject saved = QJsonDocument::fromJson(file.readAll()).object();
    for (auto one = saved.begin(); one != saved.end(); ++one)
        found.take(one.key(), one.value());
    return found;
}

Settings Settings::with(const QJsonObject &patch) const
{
    Settings changed = *this;
    for (auto one = patch.begin(); one != patch.end(); ++one)
        if (const QString wrong = changed.take(one.key(), one.value()); !wrong.isEmpty())
            throw Problem{422, wrong};
    return changed;
}

Settings Settings::change(const QJsonObject &patch)
{
    const QMutexLocker lock(&guard);
    const Settings before = load();
    Settings changed = before.with(patch);
    QJsonObject used = changed.m_all[u"engine_models"].toObject();
    const QString url = changed.text(u"engine_url");
    if (url != before.text(u"engine_url") && !patch.contains(u"engine_model"))
        changed.m_all[u"engine_model"] = used.contains(url) ? used[url] : QJsonValue(QJsonValue::Null);
    for (const Settings *one : {&before, static_cast<const Settings *>(&changed)})
        if (const QString model = one->text(u"engine_model"); !model.isEmpty())
            used[one->text(u"engine_url")] = model;
    changed.m_all[u"engine_models"] = used;
    if (!writePrivate(path(), QJsonDocument(changed.m_all).toJson()))
        throw Problem{500, u"Marmalade can't write to its data folder."_s};
    return changed;
}
