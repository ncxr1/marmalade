// SPDX-License-Identifier: AGPL-3.0-or-later
#include "keys.h"

#include <QJsonObject>
#include <QUrl>

#include "place.h"
#include "problem.h"
#include "secrets.h"
#include "settings.h"

using namespace Qt::StringLiterals;

namespace {

const QString NAME = u"engine-key"_s;

QString placeOf(const QString &url)
{
    const QUrl parts(url);
    return (parts.scheme() + u"://"_s + parts.authority()).toLower();
}

bool safe(const QString &url)
{
    return url.startsWith(u"https://", Qt::CaseInsensitive) || isLocal(url);
}

QJsonObject all()
{
    const QJsonObject kept = readJson(Secrets::get(NAME)).toObject();
    // Before there could be several, the one key was kept as {"for": place, "key": key}.
    if (kept.size() == 2 && kept.contains(u"for") && kept.contains(u"key"))
        return {{kept[u"for"].toString(), kept[u"key"]}};
    return kept;
}

} // namespace

QString Keys::tidy(const QString &typed)
{
    QString key = typed.trimmed();
    if (key.startsWith(u"Bearer "))
        key = key.mid(7).trimmed();
    const bool odd = std::ranges::any_of(key, [](QChar letter) { return letter < u'!' || letter > u'~'; });
    if (key.isEmpty() || key.size() > 500 || odd)
        throw Problem{422, u"That doesn't look like a key. Copy it again and paste all of it."_s};
    return key;
}

void Keys::save(const QString &url, const QString &typed)
{
    const QString key = tidy(typed);
    if (!safe(url))
        throw Problem{422, u"The address has to start with https before a key can be sent to it."_s};
    QJsonObject keys = all();
    keys[placeOf(url)] = key;
    Secrets::put(NAME, compact(keys));
}

QString Keys::load(const QString &url)
{
    return safe(url) ? all()[placeOf(url)].toString() : QString();
}

void Keys::remove(const QString &url)
{
    QJsonObject keys = all();
    keys.remove(placeOf(url));
    if (keys.isEmpty())
        Secrets::remove(NAME);
    else
        Secrets::put(NAME, compact(keys));
}
