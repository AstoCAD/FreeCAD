# SPDX-License-Identifier: LGPL-2.1-or-later

"""Flight, component-group, and view-provider proxies."""

import math
from importlib import import_module

import FreeCAD


QT_TRANSLATE_NOOP = FreeCAD.Qt.QT_TRANSLATE_NOOP
translate = FreeCAD.Qt.translate

from .geometry_core import landings_turn_square
from .object_utils import (
    _add_property,
    _global_component_shape,
    _is_circular_flight,
    _is_landing_flight,
    _quantity_value,
    StairInputs,
    get_flights,
    has_square_landings,
    link_unlinked_side_lengths,
    sync_circular_radii,
    sync_flight_side_lengths,
    turns_at_flight,
    undo_type_change,
)

class FlightProxy:
    """Stores the dimensions and turn direction of one stair flight."""

    Type = "Flight"

    def __init__(self, obj, stair=None):
        self._updating = True
        obj.Proxy = self
        self.set_properties(obj)
        if stair:
            obj.StairName = stair.Name
        self._updating = False

    def set_properties(self, obj):
        _add_property(
            obj,
            "App::PropertyString",
            "StairName",
            "Flight",
            "The internal name of the owning stair",
            editor_mode=2,
        )
        added = _add_property(
            obj,
            "App::PropertyEnumeration",
            "FlightType",
            "Flight",
            "The flight geometry type",
        )
        flight_type = "Straight" if added else str(obj.FlightType)
        flight_types = [
            "Straight",
            "Circular",
            "Straight landing",
            "Circular landing",
        ]
        obj.FlightType = flight_types
        obj.FlightType = (
            flight_type if flight_type in flight_types else "Straight"
        )
        for side in ("Left", "Right"):
            property_name = f"{side}StringerType"
            added = _add_property(
                obj,
                "App::PropertyEnumeration",
                property_name,
                "Stringers",
                "The stringer type on this side of this flight",
            )
            current_type = (
                "None" if added else str(getattr(obj, property_name))
            )
            if current_type == "Cut stringer":
                current_type = "Notched stringer"
            stringer_types = [
                "None",
                "Housed stringer",
                "Notched stringer",
            ]
            setattr(obj, property_name, stringer_types)
            setattr(
                obj,
                property_name,
                current_type
                if current_type in stringer_types
                else "None",
            )
            _add_property(
                obj,
                "App::PropertyBool",
                f"{side}HandrailEnabled",
                "Handrails",
                f"Create a handrail on the {side.lower()} side of this flight",
                False,
            )
        _add_property(
            obj, "App::PropertyLength", "LeftLength", "Flight", "Left-side length", 3500.0
        )
        _add_property(
            obj, "App::PropertyLength", "RightLength", "Flight", "Right-side length", 3500.0
        )
        _add_property(
            obj,
            "App::PropertyLength",
            "Width",
            "Flight",
            "Overall flight width; a wooden stair's stringers and handrail posts stand within it",
            1000.0,
        )
        _add_property(
            obj,
            "App::PropertyLength",
            "InnerRadius",
            "Flight",
            "Inner radius of a circular flight",
            500.0,
        )
        _add_property(
            obj,
            "App::PropertyLength",
            "OuterRadius",
            "Flight",
            "Outer radius of a circular flight",
            1500.0,
        )
        _add_property(
            obj,
            "App::PropertyAngle",
            "Angle",
            "Flight",
            "Turn angle or circular-flight sweep angle",
            0.0,
        )
        added = _add_property(
            obj,
            "App::PropertyEnumeration",
            "Rotation",
            "Flight",
            "Direction of the turn into this flight",
        )
        if added:
            obj.Rotation = ["Left", "Right"]
        added = _add_property(
            obj,
            "App::PropertyEnumeration",
            "TurnType",
            "Flight",
            "How the turn into this flight is resolved",
        )
        if added:
            obj.TurnType = ["Herse balancing", "Landing"]
        _add_property(
            obj,
            "App::PropertyPercent",
            "WindingLocal",
            "Winding",
            "Winding adjustment for steps nearest the inner corner",
            50,
        )
        _add_property(
            obj,
            "App::PropertyPercent",
            "WindingDistant",
            "Winding",
            "Winding adjustment for steps farther from the inner corner",
            50,
        )
        _add_property(
            obj,
            "App::PropertyAngle",
            "StartAngle",
            "Flight",
            "Angle of the stair footprint's start edge",
            0.0,
        )
        _add_property(
            obj,
            "App::PropertyAngle",
            "EndAngle",
            "Flight",
            "Angle of the stair footprint's end edge",
            0.0,
        )
        added = _add_property(
            obj,
            "App::PropertyEnumeration",
            "EntryDirection",
            "Flight",
            "Direction from which the user enters the stair",
        )
        if added:
            obj.EntryDirection = ["Straight", "From left", "From right"]
        added = _add_property(
            obj,
            "App::PropertyEnumeration",
            "ExitDirection",
            "Flight",
            "Direction in which the user leaves the stair",
        )
        if added:
            obj.ExitDirection = ["Straight", "To left", "To right"]
        _add_property(
            obj,
            "App::PropertyLength",
            "ExitWidth",
            "Flight",
            "Length of side a turned exit opens onto, along which the last riser "
            "runs; the flight width when 0",
        )
        _add_property(
            obj,
            "App::PropertyInteger",
            "NumberOfTreads",
            "Flight check",
            "The number of manufactured treads assigned to this flight",
            editor_mode=1,
        )
        _add_property(
            obj,
            "App::PropertyLength",
            "TreadWidth",
            "Flight check",
            "The computed going in this flight",
            editor_mode=1,
        )
        self._update_dimension_visibility(obj)

    @staticmethod
    def _update_dimension_visibility(obj):
        circular = _is_circular_flight(obj)
        for name in ("LeftLength", "RightLength"):
            obj.setEditorMode(name, 2 if circular else 0)
        for name in ("InnerRadius", "OuterRadius"):
            obj.setEditorMode(name, 0 if circular else 2)
        if "ExitWidth" in obj.PropertiesList:
            turned_exit = (
                str(obj.FlightType) == "Straight" and str(obj.ExitDirection) != "Straight"
            )
            obj.setEditorMode("ExitWidth", 0 if turned_exit else 2)

    def _ignores_changes(self, obj):
        return (
            getattr(self, "_updating", False)
            or FreeCAD.isRestoring()
            or obj.Document.Transacting
        )

    def onBeforeChange(self, obj, prop):
        if prop in {"FlightType", "Angle"} and not self._ignores_changes(obj):
            if prop == "FlightType":
                self._type_before = str(obj.FlightType)
            stair = obj.Document.getObject(getattr(obj, "StairName", ""))
            self._square_before = has_square_landings(get_flights(stair)) if stair else True

    def onChanged(self, obj, prop):
        if self._ignores_changes(obj):
            return
        if prop == "FlightType":
            self._follow_type_change(obj)
        else:
            self._follow_change(obj, prop)

    def _follow_type_change(self, obj):
        """Rebuild the stair with the flight's new type, or take the stair
        back to the type before if it cannot be built."""

        flight_type = str(obj.FlightType)
        # Only touched, the flight has none.
        type_before = self.__dict__.pop("_type_before", flight_type)
        if flight_type == type_before:
            return
        stair = obj.Document.getObject(obj.StairName)
        if obj not in get_flights(stair):
            self._follow_change(obj, "FlightType", type_before)
            return
        inputs = StairInputs(stair, (obj, "FlightType", type_before))
        try:
            self._follow_change(obj, "FlightType", type_before)
        except Exception as error:
            # Raised here it would end in the report view too: no macro
            # setting a property gets the errors of its onChanged().
            undo_type_change(inputs, obj, flight_type, error)

    def _follow_change(self, obj, prop, type_before=None):
        """Bring the flight and its neighbours in line with a changed
        property, and rebuild the stair. ``type_before`` is the type the
        flight had when that is what changed."""

        geometry_properties = {
            "FlightType",
            "LeftLength",
            "RightLength",
            "Width",
            "InnerRadius",
            "OuterRadius",
            "Angle",
            "Rotation",
            "TurnType",
            "WindingLocal",
            "WindingDistant",
            "StartAngle",
            "EndAngle",
            "EntryDirection",
            "ExitDirection",
            "ExitWidth",
        }
        stringer_properties = {
            "LeftStringerType",
            "RightStringerType",
        }
        handrail_properties = {
            "LeftHandrailEnabled",
            "RightHandrailEnabled",
        }
        if (
            prop in geometry_properties
            or prop in stringer_properties
            or prop in handrail_properties
        ):
            stair = obj.Document.getObject(obj.StairName)
            if stair and getattr(stair, "Proxy", None):
                flights = get_flights(stair)
                if prop == "ExitDirection":
                    self._update_dimension_visibility(obj)
                if prop in geometry_properties and prop == "FlightType":
                    self._update_dimension_visibility(obj)
                    if _is_circular_flight(obj) or _is_landing_flight(obj):
                        directions = ("Straight", "Straight")
                        if (
                            type_before == "Straight"
                            and str(obj.FlightType) == "Straight landing"
                            and obj in flights
                        ):
                            directions = turns_at_flight(stair, obj)
                        self._updating = True
                        try:
                            obj.Angle = 90.0
                            obj.StartAngle = 0.0
                            obj.EndAngle = 0.0
                            obj.EntryDirection, obj.ExitDirection = directions
                        finally:
                            self._updating = False
                    elif (
                        type_before == "Straight landing"
                        and landings_turn_square([(type_before, _quantity_value(obj.Angle))])
                        and has_square_landings(flights)
                    ):
                        # Those were the landing's; the flights' rotations
                        # say the turns again.
                        self._updating = True
                        try:
                            obj.EntryDirection = obj.ExitDirection = "Straight"
                        finally:
                            self._updating = False
                if prop in geometry_properties and prop in {
                    "InnerRadius",
                    "OuterRadius",
                }:
                    sync_circular_radii(obj, prop)
                elif (
                    prop in geometry_properties
                    and _is_circular_flight(obj)
                    and prop in {"FlightType", "Width"}
                ):
                    sync_circular_radii(obj)
                elif prop in geometry_properties and prop in {
                    "LeftLength",
                    "RightLength",
                }:
                    sync_flight_side_lengths(stair, obj, prop)
                elif prop in geometry_properties and prop in {
                    "StartAngle",
                    "EndAngle",
                }:
                    sync_flight_side_lengths(stair, obj, "LeftLength")
                elif prop in geometry_properties and prop in {
                    "FlightType",
                    "Width",
                    "Angle",
                    "Rotation",
                }:
                    sync_flight_side_lengths(stair, obj)
                if prop in geometry_properties and prop in {
                    "FlightType",
                    "Width",
                    "Angle",
                    "Rotation",
                } and obj in flights:
                    index = flights.index(obj)
                    if index:
                        sync_flight_side_lengths(stair, flights[index - 1])
                    if index + 1 < len(flights):
                        sync_flight_side_lengths(stair, flights[index + 1])
                    if prop in {"FlightType", "Angle"} and has_square_landings(
                        flights
                    ) != getattr(self, "_square_before", True):
                        # That concerns the flights beside every landing.
                        link_unlinked_side_lengths(stair, flights)
                stair.Proxy.rebuild(stair, allow_structure_changes=True)

    def onDocumentRestored(self, obj):
        self._updating = True
        self.set_properties(obj)
        self._updating = False

    def dumps(self):
        return None

    def loads(self, state):
        self._updating = False


