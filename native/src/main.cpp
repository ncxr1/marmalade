// SPDX-License-Identifier: AGPL-3.0-or-later
#include <QtGlobal>
#ifdef Q_OS_ANDROID
#include <QGuiApplication>
using App = QGuiApplication;
#else
#include <QApplication>
using App = QApplication; // KDE only opens its file window for this kind
#endif
#include <QFontDatabase>
#include <QIcon>
#include <QInputMethod>
#include <QLocalServer>
#include <QLocalSocket>
#include <QQmlApplicationEngine>
#include <QQmlExtensionPlugin>
#include <QQuickStyle>
#include <QQuickWindow>
#include <cstdlib>

#include "client.h"
#include "place.h"
#ifdef Q_OS_ANDROID
#include "phone.h"
#endif

Q_IMPORT_QML_PLUGIN(MarmaladePlugin)

#ifdef Q_OS_ANDROID
namespace {
/// With a real keyboard, Android's on-screen one can still be holding the first letter as unfinished. Keys that
/// follow would land ahead of it, so it is finished before each one.
class FinishWords : public QObject {
    bool eventFilter(QObject *, QEvent *event) override
    {
        const QObject *box = QGuiApplication::focusObject();
        if (event->type() == QEvent::KeyPress && box && !box->property("preeditText").toString().isEmpty())
            QGuiApplication::inputMethod()->commit();
        return false;
    }
};
}
#endif

int main(int argc, char **argv)
{
#ifdef Q_OS_ANDROID
    if (argc > 1 && qstrcmp(argv[1], "--check") == 0)
        return Phone::check(argc, argv);
#endif
    App app(argc, argv);
#ifdef Q_OS_ANDROID
    FinishWords finishWords;
    app.installEventFilter(&finishWords);
#endif
    App::setApplicationName(QStringLiteral("Marmalade"));
    App::setDesktopFileName(QStringLiteral("marmalade"));
    App::setWindowIcon(QIcon(QStringLiteral(":/logo.svg")));

#ifndef Q_OS_ANDROID // which does this itself
    // A second click brings up the window that is already open.
    const QString name = QStringLiteral("marmalade-") + QString::number(qHash(dataDir().absolutePath()), 16);
    QLocalSocket other;
    other.connectToServer(name);
    if (other.waitForConnected(500)) {
        other.write(qgetenv("XDG_ACTIVATION_TOKEN") + '\n');
        other.waitForBytesWritten(500);
        return 0;
    }
    QLocalServer::removeServer(name);
    QLocalServer clicks;
    clicks.setSocketOptions(QLocalServer::UserAccessOption);
    clicks.listen(name);
#endif

    QQuickStyle::setStyle(QStringLiteral("Basic")); // every control is drawn by Marmalade
    QQmlApplicationEngine engine;
    [[maybe_unused]] auto *client = engine.singletonInstance<Client *>("Marmalade", "Client"); // the engine starts while the window is made

#ifdef Q_OS_ANDROID
    QFontDatabase::addApplicationFont(QStringLiteral("assets:/Inter-400.ttf"));
    QFontDatabase::addApplicationFont(QStringLiteral("assets:/Inter-700.ttf"));
#else
    QFontDatabase::addApplicationFont(QStringLiteral(":/fonts/Inter-400.woff2"));
    QFontDatabase::addApplicationFont(QStringLiteral(":/fonts/Inter-700.woff2"));
#endif
    QFont font(QStringLiteral("Inter"));
#ifdef Q_OS_ANDROID
    font.setPixelSize(17);
#else
    font.setPixelSize(14);
#endif
    App::setFont(font);
#ifndef Q_OS_ANDROID
    QQuickWindow::setTextRenderType(QQuickWindow::NativeTextRendering);
#endif

    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed, &app, [] { QCoreApplication::exit(1); }, Qt::QueuedConnection);
    engine.loadFromModule("Marmalade", "Main");
#ifndef Q_OS_ANDROID
    QObject::connect(&clicks, &QLocalServer::newConnection, &app, [&] {
        QLocalSocket *click = clicks.nextPendingConnection();
        QObject::connect(click, &QLocalSocket::disconnected, click, &QObject::deleteLater);
        QObject::connect(click, &QLocalSocket::readyRead, &app, [&engine, click] {
            qputenv("XDG_ACTIVATION_TOKEN", click->readLine().trimmed());
            if (auto *window = engine.rootObjects().isEmpty() ? nullptr : qobject_cast<QQuickWindow *>(engine.rootObjects().first())) {
                window->setWindowStates(window->windowStates() & ~Qt::WindowMinimized);
                window->show();
                window->raise();
                window->requestActivate();
            }
        });
    });
#endif
    const int code = App::exec();
#ifndef Q_OS_ANDROID
    clicks.close(); // a click from now on opens a new window
    client->close();
#endif
    std::_Exit(code); // the engine may still be at work, so nothing is taken apart under it
}
