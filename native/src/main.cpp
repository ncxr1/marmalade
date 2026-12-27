// SPDX-License-Identifier: AGPL-3.0-or-later
#include <QApplication>
#include <QFontDatabase>
#include <QIcon>
#include <QLocalServer>
#include <QLocalSocket>
#include <QQmlApplicationEngine>
#include <QQmlExtensionPlugin>
#include <QQuickStyle>
#include <QQuickWindow>

#include "client.h"

Q_IMPORT_QML_PLUGIN(MarmaladePlugin)

int main(int argc, char **argv)
{
    QApplication app(argc, argv); // KDE only opens its file window for this kind
    QApplication::setApplicationName(QStringLiteral("Marmalade"));
    QApplication::setDesktopFileName(QStringLiteral("marmalade"));
    QApplication::setWindowIcon(QIcon(QStringLiteral(":/logo.svg")));

    // A second click brings up the window that is already open.
    const QString name = QStringLiteral("marmalade-%1").arg(qEnvironmentVariable("MARMALADE_PORT", QStringLiteral("8000")));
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

    QQuickStyle::setStyle(QStringLiteral("Basic")); // every control is drawn by Marmalade
    QQmlApplicationEngine engine;
    engine.singletonInstance<Client *>("Marmalade", "Client"); // the server starts while the window is made

    QFontDatabase::addApplicationFont(QStringLiteral(":/fonts/Inter-400.woff2"));
    QFontDatabase::addApplicationFont(QStringLiteral(":/fonts/Inter-700.woff2"));
    QFont font(QStringLiteral("Inter"));
    font.setPixelSize(14);
    QApplication::setFont(font);
    QQuickWindow::setTextRenderType(QQuickWindow::NativeTextRendering);

    QObject::connect(&engine, &QQmlApplicationEngine::objectCreationFailed, &app, [] { QCoreApplication::exit(1); }, Qt::QueuedConnection);
    engine.loadFromModule("Marmalade", "Main");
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
    return QApplication::exec();
}