class ComponentGroupProxy:
    """Marks a generated component group and links it to its stair."""

    Type = "StairDesignerComponentGroup"

    def getIfcShape(self, obj):
        return _global_component_shape(obj.Group)

    def __init__(self, obj, stair=None, section="stairs"):
        obj.Proxy = self
        self.Section = section
        _add_property(
            obj,
            "App::PropertyString",
            "StairName",
            "Stair Designer",
            "The internal name of the owning stair",
            stair.Name if stair else "",
            editor_mode=2,
        )
        _add_property(
            obj,
            "App::PropertyString",
            "PanelSection",
            "Stair Designer",
            "The task panel opened for this group",
            section,
            editor_mode=2,
        )
        self._set_ifc_properties(obj)

    def _set_ifc_properties(self, obj):
        if self.Section == "handrails":
            _add_property(
                obj, "App::PropertyString", "IfcType", "BIM", "The IFC entity type", "Railing"
            )

    def onDocumentRestored(self, obj):
        self.Section = getattr(obj, "PanelSection", "stairs")
        self._set_ifc_properties(obj)

    def dumps(self):
        return self.Section

    def loads(self, state):
        self.Section = state or "stairs"


def walking_line_stretches(points, counts, goings):
    """Return each step's stretch of the walking line, as its points and
    going, from the stair's ``WalkingLinePoints``, ``WalkingLineCounts``
    and ``WalkingLineGoings``; a step with less than two points has none.

    The stair sets the three properties one after the other, and a document
    restores them so: in between, the counts are those of another line than
    the points. Nothing is returned until they agree.
    """

    points, counts, goings = list(points), list(counts), list(goings)
    if len(counts) != len(goings) or sum(counts) != len(points) or min(counts, default=0) < 0:
        return []
    stretches = []
    start = 0
    for count, going in zip(counts, goings):
        if count >= 2:
            stretches.append((points[start : start + count], going))
        start += count
    return stretches


