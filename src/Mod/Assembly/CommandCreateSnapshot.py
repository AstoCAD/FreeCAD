# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2026 AstoCAD
# SPDX-FileNotice: Part of the FreeCAD project.

################################################################################
#                                                                              #
#   FreeCAD is free software: you can redistribute it and/or modify            #
#   it under the terms of the GNU Lesser General Public License as             #
#   published by the Free Software Foundation, either version 2.1              #
#   of the License, or (at your option) any later version.                     #
#                                                                              #
#   FreeCAD is distributed in the hope that it will be useful,                 #
#   but WITHOUT ANY WARRANTY; without even the implied warranty                #
#   of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.                    #
#   See the GNU Lesser General Public License for more details.                #
#                                                                              #
#   You should have received a copy of the GNU Lesser General Public           #
#   License along with FreeCAD. If not, see https://www.gnu.org/licenses       #
#                                                                              #
################################################################################

import json
import FreeCAD as App

from PySide.QtCore import QT_TRANSLATE_NOOP

if App.GuiUp:
    import FreeCADGui as Gui

import UtilsAssembly

translate = App.Qt.translate

__title__ = "Assembly Command Create Snapshot"
__author__ = "AstoCAD"
__url__ = "https://www.freecad.org"


class CommandCreateSnapshot:
    """
    Command to create a Snapshot object that captures the current state
    of an assembly.
    """

    def GetResources(self):
        return {
            "Pixmap": "Std_ViewScreenShot",
            "MenuText": QT_TRANSLATE_NOOP("Assembly_CreateSnapshot", "Snapshot"),
            "ToolTip": QT_TRANSLATE_NOOP(
                "Assembly_CreateSnapshot",
                "Captures the current assembly state (placements and visibility). Double-clicking the Snapshot object restores the assembly to that state.",
            ),
            "CmdType": "ForEdit",
        }

    def IsActive(self):
        return (
            UtilsAssembly.activeAssembly() is not None
            and UtilsAssembly.assembly_has_at_least_n_parts(1)
        )

    def Activated(self):
        assembly = UtilsAssembly.activeAssembly()
        if not assembly:
            return

        noTransaction = App.getActiveTransaction() is None
        if noTransaction:
            Gui.ActiveDocument.openCommand(translate("Assembly_Snapshot", "Create Snapshot"))

        snapshot_group = UtilsAssembly.getSnapshotGroup(assembly)

        snapshot_obj = snapshot_group.newObject("App::FeaturePython", "Snapshot")
        Snapshot(snapshot_obj)
        ViewProviderSnapshot(snapshot_obj.ViewObject)
        snapshot_group.purgeTouched()

        if noTransaction:
            Gui.ActiveDocument.commitCommand()


# Component names of a snapshot just before its Components list changes, kept outside
# the proxy so that they are never saved with the document.
_componentsBeforeChange = {}


def _snapshotKey(snapshot_obj):
    return (snapshot_obj.Document.Name, snapshot_obj.Name)


