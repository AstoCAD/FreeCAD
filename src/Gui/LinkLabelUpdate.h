// SPDX-License-Identifier: LGPL-2.1-or-later

#pragma once

#include <FCGlobal.h>

namespace Gui
{

/** Offers to update the names of links in files from versions without instance labels.
 *
 * Opening a file renames nothing. Once all files of an opening are loaded, the user is asked once
 * whether the links with old-style names ("Wheel", "Wheel001") get instance names ("Wheel <1>").
 * The parameter Preferences/Document/UpdateLinkLabels keeps the answer: 0 ask, 1 always, 2 never.
 */
namespace LinkLabelUpdate
{
void init();

/// No question for the files opened during its lifetime, like recovered files
class GuiExport Blocker
{
public:
    Blocker();
    ~Blocker();
    Blocker(const Blocker&) = delete;
    Blocker(Blocker&&) = delete;
    Blocker& operator=(const Blocker&) = delete;
    Blocker& operator=(Blocker&&) = delete;
};
}  // namespace LinkLabelUpdate

}  // namespace Gui