# What the walking line's dimensions measure, and the stair's properties
# holding it: a step's going, nosing to nosing, or its depth, from its
# nosing to the riser at its back.
WALKING_LINE_MEASURES = {
    "Going": ("WalkingLinePoints", "WalkingLineCounts", "WalkingLineGoings"),
    "Tread depth": ("WalkingLineDepthPoints", "WalkingLineDepthCounts", "WalkingLineDepths"),
}


def walking_line_dimension(stretch):
    """Return how a step's ``stretch`` of the walking line, its points, is
    dimensioned: ``("Distance", start, end)`` where it runs straight,
    ``("Arc", centre, start, end)`` where it turns, as plan points.

    The arc passes through the stretch's ends and the middle of its length,
    and runs counter-clockwise from ``start`` to ``end``, as an arc length
    is drawn.
    """

    points = [(point.x, point.y) for point in stretch]
    first, last = points[0], points[-1]
    lengths = [math.dist(a, b) for a, b in zip(points, points[1:])]
    half = sum(lengths) / 2.0
    middle = last
    for (a, b), length in zip(zip(points, points[1:]), lengths):
        if half <= length and length > 1e-9:
            ratio = half / length
            middle = (a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio)
            break
        half -= length
    chord = math.dist(first, last)
    # Twice the area of the triangle of the three points: its sign is the
    # way the stretch turns, and it gives the middle's distance off the chord.
    turn = (middle[0] - first[0]) * (last[1] - first[1]) - (middle[1] - first[1]) * (
        last[0] - first[0]
    )
    if chord < 1e-6 or abs(turn) / chord < 0.5:
        return "Distance", first, last
    ax, ay = first
    bx, by = middle
    cx, cy = last
    scale = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    squares = [x * x + y * y for x, y in (first, middle, last)]
    centre = (
        (squares[0] * (by - cy) + squares[1] * (cy - ay) + squares[2] * (ay - by)) / scale,
        (squares[0] * (cx - bx) + squares[1] * (ax - cx) + squares[2] * (bx - ax)) / scale,
    )
    # A stretch turning right runs clockwise: its arc starts at its end.
    start, end = (first, last) if turn > 0.0 else (last, first)
    return "Arc", centre, start, end