class Snapshot:
    """
    The Python proxy for the Snapshot App::FeaturePython object.
    It handles the capturing and restoring of the assembly's state.
    """

    def __init__(self, snapshot_obj):
        snapshot_obj.Proxy = self
        self.ensureProperties(snapshot_obj)
        # Capture the state immediately upon creation
        self.captureState(snapshot_obj)

    def execute(self, snapshot_obj):
        """Called on recompute. A snapshot is static, so we do nothing."""
        pass

    def onBeforeChange(self, snapshot_obj, prop):
        if prop == "Components" and hasattr(snapshot_obj, "Components"):
            _componentsBeforeChange[_snapshotKey(snapshot_obj)] = [
                obj.Name for obj in snapshot_obj.Components
            ]

    def onChanged(self, snapshot_obj, prop):
        if prop != "Components":
            return
        old_names = _componentsBeforeChange.pop(_snapshotKey(snapshot_obj), None)
        # Undo, redo and rollback restore the lists themselves.
        if App.isRestoring() or snapshot_obj.Document.Transacting or not old_names:
            return

        # Deleting a captured component removes it from the Components link list.
        # Drop its placement and visibility too, so the lists stay aligned.
        new_names = [obj.Name for obj in snapshot_obj.Components]
        if len(new_names) >= len(old_names):
            return
        kept = []
        for i, name in enumerate(old_names):
            if len(kept) < len(new_names) and name == new_names[len(kept)]:
                kept.append(i)
        if len(kept) != len(new_names):
            return  # Not a removal: the lists were replaced, e.g. by captureState.

        placements = snapshot_obj.Placements
        if len(placements) == len(old_names):
            snapshot_obj.Placements = [placements[i] for i in kept]
        visibilities = snapshot_obj.Visibilities
        if len(visibilities) == len(old_names):
            snapshot_obj.Visibilities = [visibilities[i] for i in kept]

    def onDocumentRestored(self, snapshot_obj):
        """Called when a document containing a snapshot is loaded."""
        self.migrateComponentsScope(snapshot_obj)
        self.ensureProperties(snapshot_obj)
        # Check if the document contains legacy JSON snapshot data and migrate it
        if hasattr(snapshot_obj, "CapturedState") and snapshot_obj.CapturedState:
            self.migrateFromJSON(snapshot_obj)

    def migrateComponentsScope(self, snapshot_obj):
        """Older snapshots hold their components in a local link list, which reports
        the parts of flexible sub-assemblies as links out of scope."""
        if (
            not hasattr(snapshot_obj, "Components")
            or snapshot_obj.getTypeIdOfProperty("Components") != "App::PropertyLinkList"
        ):
            return
        components = snapshot_obj.Components
        snapshot_obj.removeProperty("Components")
        self.ensureProperties(snapshot_obj)
        snapshot_obj.Components = components
        snapshot_obj.purgeTouched()

    def ensureProperties(self, snapshot_obj):
        """Ensures that the required properties are added to the object."""
        if not hasattr(snapshot_obj, "Components"):
            # The components of flexible sub-assemblies are in their own coordinate
            # system, like the objects grounded by a joint: the links are global.
            snapshot_obj.addProperty(
                "App::PropertyLinkListGlobal",
                "Components",
                "Snapshot",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "List of components captured in this snapshot.",
                ),
            )

        if not hasattr(snapshot_obj, "Placements"):
            snapshot_obj.addProperty(
                "App::PropertyPlacementList",
                "Placements",
                "Snapshot",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "List of corresponding placements for the components.",
                ),
            )

        if not hasattr(snapshot_obj, "Visibilities"):
            snapshot_obj.addProperty(
                "App::PropertyBoolList",
                "Visibilities",
                "Snapshot",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "List of visibility states for the components.",
                ),
            )

        if not hasattr(snapshot_obj, "SolveOnActivation"):
            snapshot_obj.addProperty(
                "App::PropertyBool",
                "SolveOnActivation",
                "Snapshot",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "If true, applying the snapshot will solve the assembly after restoring the placements.",
                ),
            )
            snapshot_obj.SolveOnActivation = True

    def getAssembly(self, snapshot_obj):
        """Finds the parent assembly of this snapshot."""
        for obj in snapshot_obj.InList:
            # The group is in the assembly, so we go up two levels.
            for parent in obj.InList:
                if parent.isDerivedFrom("Assembly::AssemblyObject"):
                    return parent
        return None

    def captureState(self, snapshot_obj):
        """
        Captures placements and visibility of all movable parts
        in the assembly and stores them inside the lists.
        """
        assembly = self.getAssembly(snapshot_obj)
        if not assembly:
            App.Console.PrintWarning("Could not find parent assembly for snapshot.\n")
            return

        # The components the solver moves: the parts of flexible sub-assemblies are
        # captured one by one, rigid sub-assemblies and parts as a whole.
        components = assembly.getComponents()

        captured_objs = []
        captured_placements = []
        captured_visibilities = []

        for part in components:
            if not part or not hasattr(part, "Placement"):
                continue

            captured_objs.append(part)
            captured_placements.append(part.Placement)
            captured_visibilities.append(part.Visibility)

        snapshot_obj.Components = captured_objs
        snapshot_obj.Placements = captured_placements
        snapshot_obj.Visibilities = captured_visibilities

        snapshot_obj.purgeTouched()

    def restoreState(self, snapshot_obj):
        """
        Applies the captured state to the assembly.
        """
        assembly = self.getAssembly(snapshot_obj)
        if not assembly:
            App.Console.PrintError("Snapshot cannot find its parent assembly to restore state.\n")
            return

        components = getattr(snapshot_obj, "Components", [])
        placements = getattr(snapshot_obj, "Placements", [])
        visibilities = getattr(snapshot_obj, "Visibilities", [])

        if not components:
            App.Console.PrintWarning("Snapshot has no captured components to restore.\n")
            return

        # Determine limits in case property list lengths do not match
        n = min(len(components), len(placements), len(visibilities))

        # When a sub-assembly was made rigid or flexible since, its parts, or the sub-assembly
        # as a whole, are no components any more. Their placements then follow from others.
        current_components = assembly.getComponents()

        for i in range(n):
            part = components[i]
            # Skip if referenced part was deleted
            if not part:
                continue

            # Restore Placement & Visibility
            if part in current_components:
                part.Placement = placements[i]
            part.Visibility = visibilities[i]

            part.purgeTouched()

        if snapshot_obj.SolveOnActivation:
            assembly.recompute()

    def migrateFromJSON(self, snapshot_obj):
        """
        Migrates the old JSON-based 'CapturedState' property to the new
        property list structure.
        """
        try:
            state_data = json.loads(snapshot_obj.CapturedState)
        except Exception as e:
            App.Console.PrintError(f"Failed to decode old CapturedState JSON during migration: {e}\n")
            return

        doc = snapshot_obj.Document
        captured_objs = []
        captured_placements = []
        captured_visibilities = []

        for part_fullname, part_state in state_data.items():
            part = doc.getObject(part_fullname)
            if not part:
                continue

            captured_objs.append(part)

            # Reconstruct Placement
            if "placement" in part_state:
                pos = part_state["placement"]["pos"]
                rot = part_state["placement"]["rot"]
                placement = App.Placement(App.Vector(*pos), App.Rotation(*rot))
            else:
                placement = getattr(part, "Placement", App.Placement())
            captured_placements.append(placement)

            # Reconstruct Visibility
            visibility = part_state.get("visibility", True)
            if visibility is None:
                visibility = True
            captured_visibilities.append(bool(visibility))

        snapshot_obj.Components = captured_objs
        snapshot_obj.Placements = captured_placements
        snapshot_obj.Visibilities = captured_visibilities

        # Clean up legacy property
        try:
            snapshot_obj.removeProperty("CapturedState")
            App.Console.PrintLog("Successfully migrated snapshot properties to list-based structures.\n")
        except Exception as e:
            App.Console.PrintWarning(f"Could not remove legacy CapturedState property: {e}\n")
            # Fallback in case of restriction
            snapshot_obj.CapturedState = ""


