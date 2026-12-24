# SPDX-License-Identifier: LGPL-2.1-or-later

import FreeCAD

# A custom toolbar can load a command without its workbench; PathGui has the icons.
if FreeCAD.GuiUp:
    import PathGui  # noqa: F401
