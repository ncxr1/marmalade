// SPDX-License-Identifier: AGPL-3.0-or-later
#include "place.h"

#include <QDateTime>
#include <QJsonArray>
#include <QJsonDocument>
#include <QJsonObject>
#include <QSaveFile>
#include <QStandardPaths>
#include <QUuid>

using namespace Qt::StringLiterals;

QDir dataDir()
{
    QString path = qEnvironmentVariable("MARMALADE_DATA_DIR");
    if (path.isEmpty()) {
#if defined(Q_OS_ANDROID)
        path = QStandardPaths::writableLocation(QStandardPaths::AppDataLocation) + u"/data"_s;
#elif defined(Q_OS_WIN)
        path = qEnvironmentVariable("LOCALAPPDATA") + u"/Marmalade"_s;
#else
        path = QDir::home().filePath(u".local/share/marmalade"_s);
#endif
    }
    const QDir dir(path);
    dir.mkpath(u"."_s);
    return dir;
}

bool writePrivate(const QString &path, const QByteArray &data)
{
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly))
        return false;
    file.setPermissions(QFile::ReadOwner | QFile::WriteOwner);
    return file.write(data) == data.size() && file.commit();
}

QString stamp()
{
    return QDateTime::currentDateTimeUtc().toString(u"yyyy-MM-ddTHH:mm:ss.zzz'+00:00'"_s);
}

QString stampSeconds()
{
    return QDateTime::currentDateTimeUtc().toString(u"yyyy-MM-ddTHH:mm:ss'+00:00'"_s);
}

QString newId()
{
    return QUuid::createUuid().toString(QUuid::Id128);
}

QString compact(const QJsonValue &value)
{
    const QByteArray boxed = QJsonDocument(QJsonArray{value}).toJson(QJsonDocument::Compact);
    return QString::fromUtf8(QByteArrayView(boxed).sliced(1, boxed.size() - 2));
}

QJsonValue readJson(const QString &text)
{
    const QJsonDocument read = QJsonDocument::fromJson('[' + text.toUtf8() + ']');
    return read.array().size() == 1 ? read.array().first() : QJsonValue(QJsonValue::Undefined);
}

bool filled(const QJsonValue &value)
{
    switch (value.type()) {
    case QJsonValue::Bool:
        return value.toBool();
    case QJsonValue::Double:
        return value.toDouble() != 0;
    case QJsonValue::String:
        return !value.toString().isEmpty();
    case QJsonValue::Array:
        return !value.toArray().isEmpty();
    case QJsonValue::Object:
        return !value.toObject().isEmpty();
    default:
        return false;
    }
}

QString textOf(const QJsonValue &value)
{
    return value.isString() ? value.toString() : filled(value) ? compact(value) : QString();
}
