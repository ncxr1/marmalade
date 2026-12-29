// SPDX-License-Identifier: AGPL-3.0-or-later
// What the model is told before a conversation.
#pragma once

#include "state.h"

namespace Prompts {
/// With Research on, one writes the report and others look into its questions. Each is only told about the tools it has.
enum Role { Assistant, Writer, Researcher };

struct About {
    bool finance = false;
    QString place;
    QJsonObject space; // empty when the chat is in none
    QStringList files; // of that space
};
QString system(const Db &db, const Now &now, const About &about, Role role = Assistant);
}
