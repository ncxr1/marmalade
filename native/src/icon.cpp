// SPDX-License-Identifier: AGPL-3.0-or-later
#include "icon.h"

#include <QBuffer>
#include <QHash>
#include <QImageReader>
#include <QPainter>

using namespace Qt::StringLiterals;

namespace {

// Drawn on a grid of 24 by 24.
const QHash<QString, QString> PATHS{
    {u"menu"_s, u"M4.5 9h15M4.5 15h9.5"_s},
    {u"plus"_s, u"M12 5v14M5 12h14"_s},
    {u"search"_s, u"M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14ZM20 20l-4-4"_s},
    {u"chat"_s, u"M5 5h14a1.5 1.5 0 0 1 1.5 1.5v9A1.5 1.5 0 0 1 19 17h-7l-4.5 3.5V17H5a1.5 1.5 0 0 1-1.5-1.5v-9A1.5 1.5 0 0 1 5 5Z"_s},
    {u"edit"_s, u"M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4"_s},
    {u"money"_s, u"M4 7.5h14.5A1.5 1.5 0 0 1 20 9v9a1.5 1.5 0 0 1-1.5 1.5h-13A1.5 1.5 0 0 1 4 18V6.5A1.5 1.5 0 0 1 5.5 5H17M16 13.5h.01"_s},
    {u"portfolio"_s, u"M4 19.5h16M6 15.5l4-5 3.5 3L19 6.5M15 6.5h4v4"_s},
    {u"settings"_s, u"M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM19 12c0-.5 0-1-.1-1.4l2-1.5-2-3.4-2.3.9a7 7 0 0 0-2.4-1.4L13.8 3h-3.6l-.4 2.2a7 7 0 0 0-2.4 1.4l-2.3-.9-2 3.4 2 1.5a7 7 0 0 0 0 2.8l-2 1.5 2 3.4 2.3-.9a7 7 0 0 0 2.4 1.4l.4 2.2h3.6l.4-2.2a7 7 0 0 0 2.4-1.4l2.3.9 2-3.4-2-1.5c.1-.4.1-.9.1-1.4Z"_s},
    {u"sidebar"_s, u"M5 5h14a1.5 1.5 0 0 1 1.5 1.5v11A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5v-11A1.5 1.5 0 0 1 5 5ZM9.5 5v14"_s},
    {u"panel"_s, u"M5 5h14a1.5 1.5 0 0 1 1.5 1.5v11A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5v-11A1.5 1.5 0 0 1 5 5ZM14.5 5v14"_s},
    {u"more"_s, u"M6 12h.01M12 12h.01M18 12h.01"_s},
    {u"copy"_s, u"M9 9h9.5a1 1 0 0 1 1 1v9.5a1 1 0 0 1-1 1H9a1 1 0 0 1-1-1V10a1 1 0 0 1 1-1ZM16 6V4.5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1V15a1 1 0 0 0 1 1h1"_s},
    {u"arc"_s, u"M12 4a8 8 0 0 1 8 8"_s},
    {u"check"_s, u"m5 12.5 4.5 4.5L19 7.5"_s},
    {u"retry"_s, u"M19.5 12a7.5 7.5 0 1 1-2.2-5.3L19.5 9M19.5 4.5V9H15"_s},
    {u"close"_s, u"M6 6l12 12M18 6 6 18"_s},
    {u"down"_s, u"m7 10 5 5 5-5"_s},
    {u"right"_s, u"m10 7 5 5-5 5"_s},
    {u"left"_s, u"m14 7-5 5 5 5"_s},
    {u"calendar"_s, u"M5 5.500h14a1.500 1.500 0 0 1 1.500 1.500v11.500a1.500 1.500 0 0 1-1.500 1.500H5a1.500 1.500 0 0 1-1.500-1.500V7A1.500 1.500 0 0 1 5 5.500ZM3.500 10h17M8 3.500v4M16 3.500v4"_s},
    {u"up"_s, u"M12 19V5M6 11l6-6 6 6"_s},
    {u"eye"_s, u"M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12ZM12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z"_s},
    {u"eyeOff"_s, u"M4 4l16 16M9.5 6a9 9 0 0 1 2.5-.4c6 0 9.5 6.4 9.5 6.400a16 16 0 0 1-3 3.700M6 7.700A16 16 0 0 0 2.5 12S6 18.5 12 18.500a9 9 0 0 0 4-1M10 10a3 3 0 0 0 4 4"_s},
    {u"warning"_s, u"M12 4 2.5 20h19L12 4ZM12 10v4.500M12 17.200h.01"_s},
    {u"trash"_s, u"M4.5 7h15M9 7V4.500h6V7M6.5 7l1 13h9l1-13M10 11v5.500M14 11v5.5"_s},
    {u"download"_s, u"M12 4v11M7 11l5 5 5-5M5 20h14"_s},
    {u"sync"_s, u"M19.5 10A8 8 0 0 0 5 8L4 9.500M4 5v4.500h4.500M4.5 14A8 8 0 0 0 19 16l1-1.500M20 19v-4.500h-4.5"_s},
    {u"data"_s, u"M12 9.500c4.1 0 7.5-1.3 7.5-3S16.1 3.5 12 3.500s-7.5 1.3-7.5 3 3.4 3 7.5 3ZM4.5 6.500v11c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3v-11M4.5 12c0 1.7 3.4 3 7.5 3s7.5-1.3 7.5-3"_s},
    {u"hardware"_s, u"M4.5 5h15v11h-15zM9 20h6M12 16v4M7.5 12.5l2.500-3 2.500 2 3.500-4"_s},
    {u"folder"_s, u"M3.5 7A1.5 1.5 0 0 1 5 5.500h4.200l2 2.500H19a1.500 1.500 0 0 1 1.500 1.500V17a1.500 1.500 0 0 1-1.500 1.500H5A1.500 1.500 0 0 1 3.500 17V7Z"_s},
    {u"file"_s, u"M7 3.500h7l4.500 4.500v11a1.500 1.500 0 0 1-1.500 1.500H7A1.500 1.500 0 0 1 5.500 19V5A1.500 1.500 0 0 1 7 3.500ZM13.500 3.500V8.500h5"_s},
    {u"research"_s, u"M9 3.5h6M10 3.500v6L4.900 18a1.700 1.700 0 0 0 1.500 2.500h11.200a1.700 1.700 0 0 0 1.500-2.500L14 9.500v-6M7.500 14.500h9"_s},
    {u"globe"_s, u"M12 20.500a8.500 8.500 0 1 0 0-17 8.500 8.500 0 0 0 0 17ZM3.500 12h17M12 3.500c2.300 2.300 3.500 5.200 3.500 8.500s-1.200 6.200-3.500 8.500c-2.300-2.300-3.500-5.200-3.500-8.500s1.200-6.200 3.500-8.500Z"_s},
    {u"model"_s, u"M7 7h10v10H7zM10 3.500V7M14 3.500V7M10 17v3.500M14 17v3.500M3.5 10H7M3.5 14H7M17 10h3.500M17 14h3.5"_s},
};

} // namespace

Icon::Icon(QQuickItem *parent) : QQuickPaintedItem(parent)
{
    setImplicitSize(m_size, m_size);
    connect(this, &Icon::changed, this, [this] {
        setImplicitSize(m_size, m_size);
        update();
    });
}

void Icon::paint(QPainter *painter)
{
    const QString svg = u"<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 24 24' fill='none' stroke='%1' stroke-width='%2' "
                        "stroke-linecap='round' stroke-linejoin='round'><path d='%3'/></svg>"_s.arg(
                            m_color.name(), m_name == u"more" ? u"2.6"_s : u"1.7"_s, PATHS.value(m_name));
    QByteArray bytes = svg.toUtf8();
    QBuffer buffer(&bytes);
    QImageReader reader(&buffer, "svg");
    reader.setScaledSize((size() * painter->worldTransform().m11()).toSize());
    painter->drawImage(boundingRect(), reader.read());
}