class ViewProviderSnapshot:
    """
    The Python proxy for the Snapshot ViewProvider object.
    It handles the double-click event to trigger the state restoration.
    """

    def __init__(self, vp_obj):
        vp_obj.Proxy = self
        self.Object = vp_obj.Object

    def getIcon(self):
        return ":/icons/Std_ViewScreenShot.svg"

    def doubleClicked(self, vp_obj):
        """This is the core function to restore the assembly state."""
        snapshot_obj = vp_obj.Object
        if not snapshot_obj or not hasattr(snapshot_obj, "Proxy"):
            return False

        if Gui.Control.activeDialog():
            App.Console.PrintError("Cannot restore snapshot while a task is active.\n")
            return False

        Gui.ActiveDocument.openCommand(
            translate("Assembly_Snapshot", "Restore Snapshot") + " '" + snapshot_obj.Label + "'"
        )
        try:
            snapshot_obj.Proxy.restoreState(snapshot_obj)
        except Exception as e:
            App.Console.PrintError(f"Failed to restore snapshot: {e}\n")
            Gui.ActiveDocument.abortCommand()
            return False

        Gui.ActiveDocument.commitCommand()

        return True

    def attach(self, vp_obj):
        """Called when the view provider is attached to the object."""
        pass

    def dumps(self):
        return None

    def loads(self, state):
        return None


if App.GuiUp:
    Gui.addCommand("Assembly_CreateSnapshot", CommandCreateSnapshot())
