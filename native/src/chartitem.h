// SPDX-License-Identifier: AGPL-3.0-or-later
#pragma once

#include <QQuickPaintedItem>
#include <QVariantMap>
#include <qqmlregistration.h>

#include "chart.h"

class ChartItem : public QQuickPaintedItem {
    Q_OBJECT
    QML_ELEMENT
    Q_PROPERTY(QVariantMap view MEMBER m_view WRITE setView NOTIFY changed)
    Q_PROPERTY(QVariantMap colors MEMBER m_colors WRITE setColors NOTIFY changed)
    Q_PROPERTY(int at MEMBER m_at WRITE setAt NOTIFY changed)

public:
    explicit ChartItem(QQuickItem *parent = nullptr);
    void paint(QPainter *painter) override;
    void setView(const QVariantMap &view);
    void setColors(const QVariantMap &colors);
    void setAt(int at);
    Q_INVOKABLE int indexAt(double x) const;
    Q_INVOKABLE double xOf(int index) const;
    /// What the point under the mouse says: its label, and each series' name, value and color.
    Q_INVOKABLE QVariantMap tip(int index) const;

    static ChartColors colorsFrom(const QVariantMap &map);

signals:
    void changed();

protected:
    void geometryChange(const QRectF &now, const QRectF &before) override;

private:
    void resize();
    QVariantMap m_view;
    QVariantMap m_colors;
    int m_at = -1;
    Chart m_chart;
    ChartColors m_ink;
};