class ViewProviderStair:
    """View provider for the Stair Designer root object."""

    def __init__(self, vobj):
        if not vobj.hasExtension(
            "Gui::ViewProviderGeoFeatureGroupExtensionPython"
        ):
            vobj.addExtension(
                "Gui::ViewProviderGeoFeatureGroupExtensionPython"
            )
        vobj.Proxy = self
        self.Object = vobj.Object

    def attach(self, vobj):
        self.Object = vobj.Object
        self.walking_line = None
        if "ShowWalkingLine" not in vobj.PropertiesList:
            vobj.addProperty(
                "App::PropertyBool",
                "ShowWalkingLine",
                "Stair",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "Shows the walking line on the steps, with each step's going along it",
                ),
                locked=True,
            )
        if "WalkingLineMeasure" not in vobj.PropertiesList:
            vobj.addProperty(
                "App::PropertyEnumeration",
                "WalkingLineMeasure",
                "Stair",
                QT_TRANSLATE_NOOP(
                    "App::Property",
                    "What the walking line shows of each step: its going, from its nosing "
                    "to the next one, or its depth, from its nosing to the riser at its back",
                ),
                locked=True,
            )
            vobj.WalkingLineMeasure = list(WALKING_LINE_MEASURES)
        self._show_walking_line(vobj.Object)

    def onChanged(self, vobj, prop):
        # Only the view: the stair is not rebuilt.
        if prop in ("ShowWalkingLine", "WalkingLineMeasure"):
            self._show_walking_line(vobj.Object)

    def updateData(self, obj, prop):
        if any(prop in names for names in WALKING_LINE_MEASURES.values()):
            self._show_walking_line(obj)

    def _show_walking_line(self, obj):
        """Dimension each step along the walking line, on the step: its
        going or its depth, as the view is set, straight or round a turn."""

        vobj = getattr(obj, "ViewObject", None)
        if vobj is None or not FreeCAD.GuiUp:
            return
        from pivy import coin

        node = getattr(self, "walking_line", None)
        if node is None:
            node = coin.SoSeparator()
            vobj.Annotation.addChild(node)
            self.walking_line = node
        node.removeAllChildren()
        if not getattr(vobj, "ShowWalkingLine", False):
            return
        measure = str(getattr(vobj, "WalkingLineMeasure", "Going"))
        names = WALKING_LINE_MEASURES.get(measure, WALKING_LINE_MEASURES["Going"])
        stretches = walking_line_stretches(*(getattr(obj, name, []) for name in names))
        label_type = coin.SoType.fromName("SoDatumLabel")
        if not stretches or label_type.isBad():
            return
        for stretch, length in stretches:
            step = coin.SoSeparator()
            # Just above the step's top, the dimension on its plane.
            lift = coin.SoTranslation()
            lift.translation = (0.0, 0.0, stretch[0].z + 2.0)
            step.addChild(lift)
            # The dimension alone draws the stretch: its line and arrows.
            kind, *points = walking_line_dimension(stretch)
            label = label_type.createInstance()
            if kind == "Arc":
                label.datumtype = 7  # Arc length: centre, start, end
                # Drawn on the arc itself, not beside it.
                label.param1 = math.dist(points[0], points[1])
            else:
                label.datumtype = 1  # Distance, aligned
                label.param1 = 0.0
            label.param2 = 0.0
            label.pnts.setValues([coin.SbVec3f(x, y, 0.0) for x, y in points])
            label.string = FreeCAD.Units.Quantity(length, FreeCAD.Units.Length).UserString
            label.textColor = (0.9, 0.1, 0.1)
            label.size = 14
            label.lineWidth = 1
            step.addChild(label)
            node.addChild(step)

    def getIcon(self):
        import_module("Arch_rc")

        return ":/icons/Arch_Stairs_Tree.svg"

    def getTransactionText(self):
        return QT_TRANSLATE_NOOP("Command", "Edit Stair Designer")

    def doubleClicked(self, vobj):
        if FreeCAD.GuiUp:
            import FreeCADGui

            FreeCADGui.ActiveDocument.setEdit(vobj.Object.Name, 0)
        return True

    def setEdit(self, vobj, mode):
        if mode != 0:
            return None
        import FreeCADGui

        task_panel = import_module("stairdesigner.taskpanel").StairDesignerTaskPanel

        if not FreeCADGui.Control.activeDialog():
            # The stair left highlighted would hide the parts being edited.
            FreeCADGui.Selection.clearSelection()
            FreeCADGui.Control.showDialog(task_panel(vobj.Object))
        return True

    def unsetEdit(self, vobj, mode):
        if mode != 0:
            return None
        import FreeCADGui

        FreeCADGui.Control.closeDialog()
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None


