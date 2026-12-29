// SPDX-License-Identifier: AGPL-3.0-or-later
#include "phone.h"

#include <QCoreApplication>
#include <QDir>
#include <QJniObject>
#include <QStandardPaths>
#include <QtCore/private/qandroidextras_p.h>

#include "engine.h"

static QtJniTypes::Context context()
{
    return QNativeInterface::QAndroidApplication::context();
}

void Phone::tidy()
{
    const QDir home(QStandardPaths::writableLocation(QStandardPaths::AppDataLocation));
    for (const QString &old : home.entryList({QStringLiteral("engine-*")}, QDir::Dirs))
        QDir(home.filePath(old)).removeRecursively();
}

QString Phone::toDownloads(const QString &path, const QString &type)
{
    return QJniObject::callStaticMethod<QString>("app/marmalade/Files", "save", context(), path, type);
}

bool Phone::open(const QString &place, const QString &type)
{
    return QJniObject::callStaticMethod<bool>("app/marmalade/Files", "open", context(), place, type);
}

void Phone::paintBars(const QColor &color, bool dark)
{
    QJniObject::callStaticMethod<void>("app/marmalade/Bars", "paint", "(Landroid/app/Activity;IZ)V",
                                       context().object(), jint(color.rgba()), jboolean(dark));
}

bool Phone::alerts()
{
    return QJniObject::callStaticMethod<bool>("app/marmalade/Alerts", "on", context());
}

void Phone::setAlerts(bool on)
{
    QJniObject::callStaticMethod<void>("app/marmalade/Alerts", "set", context(), on);
}

void Phone::keepAlerts()
{
    QJniObject::callStaticMethod<void>("app/marmalade/Alerts", "schedule", context());
}

int Phone::check(int argc, char **argv)
{
    const QAndroidService app(argc, argv); // Android waits until this is there
    for (const Alert &one : Engine::check())
        QJniObject::callStaticMethod<void>("app/marmalade/Alerts", "show", context(), one.title, one.text);
    context().callMethod<void>("done");
    return QCoreApplication::exec(); // until Android has heard, and closes it
}

void Phone::putAway()
{
    context().callMethod<bool>("moveTaskToBack", true);
}