class ViewProviderComponentGroup:
    """Opens the Stair Designer on the component group's tab."""

    def __init__(self, vobj):
        vobj.Proxy = self
        self.Object = vobj.Object

    def attach(self, vobj):
        self.Object = vobj.Object

    def getIcon(self):
        import_module("Arch_rc")

        return {
            "handrails": ":/icons/Arch_Handrail_Tree.svg",
            "stringers": ":/icons/Arch_Stringer_Tree.svg",
        }.get(
            getattr(self.Object, "PanelSection", "stairs"),
            ":/icons/Arch_Stairs_Tree.svg",
        )

    def getTransactionText(self):
        return QT_TRANSLATE_NOOP("Command", "Edit Stair Designer component")

    def doubleClicked(self, vobj):
        if FreeCAD.GuiUp:
            import FreeCADGui

            FreeCADGui.ActiveDocument.setEdit(vobj.Object.Name, 0)
        return True

    def setEdit(self, vobj, mode):
        if mode != 0:
            return None
        import FreeCADGui

        task_panel = import_module("stairdesigner.taskpanel").StairDesignerTaskPanel

        stair = vobj.Object.Document.getObject(vobj.Object.StairName)
        if stair and not FreeCADGui.Control.activeDialog():
            FreeCADGui.Selection.clearSelection()
            section = getattr(vobj.Object, "PanelSection", "stairs")
            FreeCADGui.Control.showDialog(
                task_panel(
                    stair,
                    edit_object=vobj.Object,
                    active_section=section,
                )
            )
        return True

    def unsetEdit(self, vobj, mode):
        if mode != 0:
            return None
        import FreeCADGui

        FreeCADGui.Control.closeDialog()
        return True

    def dumps(self):
        return None

    def loads(self, state):
        return None
