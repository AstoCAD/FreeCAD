# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileCopyrightText: 2023 Ondsel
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

import FreeCAD as App
import Part
import PartDesign
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from PySide import QtCore

import UtilsAssembly
import JointObject


def _msg(text, end="\n"):
    """Write messages to the console including the line ending."""
    App.Console.PrintMessage(text + end)


class AssemblyTestBase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        """setUpClass()...
        This method is called upon instantiation of this test class.  Add code and objects here
        that are needed for the duration of the test() methods in this class.  In other words,
        set up the 'global' test environment here; use the `setUp()` method to set up a 'local'
        test environment.
        This method does not have access to the class `self` reference, but it
        is able to call static methods within this same class.
        """
        pass

    @classmethod
    def tearDownClass(cls):
        """tearDownClass()...
        This method is called prior to destruction of this test class.  Add code and objects here
        that cleanup the test environment after the test() methods in this class have been executed.
        This method does not have access to the class `self` reference.  This method
        is able to call static methods within this same class.
        """
        pass

    # Setup and tear down methods called before and after each unit test
    def setUp(self):
        """setUp()...
        This method is called prior to each `test()` method.  Add code and objects here
        that are needed for multiple `test()` methods.
        """
        doc_name = self.__class__.__name__
        if App.ActiveDocument:
            if App.ActiveDocument.Name != doc_name:
                App.newDocument(doc_name)
        else:
            App.newDocument(doc_name)
        App.setActiveDocument(doc_name)
        self.doc = App.ActiveDocument

        self.assembly = App.ActiveDocument.addObject("Assembly::AssemblyObject", "Assembly")
        if self.assembly:
            self.jointgroup = self.assembly.newObject("Assembly::JointGroup", "Joints")

        _msg("  Temporary document '{}'".format(self.doc.Name))

    def tearDown(self):
        """tearDown()...
        This method is called after each test() method. Add cleanup instructions here.
        Such cleanup instructions will likely undo those in the setUp() method.
        """
        App.closeDocument(self.doc.Name)


class TestCore(AssemblyTestBase):
    def _check_export_asmt_path(self, filename="ordinary.asmt", native_path=False):
        import CommandExportASMT

        self.assembly.newObject("Part::Box", "Component")
        self.doc.recompute()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / filename
            picker_path = str(path) if native_path else path.as_posix()
            recorded = []
            with (
                patch.object(
                    CommandExportASMT.UtilsAssembly, "activeAssembly", return_value=self.assembly
                ),
                patch.object(
                    CommandExportASMT.QFileDialog, "getSaveFileName", return_value=(picker_path, "")
                ),
                patch.object(CommandExportASMT.Gui, "doCommand", side_effect=recorded.append),
            ):
                CommandExportASMT.CommandExportASMT().Activated()
            self.assertEqual(len(recorded), 2)
            namespace = {"App": App, "UtilsAssembly": CommandExportASMT.UtilsAssembly}
            with patch.object(
                CommandExportASMT.UtilsAssembly, "activeAssembly", return_value=self.assembly
            ):
                try:
                    command = compile("\n".join(recorded), "<Export ASMT command>", "exec")
                except SyntaxError as error:
                    self.fail(f"Export command cannot represent the selected file path: {error}")
                exec(command, namespace)
            self.assertTrue(path.is_file(), f"Selected output file was not created: {picker_path!r}")
            self.assertTrue(path.read_text(encoding="utf-8").startswith("OndselSolver\nAssembly\n"))

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    def test_export_asmt_forward_slash_path(self):
        self._check_export_asmt_path()

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    def test_export_asmt_apostrophe_filename(self):
        self._check_export_asmt_path("component's export.asmt")

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    def test_export_asmt_unicode_filename(self):
        for filename in ("Pi\u00e8ce.asmt", "\u6f22\u5b57.asmt"):
            with self.subTest(filename=ascii(filename)):
                self._check_export_asmt_path(filename)

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    @unittest.skipUnless(os.sep == "\\", "Requires Windows native path separators")
    def test_export_asmt_windows_native_backslash_path(self):
        self._check_export_asmt_path(native_path=True)

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    @unittest.skipIf(os.name == "nt", "Double quotes are not valid Windows file-name characters")
    def test_export_asmt_posix_quoted_filename(self):
        self._check_export_asmt_path('component "quoted".asmt')

    @unittest.skipIf(not App.GuiUp, "Export command tests require FreeCAD GUI mode")
    def test_export_asmt_cancel_does_not_record_or_export(self):
        import CommandExportASMT

        with (
            patch.object(
                CommandExportASMT.UtilsAssembly, "activeAssembly", return_value=self.assembly
            ),
            patch.object(CommandExportASMT.QFileDialog, "getSaveFileName", return_value=("", "")),
            patch.object(CommandExportASMT.Gui, "doCommand") as execute,
        ):
            CommandExportASMT.CommandExportASMT().Activated()
        execute.assert_not_called()

    def test_simulation_rejects_non_document_object_arguments(self):
        for value in (None, True, 1, 1.25, "invalid", [], {}, object()):
            with self.subTest(argument_type=type(value).__name__):
                with self.assertRaises(TypeError):
                    self.assembly.generateSimulation(value)

    def _check_origin_only_simulation(self, study_type):
        study = self.doc.addObject(study_type, "Study")
        self.assertEqual(study.Group, [])
        self.assertIsNotNone(self.assembly.Origin)
        self.assertEqual(self.assembly.getComponents(), [])
        # The origin is grounded even without components, so this is a valid
        # empty simulation and must retain the successful return value.
        self.assertEqual(self.assembly.generateSimulation(study), 0)

    def test_simulation_accepts_document_object_group(self):
        self._check_origin_only_simulation("App::DocumentObjectGroup")

    def test_simulation_accepts_python_document_object_group(self):
        self._check_origin_only_simulation("App::DocumentObjectGroupPython")

    def test_simulation_accepts_study_without_group(self):
        # A study without a Group has no motions or contacts; it still runs.
        study = self.doc.addObject("App::FeaturePython", "Study")
        self.assertFalse(hasattr(study, "Group"))
        self.assertEqual(self.assembly.generateSimulation(study), 0)

    def _check_bare_root_datum_grounded(self, type_id):
        datum = self.assembly.newObject(type_id, "RootDatum")
        self.assertIn(datum, self.assembly.Group)
        self.assertFalse(datum.hasExtension("Part::AttachExtension"))
        self.assertTrue(self.assembly.isPartGrounded(datum))
        self.assertTrue(self.assembly.isPartConnected(datum))

    def test_bare_root_coordinate_system_is_grounded(self):
        self._check_bare_root_datum_grounded("App::LocalCoordinateSystem")

    def test_bare_root_point_is_grounded(self):
        self._check_bare_root_datum_grounded("App::Point")

    def test_bare_root_line_is_grounded(self):
        self._check_bare_root_datum_grounded("App::Line")

    def test_bare_root_plane_is_grounded(self):
        self._check_bare_root_datum_grounded("App::Plane")

    def test_part_coordinate_system_grounding_respects_attachment(self):
        support = self.assembly.newObject("Part::Box", "AttachmentSupport")
        self.doc.recompute()
        datum = self.assembly.newObject("Part::LocalCoordinateSystem", "RootLCS")
        self.assertTrue(datum.hasExtension("Part::AttachExtension"))
        self.assertEqual(datum.MapMode, "Deactivated")
        placement_status = datum.getPropertyStatus("Placement")
        self.assertTrue(self.assembly.isPartGrounded(datum))
        self.assertTrue(self.assembly.isPartConnected(datum))
        self.assertEqual(datum.getPropertyStatus("Placement"), placement_status)

        datum.AttachmentSupport = [(support, ["Face1"])]
        datum.MapMode = "FlatFace"
        datum.recompute()
        self.assertEqual(datum.MapMode, "FlatFace")
        placement_status = datum.getPropertyStatus("Placement")
        self.assertFalse(self.assembly.isPartGrounded(datum))
        self.assertFalse(self.assembly.isPartConnected(datum))
        self.assertEqual(datum.getPropertyStatus("Placement"), placement_status)

    def _make_grounding_body(self, name, linked=False):
        body = self.doc.addObject("PartDesign::Body", name + "Body")
        tip = body.newObject("PartDesign::Feature", name + "Tip")
        tip.Shape = Part.makeBox(3, 4, 5)
        body.Tip = tip
        self.doc.recompute()
        self.assertFalse(body.Shape.isNull())
        if linked:
            component = self.assembly.newObject("App::Link", name + "Link")
            component.setLink(body)
        else:
            self.assembly.addObject(body)
            component = body
        return component

    def _check_ordinary_component_grounding(self, linked=False):
        component = self._make_grounding_body("Grounded", linked)
        other = self._make_grounding_body("Free", linked)
        self.assertFalse(self.assembly.isPartGrounded(component))
        self.assertFalse(self.assembly.isPartGrounded(other))
        ground = self.jointgroup.newObject("App::FeaturePython", "Ground")
        JointObject.GroundedJoint(ground, component)
        self.assertTrue(self.assembly.isPartGrounded(component))
        self.assertTrue(self.assembly.isPartConnected(component))
        self.assertFalse(self.assembly.isPartGrounded(other))

    def test_body_grounding_control(self):
        self._check_ordinary_component_grounding()

    def test_linked_body_grounding_control(self):
        self._check_ordinary_component_grounding(linked=True)

    def test_undo_of_deleting_grounded_primitive_keeps_it_grounded(self):
        """Undo restores the attachment properties of a deleted Part primitive. That must
        not unlock its placement, or the next solve deletes the grounded joint."""
        self.doc.UndoMode = 1
        grounded = self.assembly.newObject("Part::Box", "GroundedBox")
        self.doc.recompute()
        ground = self.jointgroup.newObject("App::FeaturePython", "Ground")
        JointObject.GroundedJoint(ground, grounded)
        ground_name = ground.Name

        self.doc.openTransaction("Delete grounded part")
        self.doc.removeObject(grounded.Name)
        self.doc.commitTransaction()
        self.doc.undo()

        grounded = self.doc.getObject("GroundedBox")
        self.assertIn("ReadOnly", grounded.getPropertyStatus("Placement"))
        self.assertEqual(self.assembly.solve(), 0)
        self.assertIsNotNone(self.doc.getObject(ground_name))
        self.assertTrue(self.assembly.isPartGrounded(grounded))

    def test_body_contained_bare_coordinate_system_is_not_root_grounded(self):
        body = self._make_grounding_body("Component")
        datum = body.newObject("App::LocalCoordinateSystem", "BodyLCS")
        self.assertEqual(datum.getParentGeoFeatureGroup(), body)
        self.assertNotIn(datum, self.assembly.Group)
        self.assertFalse(datum.hasExtension("Part::AttachExtension"))
        self.assertFalse(self.assembly.isPartGrounded(body))
        self.assertFalse(self.assembly.isPartGrounded(datum))

    def _check_generated_property_strings(self, value, enumeration=False):
        source = self.doc.addObject("App::FeaturePython", "RecordedObject")
        source.addProperty("App::PropertyString", "Text")
        source.addProperty("App::PropertyEnumeration", "Choice")
        source.Choice = ["Initial", value] if enumeration else ["Initial", "Other"]
        source.Choice = value if enumeration else "Other"
        source.Text = value
        source.Label = value
        command = UtilsAssembly.generatePropertySettings(source)

        replay_doc = App.newDocument("AssemblyPropertySettingsReplay")
        try:
            replayed = replay_doc.addObject("App::FeaturePython", source.Name)
            replayed.addProperty("App::PropertyString", "Text")
            replayed.addProperty("App::PropertyEnumeration", "Choice")
            replayed.Choice = source.getEnumerationsOfProperty("Choice")
            replayed.Choice = "Initial"
            exec(compile(command, "<Assembly property settings>", "exec"), {"App": App})
            self.assertEqual(replayed.Text, value)
            self.assertEqual(replayed.Label, value)
            self.assertEqual(replayed.Choice, value if enumeration else "Other")
        finally:
            App.closeDocument(replay_doc.Name)
            App.setActiveDocument(self.doc.Name)

    def test_generated_settings_preserve_ascii_strings(self):
        self._check_generated_property_strings("Ordinary label")

    def test_generated_settings_preserve_unicode_strings(self):
        self._check_generated_property_strings("Café α 测量")

    def test_generated_settings_preserve_quoted_strings(self):
        self._check_generated_property_strings('Part "quoted"')

    def test_generated_settings_preserve_literal_backslash(self):
        self._check_generated_property_strings("C:\\new\\tool")

    def test_generated_settings_preserve_multiline_strings(self):
        self._check_generated_property_strings("First line\nSecond line")

    def test_generated_settings_preserve_quoted_enumeration(self):
        self._check_generated_property_strings('Option "quoted"', enumeration=True)

    def _check_grounded_part_with_assembly_type(self, tag):
        self.assembly.Type = tag
        free = self.assembly.newObject("Part::Box", "Free")
        free.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation())
        grounded = self.assembly.newObject("Part::Box", "Grounded")
        grounded.Placement = App.Placement(App.Vector(10, 20, 30), App.Rotation())
        self.doc.recompute()
        ground = self.jointgroup.newObject("App::FeaturePython", "Ground")
        JointObject.GroundedJoint(ground, grounded)
        self.doc.recompute()
        initial_ground = App.Placement(grounded.Placement)
        self.assertTrue(self.assembly.isPartConnected(grounded))
        self.assertFalse(self.assembly.isPartConnected(free))

        joint = self.jointgroup.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        self.assertEqual(joint.Proxy.getAssembly(joint), self.assembly)
        joint.Proxy.setJointConnectors(
            joint,
            [[free, ["Face6", "Vertex7"]], [grounded, ["Face6", "Vertex7"]]],
        )

        self.assertTrue(grounded.Placement.isSame(initial_ground, 1e-6))

    def test_empty_assembly_type_preserves_grounded_second_reference(self):
        # https://github.com/FreeCAD/FreeCAD/issues/32650 (Type metadata cause).
        self._check_grounded_part_with_assembly_type("")

    def test_canonical_assembly_type_preserves_grounded_second_reference(self):
        self._check_grounded_part_with_assembly_type("Assembly")

    def test_custom_assembly_type_preserves_grounded_second_reference(self):
        self._check_grounded_part_with_assembly_type("Custom assembly metadata")

    def _grounded_box_fixed_to_other(self):
        grounded = self.assembly.newObject("Part::Box", "Grounded")
        grounded.Placement = App.Placement(App.Vector(5, -3, 2), App.Rotation(30, 10, 0))
        other = self.assembly.newObject("Part::Box", "Other")
        other.Placement = grounded.Placement.multiply(
            App.Placement(App.Vector(0, 0, 10), App.Rotation())
        )
        self.doc.recompute()
        ground = self.jointgroup.newObject("App::FeaturePython", "Ground")
        JointObject.GroundedJoint(ground, grounded)
        fixed = self.jointgroup.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(fixed, JointObject.JointTypes.index("Fixed"))
        fixed.Proxy.setJointConnectors(
            fixed, [[grounded, ["Face6", "Vertex7"]], [other, ["Face5", "Vertex1"]]]
        )
        self.assertEqual(self.assembly.solve(), 0)
        return grounded, other

    def test_conflicting_joints_do_not_move_grounded_part(self):
        # https://github.com/FreeCAD/FreeCAD/issues/32650 (redundant constraint cause):
        # removing the redundant equations must never drop the grounding.
        grounded, other = self._grounded_box_fixed_to_other()
        initial = App.Placement(grounded.Placement)

        # The fixed joint makes this distance impossible.
        distance = self.jointgroup.newObject("App::FeaturePython", "Distance")
        JointObject.Joint(distance, JointObject.JointTypes.index("Distance"))
        distance.Distance = 1000
        distance.Proxy.setJointConnectors(
            distance, [[grounded, ["Vertex1", "Vertex1"]], [other, ["Vertex1", "Vertex1"]]]
        )
        self.assembly.solve()

        self.assertTrue(
            grounded.Placement.isSame(initial, 1e-7),
            f"grounded part moved to {grounded.Placement}",
        )

    def test_conflicting_revolutes_do_not_move_grounded_parts(self):
        # A part tied to two grounded parts by revolutes that cannot both be met. The
        # solver iterations diverge before the redundant equations are looked for, and
        # the grounding equations were among those removed at that point.
        first = self.assembly.newObject("Part::Box", "FirstGrounded")
        first.Placement = App.Placement(App.Vector(5, -3, 2), App.Rotation(30, 10, 0))
        second = self.assembly.newObject("Part::Box", "SecondGrounded")
        second.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation(0, 0, 180))
        moving = self.assembly.newObject("Part::Box", "Moving")
        moving.Placement = App.Placement(App.Vector(30, 30, 30), App.Rotation(5, 6, 7))
        self.doc.recompute()
        for name, part in (("FirstGround", first), ("SecondGround", second)):
            ground = self.jointgroup.newObject("App::FeaturePython", name)
            JointObject.GroundedJoint(ground, part)
        initial = [App.Placement(first.Placement), App.Placement(second.Placement)]

        for name, part, moving_reference in (
            ("FirstRevolute", first, ["Face5", "Vertex1"]),
            ("SecondRevolute", second, ["Face6", "Vertex7"]),
        ):
            revolute = self.jointgroup.newObject("App::FeaturePython", name)
            JointObject.Joint(revolute, JointObject.JointTypes.index("Revolute"))
            revolute.Proxy.setJointConnectors(
                revolute, [[part, ["Face6", "Vertex7"]], [moving, moving_reference]]
            )
        self.assembly.solve()

        for part, placement in zip((first, second), initial):
            self.assertTrue(
                part.Placement.isSame(placement, 1e-7),
                f"{part.Name} moved to {part.Placement}",
            )

    def test_export_asmt_writes_grounding(self):
        # The ASMT format has no fixed-body flag: the grounding is written as a fixed joint.
        grounded, _other = self._grounded_box_fixed_to_other()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "grounded.asmt"
            self.assembly.exportAsASMT(str(path))
            text = path.read_text(encoding="utf-8")
        self.assertIn(f"marker-{self.doc.Name}#{grounded.Name}", text)
        self.assertIn("FixingMarker", text)

    def _fixed_joint_between_boxes(self):
        grounded = self.assembly.newObject("Part::Box", "Grounded")
        moving = self.assembly.newObject("Part::Box", "Moving")
        moving.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation(10, 20, 30))
        self.doc.recompute()
        ground = self.jointgroup.newObject("App::FeaturePython", "Ground")
        JointObject.GroundedJoint(ground, grounded)
        joint = self.jointgroup.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        refs = [[grounded, ["Face6", "Vertex7"]], [moving, ["Face6", "Vertex7"]]]
        return moving, joint, refs

    def test_undo_restores_joint_with_offset_and_parts(self):
        """Undo, redo and cancel give a joint its properties back one by one. Each offset
        computed the joint and solved the assembly with references that were not restored yet:
        the joint got a wrong placement, and a part could move."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        grounded = refs[0][0]
        joint.Proxy.setJointConnectors(joint, refs)
        joint.Offset1 = App.Placement(App.Vector(1, 2, 3), App.Rotation(20, 0, 0))
        joint.Offset2 = App.Placement(App.Vector(0, 0, 10), App.Rotation(15, 0, 0))
        self.doc.recompute()
        self.doc.UndoMode = 1

        def state():
            return [
                App.Placement(placement)
                for placement in (
                    joint.Placement1,
                    joint.Placement2,
                    grounded.Placement,
                    moving.Placement,
                )
            ]

        def check(expected):
            for name, now, then in zip(("1", "2", "grounded", "moving"), state(), expected):
                self.assertTrue(now.isSame(then, 1e-6), f"{name}: {now} != {then}")

        def change():
            self.doc.openTransaction("References")
            new_refs = [[grounded, ["Face1", "Vertex1"]], [moving, ["Face3", "Vertex5"]]]
            joint.Proxy.setJointConnectors(joint, new_refs)
            joint.Offset2 = App.Placement(App.Vector(5, 0, 0), App.Rotation(0, 30, 0))

        before = state()
        change()
        with self.subTest(end="cancel"):
            self.doc.abortTransaction()
            check(before)
        change()
        self.doc.commitTransaction()
        after = state()
        for _ in range(2):
            with self.subTest(end="undo"):
                self.doc.undo()
                check(before)
            with self.subTest(end="redo"):
                self.doc.redo()
                check(after)

    def test_joint_task_shows_offsets_reset_by_new_references(self):
        """Without Preserve position, picking the references resets the offsets; the task
        panel must then show the reset values, not the ones typed before."""
        _moving, joint, refs = self._fixed_joint_between_boxes()
        task = JointObject.TaskAssemblyCreateJoint.__new__(JointObject.TaskAssemblyCreateJoint)
        QtCore.QObject.__init__(task)
        task.joint = joint
        task.refs = [refs[0]]
        task.activeType = "Part"  # no isolation of the view
        task.blockOffsetRotation = False
        task.jForm = MagicMock()
        task.jForm.preservePosCheckbox.isChecked.return_value = False
        task.updateJoint()
        joint.Offset2 = App.Placement(App.Vector(0, 0, 10), App.Rotation(15, 0, 0))

        task.refs = refs
        task.updateJoint()

        self.assertTrue(joint.Offset2.isIdentity(), str(joint.Offset2))
        task.jForm.offsetSpinbox.setProperty.assert_called_with("rawValue", 0.0)
        task.jForm.rotationSpinbox.setProperty.assert_called_with("rawValue", 0.0)

    def test_without_preserve_position_new_references_reset_the_offsets(self):
        """Without Preserve position the picked elements are joined as they are, dropping the
        offsets computed by a previous pick with Preserve position."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        before = App.Placement(moving.Placement)
        joint.Proxy.setJointConnectors(joint, refs, True)
        self.assertFalse(joint.Offset2.isIdentity())

        joint.Proxy.setJointConnectors(joint, refs[:1])
        joint.Proxy.setJointConnectors(joint, refs)

        self.assertTrue(joint.Offset1.isIdentity(), str(joint.Offset1))
        self.assertTrue(joint.Offset2.isIdentity(), str(joint.Offset2))
        self.assertFalse(moving.Placement.isSame(before, 1e-6))
        jcs1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        jcs2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
        self.assertTrue(jcs1.isSame(jcs2, 1e-6), f"{jcs1} != {jcs2}")

    def test_clearing_second_reference_after_offsets_reset_restores_part(self):
        """Resetting the offsets of a previous pick must not move the part before the joint
        records where to put it back."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        before = App.Placement(moving.Placement)
        joint.Proxy.setJointConnectors(joint, refs, True)
        joint.Proxy.setJointConnectors(joint, refs[:1])
        joint.Proxy.setJointConnectors(joint, refs)
        self.assertTrue(joint.Offset2.isIdentity(), str(joint.Offset2))
        self.assertFalse(moving.Placement.isSame(before, 1e-6))

        joint.Proxy.setJointConnectors(joint, refs[:1])

        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))

    def test_preserve_position_when_reference_is_picked_again(self):
        """Preserve position keeps the part where it is, also when the joint still has the
        offsets computed for a previous pick."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        before = App.Placement(moving.Placement)
        joint.Proxy.setJointConnectors(joint, refs, True)
        offset = App.Placement(joint.Offset2)
        self.assertFalse(offset.isIdentity())
        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))

        joint.Proxy.setJointConnectors(joint, refs[:1], True)
        joint.Proxy.setJointConnectors(joint, refs, True)

        self.assertTrue(joint.Offset2.isSame(offset, 1e-6), str(joint.Offset2))
        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))

    def test_preserve_position_replaces_an_existing_first_offset(self):
        moving, joint, refs = self._fixed_joint_between_boxes()
        before = App.Placement(moving.Placement)
        joint.Proxy.setJointConnectors(joint, refs[:1])
        joint.Offset1 = App.Placement(App.Vector(0, 0, 5), App.Rotation())

        joint.Proxy.setJointConnectors(joint, refs, True)

        self.assertTrue(joint.Offset1.isIdentity(), str(joint.Offset1))
        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))

    def _check_preserve_position_replaces_first_offset(self, joint_type):
        """Preserve position replaces an Offset1 set before without moving the part, also for
        the joints that only the solver places. The new Offset2 was solved with the old Offset1
        before Offset1 was reset, which moved or turned the part."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        joint.JointType = joint_type
        before = App.Placement(moving.Placement)
        joint.Proxy.setJointConnectors(joint, refs[:1])
        joint.Offset1 = App.Placement(App.Vector(3, -7, 5), App.Rotation(25, 35, 15))

        joint.Proxy.setJointConnectors(joint, refs, True)

        self.assertTrue(joint.Offset1.isIdentity(), str(joint.Offset1))
        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))

    def test_preserve_position_replaces_first_offset_of_distance_joint(self):
        self._check_preserve_position_replaces_first_offset("Distance")

    def test_preserve_position_replaces_first_offset_of_parallel_joint(self):
        self._check_preserve_position_replaces_first_offset("Parallel")

    def test_preserve_position_when_moving_part_is_picked_first(self):
        """Picking the moving part first swaps the references; Preserve position must still
        keep the part where it is."""
        moving, joint, refs = self._fixed_joint_between_boxes()
        before = App.Placement(moving.Placement)

        joint.Proxy.setJointConnectors(joint, refs[::-1], True)

        self.assertEqual(joint.Reference2[0], moving)
        self.assertFalse(joint.Offset2.isIdentity())
        self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))
        jcs1 = UtilsAssembly.getJcsGlobalPlc(joint.Placement1, joint.Reference1)
        jcs2 = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
        self.assertTrue(jcs1.isSame(jcs2, 1e-6), f"{jcs1} != {jcs2}")

    def test_clearing_second_reference_restores_part_picked_first(self):
        """Removing the second reference puts the moving part back also when it was picked
        first, so that the references were swapped."""
        for joint_type in ("Fixed", "Revolute", "Angle", "Perpendicular"):
            with self.subTest(joint_type=joint_type):
                grounded = self.assembly.newObject("Part::Box", "Grounded")
                moving = self.assembly.newObject("Part::Box", "Moving")
                moving.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation(10, 20, 30))
                self.doc.recompute()
                ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
                JointObject.GroundedJoint(ground, grounded)
                joint = self.jointgroup.newObject("App::FeaturePython", joint_type)
                JointObject.Joint(joint, JointObject.JointTypes.index(joint_type))
                if joint_type == "Angle":
                    joint.Angle = 30
                before = App.Placement(moving.Placement)
                first = [moving, ["Face6", "Vertex7"]]

                joint.Proxy.setJointConnectors(joint, [first, [grounded, ["Face6", "Vertex7"]]])
                self.assertEqual(joint.Reference2[0], moving)
                self.assertFalse(moving.Placement.isSame(before, 1e-6))
                joint.Proxy.setJointConnectors(joint, [first])

                self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))
                for obj in (joint, ground, moving, grounded):
                    self.doc.removeObject(obj.Name)

    def test_plain_part_matching_still_moves_second_component(self):
        part = self.doc.addObject("App::Part", "OrdinaryPart")
        first = part.newObject("Part::Box", "First")
        second = part.newObject("Part::Box", "Second")
        second.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation())
        self.doc.recompute()
        joint = part.newObject("App::FeaturePython", "Match")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        self.assertIsNone(joint.Proxy.getAssembly(joint))
        joint.Proxy.setJointConnectors(
            joint,
            [[first, ["Face6", "Vertex7"]], [second, ["Face6", "Vertex7"]]],
        )

        self.assertTrue(second.Placement.isSame(first.Placement, 1e-6))

    def test_bom_separates_mirrored_assembly_link_from_regular_one(self):
        """A sub-assembly inserted mirrored (assembly link with a negative Scale) is not
        counted as one more occurrence of the regular sub-assembly."""
        sub = self.doc.addObject("Assembly::AssemblyObject", "SubAssembly")
        sub.newObject("Part::Box", "SubBox")
        regular = self.assembly.newObject("Assembly::AssemblyLink", "Regular")
        regular.LinkedObject = sub
        mirrored = self.assembly.newObject("Assembly::AssemblyLink", "Mirrored")
        mirrored.LinkedObject = sub
        mirrored.Scale = -1
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Quantity"]
        bom.detailSubAssemblies = False

        self.doc.recompute()

        suffix = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Assembly").GetString(
            "BomMirroredSuffix", " (mirrored)"
        )
        self.assertEqual(int(float(bom.get("B2"))), 1)
        self.assertEqual({bom.get("A2"), bom.get("A3")}, {sub.Label, sub.Label + suffix})
        self.assertEqual(int(float(bom.get("B3"))), 1)
        self.assertNotIn("Invalid", bom.State)

    def test_bom_keeps_custom_data_of_mirrored_row(self):
        """Custom column text typed on a mirrored row must survive a BOM refresh."""
        source = self.doc.addObject("Part::Box", "ComponentSource")
        source.Label = "Component"
        regular = self.assembly.newObject("App::Link", "Regular")
        regular.LinkedObject = source
        mirrored = self.assembly.newObject("App::Link", "Mirrored")
        mirrored.LinkedObject = source
        mirrored.Scale = -1
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Quantity", "Notes"]
        self.doc.recompute()

        suffix = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Assembly").GetString(
            "BomMirroredSuffix", " (mirrored)"
        )
        rows = {bom.get("A2"): "2", bom.get("A3"): "3"}
        self.assertEqual(set(rows), {source.Label, source.Label + suffix})
        bom.set("C" + rows[source.Label], "regular note")
        bom.set("C" + rows[source.Label + suffix], "mirrored note")
        bom.touch()
        self.doc.recompute()

        notes = {bom.get("A2"): bom.get("C2"), bom.get("A3"): bom.get("C3")}
        self.assertEqual(
            notes,
            {source.Label: "regular note", source.Label + suffix: "mirrored note"},
        )
        self.assertNotIn("Invalid", bom.State)

    def test_bom_lists_only_components_of_parts(self):
        """Objects used by the expressions of an assembly or a part are not its components."""
        outside = self.doc.addObject("Part::Box", "Outside")
        part = self.assembly.newObject("App::Part", "Part")
        part.newObject("Part::Box", "PartBox")
        part.setExpression(".Placement.Base.x", "Outside.Length")
        self.assembly.setExpression(".Placement.Base.y", "Outside.Width")
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Index", "Name", "Quantity"]
        self.doc.recompute()

        rows = []
        for row in range(2, 10):
            if bom.getContents(f"A{row}"):
                rows.append((bom.get(f"A{row}"), bom.get(f"B{row}")))
        self.assertEqual(rows, [("1", part.Label), ("1.1", "PartBox")])
        self.assertNotIn("Invalid", bom.State)

    def test_bom_keeps_component_labels_as_text(self):
        """Labels that look like numbers, quantities or formulas must be listed verbatim,
        and the custom column text of their rows must survive a BOM refresh."""
        labels = ["007", "1/2", "10 mm", "=1+1", "'quoted"]
        for i, label in enumerate(labels):
            box = self.assembly.newObject("Part::Box", f"Component{i}")
            box.Label = label
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Notes"]
        self.doc.recompute()

        names = [bom.getContents(f"A{row}") for row in range(2, 2 + len(labels))]
        self.assertEqual(names, ["'" + label for label in labels])
        for row in range(2, 2 + len(labels)):
            bom.set(f"B{row}", f"note {row}")
        bom.touch()
        self.doc.recompute()

        names = [bom.getContents(f"A{row}") for row in range(2, 2 + len(labels))]
        self.assertEqual(names, ["'" + label for label in labels])
        notes = [bom.get(f"B{row}") for row in range(2, 2 + len(labels))]
        self.assertEqual(notes, [f"note {row}" for row in range(2, 2 + len(labels))])
        self.assertNotIn("Invalid", bom.State)

    def test_bom_keeps_custom_column_content_as_typed(self):
        """Custom column text that looks like a number, a fraction or a formula stays
        text when the BOM regenerates; numbers and formulas stay what they are."""
        contents = ["'0042", "'1/2", "'=1+1", "12.5", "=2*3"]
        for i in range(len(contents)):
            box = self.assembly.newObject("Part::Box", f"Component{i}")
            box.Label = f"Component {i}"
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Notes"]
        self.doc.recompute()

        rows = range(2, 2 + len(contents))
        for row, content in zip(rows, contents):
            bom.set(f"B{row}", content)
        self.doc.recompute()
        bom.touch()
        self.doc.recompute()

        self.assertEqual(
            [bom.getContents(f"B{row}") for row in rows],
            ["'0042", "'1/2", "'=1+1", "12.5", "=2 * 3"],
        )
        self.assertEqual([bom.get(f"B{row}") for row in rows], ["0042", "1/2", "=1+1", 12.5, 6])
        self.assertNotIn("Invalid", bom.State)

    def test_bom_lists_text_property_values_as_text(self):
        """Property columns list text values (strings, labels, enumerations) as they are,
        even when they look like a number or a formula; numbers and quantities stay numeric."""
        values = [
            ("App::PropertyString", "0042"),
            ("App::PropertyString", "=1+1"),
            ("App::PropertyString", "'quoted"),
            ("App::PropertyEnumeration", "007"),
            ("App::PropertyBool", True),
            ("App::PropertyInteger", 7),
            ("App::PropertyLength", 12.5),
        ]
        for i, (propType, value) in enumerate(values):
            box = self.assembly.newObject("Part::Box", f"Component{i}")
            box.Label = f"00{i}"
            box.addProperty(propType, "PartNumber")
            if propType == "App::PropertyEnumeration":
                box.PartNumber = ["Steel", value]
            box.PartNumber = value
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", ".PartNumber", ".Label"]
        self.doc.recompute()

        rows = range(2, 2 + len(values))
        self.assertEqual(
            [bom.get(f"B{row}") for row in rows],
            ["0042", "=1+1", "'quoted", "007", "True", 7, App.Units.Quantity("12.5 mm")],
        )
        labels = [f"00{i}" for i in range(len(values))]
        self.assertEqual([bom.get(f"C{row}") for row in rows], labels)
        self.assertNotIn("Invalid", bom.State)

    def _check_bom_scale_vector_grouping(self, scale, mirrored, previous_scalar=None):
        source = self.doc.addObject("Part::Box", "VectorScaleComponent")
        source.Label = "Vector scale component"
        normal = self.assembly.newObject("App::Link", "NormalOccurrence")
        normal.setLink(source)
        transformed = self.assembly.newObject("App::Link", "TransformedOccurrence")
        transformed.setLink(source)
        if previous_scalar is not None:
            transformed.Scale = previous_scalar
        transformed.ScaleVector = App.Vector(*scale)
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Quantity"]
        self.doc.recompute()
        self.assertNotIn("Invalid", bom.State)
        self.assertEqual(tuple(transformed.ScaleVector), scale)
        if previous_scalar is not None and len(set(scale)) > 1:
            self.assertEqual(transformed.Scale, previous_scalar)

        rows = sorted(
            (bom.get(cell), int(float(bom.get("B" + cell[1:]))))
            for cell in bom.getNonEmptyCells()
            if cell.startswith("A") and int(cell[1:]) > 1
        )
        suffix = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Assembly").GetString(
            "BomMirroredSuffix", " (mirrored)"
        )
        expected = sorted([(source.Label, 1), (source.Label + suffix, 1)]) if mirrored else [
            (source.Label, 2)
        ]
        self.assertEqual(rows, expected)

    def test_bom_groups_unscaled_occurrences(self):
        self._check_bom_scale_vector_grouping((1.0, 1.0, 1.0), mirrored=False)

    def test_bom_separates_uniform_negative_scale(self):
        self._check_bom_scale_vector_grouping((-1.0, -1.0, -1.0), mirrored=True)

    def test_bom_separates_single_axis_reflection(self):
        self._check_bom_scale_vector_grouping((-1.0, 1.0, 1.0), mirrored=True)

    def test_bom_groups_paired_reflections_despite_stale_negative_scalar(self):
        self._check_bom_scale_vector_grouping(
            (-1.0, -1.0, 1.0), mirrored=False, previous_scalar=-1.0
        )

    def test_bom_counts_link_array_elements(self):
        """Every element of a link array is one occurrence of the linked object."""
        source = self.doc.addObject("Part::Box", "ArraySource")
        source.Label = "Rod"
        group = self.assembly.newObject("App::Link", "LinkGroup")
        group.LinkedObject = source
        group.ElementCount = 3
        generated = self.assembly.newObject("Part::LinkArrayLinear", "Generated")
        generated.LinkedObject = source
        generated.Occurrences = 4
        single = self.assembly.newObject("App::Link", "Single")
        single.LinkedObject = source
        self.doc.recompute()
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Quantity"]
        self.doc.recompute()
        self.assertNotIn("Invalid", bom.State)
        self.assertEqual(generated.ElementCount, 4)
        self.assertEqual(bom.get("A2"), source.Label)
        self.assertEqual(int(float(bom.get("B2"))), 8)
        self.assertNotIn("A3", bom.getNonEmptyCells())

        group.ElementList[1].Suppressed = True
        bom.touch()
        self.doc.recompute()
        self.assertEqual(int(float(bom.get("B2"))), 7)

    def _check_bom_link_array_mirrored_element(self, show_element):
        source = self.doc.addObject("Part::Box", "ArraySource")
        source.Label = "Rod"
        group = self.assembly.newObject("App::Link", "LinkGroup")
        group.LinkedObject = source
        group.ShowElement = True
        group.ElementCount = 3
        self.doc.recompute()
        group.ElementList[1].ScaleVector = App.Vector(-1, 1, 1)
        if not show_element:
            # Collapsing the elements keeps their scales in ScaleList.
            group.ShowElement = False
        self.doc.recompute()
        if not show_element:
            self.assertEqual(len(group.ElementList), 0)
            self.assertEqual(tuple(group.ScaleList[1]), (-1.0, 1.0, 1.0))
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Name", "Quantity"]
        self.doc.recompute()
        self.assertNotIn("Invalid", bom.State)

        rows = sorted(
            (bom.get(cell), int(float(bom.get("B" + cell[1:]))))
            for cell in bom.getNonEmptyCells()
            if cell.startswith("A") and int(cell[1:]) > 1
        )
        suffix = App.ParamGet("User parameter:BaseApp/Preferences/Mod/Assembly").GetString(
            "BomMirroredSuffix", " (mirrored)"
        )
        self.assertEqual(rows, sorted([(source.Label, 2), (source.Label + suffix, 1)]))

    def test_bom_separates_mirrored_element_of_link_array(self):
        self._check_bom_link_array_mirrored_element(show_element=True)

    def test_bom_separates_mirrored_scale_list_entry_of_link_array(self):
        self._check_bom_link_array_mirrored_element(show_element=False)

    def _check_bom_draft_array(self, link_base):
        import Draft

        if link_base:
            source = self.doc.addObject("Part::Box", "WidgetSource")
            source.Label = "Widget"
            base = self.assembly.newObject("App::Link", "WidgetLink")
            base.LinkedObject = source
        else:
            base = self.assembly.newObject("Part::Box", "Widget")
            base.Label = "Widget"
        self.doc.recompute()
        array = Draft.make_ortho_array(
            base,
            v_x=App.Vector(20, 0, 0),
            v_y=App.Vector(0, 20, 0),
            v_z=App.Vector(0, 0, 20),
            n_x=3,
            n_y=1,
            n_z=1,
            use_link=False,
        )
        if array not in self.assembly.Group:
            self.assembly.addObject(array)
        self.doc.recompute()
        self.assertIn(base, self.assembly.Group)
        self.assertEqual(array.Count, 3)
        bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
        bom.columnsNames = ["Index", "Name", "Quantity"]
        self.doc.recompute()
        self.assertNotIn("Invalid", bom.State)

        rows = []
        for row in range(2, 10):
            if bom.getContents(f"A{row}"):
                rows.append(
                    (bom.get(f"A{row}"), bom.get(f"B{row}"), int(float(bom.get(f"C{row}"))))
                )
        # The Base is one of the array's copies, not one more component.
        self.assertEqual(rows, [("1", array.Label, 1), ("1.1", "Widget", 3)])

    def test_bom_lists_draft_array_base_once(self):
        self._check_bom_draft_array(link_base=False)

    def test_bom_lists_linked_part_of_draft_array_link_base(self):
        self._check_bom_draft_array(link_base=True)

    def test_bom_details_part_that_is_draft_array_base(self):
        """The Base of a Draft array has no row of its own, so the array's sub-row is where
        the content of an App::Part Base is listed."""
        import Draft

        holder = self.assembly.newObject("App::Part", "Holder")
        holder.Label = "Holder"
        inner = holder.newObject("Part::Box", "Inner")
        inner.Label = "Inner"
        self.doc.recompute()
        array = Draft.make_ortho_array(
            holder,
            v_x=App.Vector(20, 0, 0),
            v_y=App.Vector(0, 20, 0),
            v_z=App.Vector(0, 0, 20),
            n_x=3,
            n_y=1,
            n_z=1,
            use_link=False,
        )
        if array not in self.assembly.Group:
            self.assembly.addObject(array)
        self.doc.recompute()
        for detail_parts, expected in (
            (True, [("1", array.Label, 1), ("1.1", "Holder", 3), ("1.1.1", "Inner", 1)]),
            (False, [("1", array.Label, 1), ("1.1", "Holder", 3)]),
        ):
            with self.subTest(detail_parts=detail_parts):
                bom = self.assembly.newObject("Assembly::BomObject", "BillOfMaterials")
                bom.columnsNames = ["Index", "Name", "Quantity"]
                bom.detailParts = detail_parts
                self.doc.recompute()
                self.assertNotIn("Invalid", bom.State)
                rows = []
                for row in range(2, 10):
                    if bom.getContents(f"A{row}"):
                        rows.append(
                            (bom.get(f"A{row}"), bom.get(f"B{row}"), int(float(bom.get(f"C{row}"))))
                        )
                self.assertEqual(rows, expected)
                self.doc.removeObject(bom.Name)

    def test_snapshot_restores_remaining_components_after_deletion(self):
        """Deleting a captured component must not shift the other captured states."""
        import CommandCreateSnapshot

        boxes = []
        for i in range(3):
            box = self.assembly.newObject("Part::Box", "Box")
            box.Placement = App.Placement(App.Vector(10 * (i + 1), 0, 0), App.Rotation())
            boxes.append(box)
        self.doc.recompute()
        group = UtilsAssembly.getSnapshotGroup(self.assembly)
        snapshot = group.newObject("App::FeaturePython", "Snapshot")
        CommandCreateSnapshot.Snapshot(snapshot)
        snapshot.SolveOnActivation = False
        self.assertEqual(len(snapshot.Components), 3)
        captured = {box.Name: App.Placement(box.Placement) for box in boxes}

        for box in boxes:
            box.Placement = App.Placement(App.Vector(0, 0, 100), App.Rotation())
        boxes[2].Visibility = False
        self.doc.removeObject(boxes[0].Name)
        self.assertEqual(len(snapshot.Components), 2)
        self.assertEqual(len(snapshot.Placements), 2)
        self.assertEqual(len(snapshot.Visibilities), 2)

        snapshot.Proxy.restoreState(snapshot)
        for box in boxes[1:]:
            with self.subTest(box=box.Name):
                self.assertTrue(box.Placement.isSame(captured[box.Name], 1e-6))
        self.assertTrue(boxes[2].Visibility)

    def test_snapshot_restores_parts_of_flexible_sub_assembly(self):
        """The parts of a flexible sub-assembly move independently, so a snapshot must
        capture them one by one, not the assembly link as a whole."""
        import CommandCreateSnapshot

        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Part::Box", "SubBox1")
        sub.newObject("Part::Box", "SubBox2")
        instance = self.assembly.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = sub
        instance.Rigid = False
        self.doc.recompute()
        parts = [obj for obj in instance.Group if obj.isDerivedFrom("App::Link")]
        self.assertEqual(len(parts), 2)

        group = UtilsAssembly.getSnapshotGroup(self.assembly)
        snapshot = group.newObject("App::FeaturePython", "Snapshot")
        CommandCreateSnapshot.Snapshot(snapshot)
        snapshot.SolveOnActivation = False
        captured = [App.Placement(part.Placement) for part in parts]

        for part in parts:
            part.Placement = App.Placement(App.Vector(50, 0, 0), App.Rotation())
        snapshot.Proxy.restoreState(snapshot)
        for part, placement in zip(parts, captured):
            with self.subTest(part=part.Name):
                self.assertTrue(part.Placement.isSame(placement, 1e-6), part.Placement)

    def test_snapshot_of_sub_assembly_made_rigid_or_flexible(self):
        """The parts of a rigid sub-assembly are placed in it, those of a flexible one in the
        parent assembly. A snapshot made before the change moved them by the placement of the
        sub-assembly a second time."""
        import CommandCreateSnapshot

        sub = self.doc.addObject("Assembly::AssemblyObject", "SnapshotSub")
        sub.newObject("Assembly::JointGroup", "Joints")
        box = sub.newObject("Part::Box", "SnapshotBox")
        box.Placement.Base = App.Vector(1, 2, 3)
        other = self.assembly.newObject("Part::Box", "SnapshotOther")
        instance = self.assembly.newObject("Assembly::AssemblyLink", "SnapshotInstance")
        instance.LinkedObject = sub
        instance.Placement.Base = App.Vector(0, 100, 0)
        self.doc.recompute()
        group = UtilsAssembly.getSnapshotGroup(self.assembly)

        def position():
            part = next(obj for obj in instance.Group if obj.isDerivedFrom("App::Link"))
            shape = Part.getShape(self.assembly, f"{instance.Name}.{part.Name}.")
            return shape.BoundBox.Center

        expected = App.Vector(6, 107, 8)
        for rigid in (True, False):
            with self.subTest(rigid=rigid):
                instance.Rigid = rigid
                self.doc.recompute()
                snapshot = group.newObject("App::FeaturePython", "Snapshot")
                CommandCreateSnapshot.Snapshot(snapshot)
                instance.Rigid = not rigid
                other.Placement.Base = App.Vector(50, 0, 0)
                self.doc.recompute()
                self.assertLess((position() - expected).Length, 1e-6)
                snapshot.Proxy.restoreState(snapshot)
                self.assertLess((position() - expected).Length, 1e-6, position())
                self.assertLess(other.Placement.Base.Length, 1e-6)

    def test_snapshot_links_parts_of_flexible_sub_assembly_globally(self):
        """The parts of a flexible sub-assembly are in its coordinate system, not in the
        one of the snapshot: a local link list reports them as links out of scope at each
        recompute. Snapshots link their components globally, older ones are migrated."""
        import CommandCreateSnapshot

        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Part::Box", "SubBox")
        instance = self.assembly.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = sub
        instance.Rigid = False
        self.assembly.newObject("Part::Box", "TopBox")
        self.doc.recompute()
        group = UtilsAssembly.getSnapshotGroup(self.assembly)

        snapshot = group.newObject("App::FeaturePython", "Snapshot")
        CommandCreateSnapshot.Snapshot(snapshot)
        self.assertEqual(
            snapshot.getTypeIdOfProperty("Components"), "App::PropertyLinkListGlobal"
        )
        names = [obj.Name for obj in snapshot.Components]
        self.assertEqual(len(names), 2)

        # A snapshot saved before the change has a local link list.
        legacy = group.newObject("App::FeaturePython", "LegacySnapshot")
        legacy.addProperty("App::PropertyLinkList", "Components", "Snapshot")
        CommandCreateSnapshot.Snapshot(legacy)
        placements = list(legacy.Placements)
        legacy.Proxy.onDocumentRestored(legacy)
        self.assertEqual(legacy.getTypeIdOfProperty("Components"), "App::PropertyLinkListGlobal")
        self.assertEqual([obj.Name for obj in legacy.Components], names)
        self.assertEqual(len(legacy.Placements), len(placements))
        for placement, expected in zip(legacy.Placements, placements):
            self.assertTrue(placement.isSame(expected, 1e-9))

    def test_component_count_for_link_array(self):
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 3
        array.ShowElement = False
        self.doc.recompute()
        self.assertEqual(len(array.ElementList), 0)
        self.assertEqual(UtilsAssembly.number_of_components_in(self.assembly), 3)

        array.ShowElement = True
        self.doc.recompute()
        self.assertEqual(UtilsAssembly.number_of_components_in(self.assembly), 3)
        array.ElementList[1].Suppressed = True
        self.doc.recompute()
        self.assertEqual(UtilsAssembly.number_of_components_in(self.assembly), 2)
        array.ElementList[1].Suppressed = False
        self.doc.recompute()
        self.assertEqual(UtilsAssembly.number_of_components_in(self.assembly), 3)

    def test_solve_keeps_link_array_with_hidden_elements_in_place(self):
        """A link array that does not show its elements as objects has no element for the
        solver to place: solve() moved it to the origin by resetting its placement, as it does
        for a link array whose elements it places."""
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 2
        array.ShowElement = False
        array.PlacementList = [App.Placement(), App.Placement(App.Vector(30, 0, 0), App.Rotation())]
        placement = App.Placement(App.Vector(0, 0, 100), App.Rotation(App.Vector(0, 0, 1), 30))
        array.Placement = placement
        self.doc.recompute()
        bound = Part.getShape(self.assembly, array.Name + ".", App.Matrix(), True).BoundBox

        self.assembly.solve()
        self.doc.recompute()

        self.assertTrue(array.Placement.isSame(placement, 1e-9), str(array.Placement))
        solved = Part.getShape(self.assembly, array.Name + ".", App.Matrix(), True).BoundBox
        self.assertLess((solved.Center - bound.Center).Length, 1e-6, f"{bound} -> {solved}")

    def test_generated_array_is_one_component(self):
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        array.LinkedObject = source
        array.Occurrences = 3
        self.doc.recompute()
        self.assertEqual(UtilsAssembly.number_of_components_in(self.assembly), 1)
        self.assertEqual(UtilsAssembly.getSubMovingParts(array, False), [array])
        self.assertEqual(UtilsAssembly.getObject((array, ["1.Face1"])), array)

    def test_suppressed_link_elements_are_not_movable(self):
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 3
        self.doc.recompute()
        element = array.ElementList[1]
        element.Suppressed = True
        self.doc.recompute()
        self.assertNotIn(element, UtilsAssembly.getMovablePartsWithin(array))
        element.Suppressed = False
        self.doc.recompute()
        self.assertIn(element, UtilsAssembly.getMovablePartsWithin(array))

    def test_assembly_link_synchronizes_element_suppression(self):
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 3
        array.ElementList[1].Suppressed = True
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        local_array = next(obj for obj in instance.Group if obj.TypeId == "App::Link")
        self.assertTrue(local_array.ElementList[1].Suppressed)
        array.ElementList[1].Suppressed = False
        instance.touch()
        self.doc.recompute()
        self.assertFalse(local_array.ElementList[1].Suppressed)

    def test_mirrored_assembly_link_mirrors_link_array_elements(self):
        """In an assembly link with Scale -1, the elements of a link array were mirrored
        twice (by their own scale and by the scale of the array): they kept their handedness
        and their original positions while plain links were mirrored."""
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 2
        array.ElementList[1].Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation())
        single = self.assembly.newObject("App::Link", "Single")
        single.LinkedObject = source
        single.Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation())
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        instance.Scale = -1
        self.doc.recompute()

        links = [obj for obj in instance.Group if obj.TypeId == "App::Link"]
        local_array = next(obj for obj in links if obj.ElementCount == 2)
        local_single = next(obj for obj in links if obj.ElementCount == 0)
        element = Part.getShape(instance, local_array.Name + ".1.").BoundBox
        plain = Part.getShape(instance, local_single.Name + ".").BoundBox
        # the box (0..10) at x = 30, mirrored through the origin of the assembly link
        self.assertAlmostEqual(plain.XMin, -40, delta=1e-6)
        self.assertAlmostEqual(plain.ZMax, 0, delta=1e-6)
        for attr in ("XMin", "XMax", "YMin", "YMax", "ZMin", "ZMax"):
            self.assertAlmostEqual(getattr(element, attr), getattr(plain, attr), delta=1e-6, msg=attr)

    def test_flexible_assembly_link_places_new_component(self):
        """A placed part moved into a sub-assembly that is used as a flexible sub-assembly
        starts at its position in the sub-assembly, not at the origin. (The link is created
        when the part joins the Group; later moves of the source are not followed, the
        parent assembly owns the placements of a flexible sub-assembly.)"""
        first = self.assembly.newObject("Part::Box", "First")
        first.Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation(20, 0, 0))
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        instance.Rigid = False
        self.doc.recompute()

        added = self.doc.addObject("Part::Box", "Added")
        added.Placement = App.Placement(App.Vector(0, 60, 0), App.Rotation(0, 0, 45))
        self.assembly.addObject(added)
        self.doc.recompute()

        local = {obj.LinkedObject: obj for obj in instance.Group if obj.TypeId == "App::Link"}
        self.assertTrue(local[first].Placement.isSame(first.Placement, 1e-9))
        self.assertTrue(
            local[added].Placement.isSame(added.Placement, 1e-9), str(local[added].Placement)
        )

    def test_flexible_assembly_link_places_new_rigid_sub_assembly(self):
        """A rigid sub-assembly added to a sub-assembly that is used as a flexible
        sub-assembly is one component of the parent assembly: it starts at its position in
        the sub-assembly, not at the origin, like a part does."""
        self.assembly.newObject("Part::Box", "First")
        inner = self.doc.addObject("Assembly::AssemblyObject", "Inner")
        inner.newObject("Part::Box", "InnerBox")
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        instance.Rigid = False
        self.doc.recompute()

        added = self.doc.addObject("Assembly::AssemblyLink", "Added")
        added.LinkedObject = inner
        added.Placement = App.Placement(App.Vector(100, 0, 0), App.Rotation(0, 0, 30))
        self.assembly.addObject(added)
        self.doc.recompute()

        local = next(
            obj
            for obj in instance.Group
            if obj.TypeId == "Assembly::AssemblyLink" and obj.LinkedObject == added
        )
        self.assertTrue(added.Placement.isSame(local.Placement, 1e-9), str(local.Placement))

    def test_assembly_link_scale_change_is_notified_and_undone(self):
        """A change of the Scale of an assembly link was not reported to the document
        observers, and undo synchronized the components again while it restored them."""
        box = self.assembly.newObject("Part::Box", "Box")
        box.Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation())
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        local = next(obj for obj in instance.Group if obj.TypeId == "App::Link")
        self.doc.UndoMode = 1

        changes = []

        class Observer:
            def slotChangedObject(self, obj, prop):
                changes.append((obj.Name, prop))

        observer = Observer()
        App.addDocumentObserver(observer)
        try:
            self.doc.openTransaction("Mirror")
            instance.Scale = -1
            self.doc.commitTransaction()
        finally:
            App.removeDocumentObserver(observer)
        self.doc.recompute()

        self.assertIn((instance.Name, "Scale"), changes)
        self.assertEqual(local.Scale, -1)
        self.assertTrue(local.Placement.Base.isEqual(App.Vector(-30, 0, 0), 1e-9))

        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(instance.Scale, 1)
        self.assertEqual(local.Scale, 1)
        self.assertTrue(local.Placement.isSame(box.Placement, 1e-9), str(local.Placement))

    def test_assembly_link_keeps_scale_of_components(self):
        """Every synchronization of an assembly link that is not scaled reset the scale the
        user gave to its components. Scaling the link still scales them, and unscaling it
        unscales them, also the suppressed elements of a link array."""
        box = self.assembly.newObject("Part::Box", "Box")
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("App::Link", "Array")
        array.LinkedObject = source
        array.ElementCount = 2
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        links = [obj for obj in instance.Group if obj.TypeId == "App::Link"]
        local_box = next(obj for obj in links if obj.LinkedObject == box)
        local_array = next(obj for obj in links if obj.ElementCount == 2)
        element = local_array.ElementList[1]

        local_box.Scale = 2
        element.Scale = -1
        instance.touch()
        self.doc.recompute()
        self.assertEqual(local_box.Scale, 2)
        self.assertEqual(element.Scale, -1)

        instance.Scale = -1
        self.doc.recompute()
        self.assertEqual(local_box.Scale, -1)
        self.assertEqual(element.Scale, -1)
        self.assertEqual(local_array.Scale, 1)

        array.ElementList[1].Suppressed = True
        instance.touch()
        self.doc.recompute()
        self.assertTrue(element.Suppressed)
        instance.Scale = 1
        array.ElementList[1].Suppressed = False
        self.doc.recompute()
        self.assertFalse(element.Suppressed)
        self.assertEqual(local_box.Scale, 1)
        self.assertEqual(element.Scale, 1)

    def test_assembly_link_applies_scale_of_nested_assembly_link(self):
        """A mirrored sub-assembly (assembly link with Scale -1) was not mirrored in an
        assembly that links the assembly it is in."""
        inner = self.doc.addObject("Assembly::AssemblyObject", "Inner")
        box = inner.newObject("Part::Box", "Box")
        box.Placement.Base = App.Vector(30, 0, 0)
        nested = self.assembly.newObject("Assembly::AssemblyLink", "Nested")
        nested.LinkedObject = inner
        nested.Scale = -1
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        self.doc.recompute()
        local = next(obj for obj in instance.Group if obj.TypeId == "Assembly::AssemblyLink")
        local_box = next(obj for obj in local.Group if obj.TypeId == "App::Link")

        def check(scale):
            self.assertEqual(local.Scale, scale)
            self.assertEqual(local_box.Scale, scale)
            self.assertTrue(
                local_box.Placement.Base.isEqual(App.Vector(30 * scale, 0, 0), 1e-9),
                str(local_box.Placement),
            )

        check(-1)
        # Mirrored twice: not mirrored.
        instance.Scale = -1
        self.doc.recompute()
        check(1)
        nested.Scale = 1
        self.doc.recompute()
        check(-1)
        instance.Scale = 1
        self.doc.recompute()
        check(1)

    def test_scaled_assembly_link_turns_rigid_in_place(self):
        """A mirrored or scaled sub-assembly stays where it is when it is made rigid, or set
        rigid again. It was moved and lost its rotation."""
        source = self.doc.addObject("Assembly::AssemblyObject", "Source")
        box = source.newObject("Part::Box", "SourceBox")
        box.Placement = App.Placement(App.Vector(12, -34, 5), App.Rotation(App.Vector(1, 2, 3), 40))
        self.doc.recompute()
        placement = App.Placement(App.Vector(100, 0, 0), App.Rotation(App.Vector(0, 0, 1), 40))
        for scale in (1, -1, 2):
            with self.subTest(scale=scale):
                link = self.assembly.newObject("Assembly::AssemblyLink", "Link")
                link.LinkedObject = source
                link.Scale = scale
                link.Placement = placement
                self.doc.recompute()
                for rigid in (True, False, True):
                    link.Rigid = rigid
                    self.doc.recompute()
                self.assertTrue(link.Placement.isSame(placement, 1e-9), str(link.Placement))

    def test_undo_in_a_linked_sub_assembly_restores_its_components(self):
        """The links to the sub-assembly were synchronized while undo restored its components:
        undo failed with an access violation, and a deleted component was lost for good."""
        for rigid in (True, False):
            for add, delete in ((True, False), (False, True), (True, True)):
                with self.subTest(rigid=rigid, add=add, delete=delete):
                    doc = App.newDocument("UndoInSubAssembly")
                    self.addCleanup(App.closeDocument, doc.Name)
                    doc.UndoMode = 1
                    sub = doc.addObject("Assembly::AssemblyObject", "Sub")
                    sub.newObject("Part::Box", "A")
                    sub.newObject("Part::Box", "B")
                    top = doc.addObject("Assembly::AssemblyObject", "Top")
                    link = top.newObject("Assembly::AssemblyLink", "Link")
                    link.LinkedObject = sub
                    link.Rigid = rigid
                    doc.recompute()

                    def names():
                        return [[obj.Name for obj in owner.Group] for owner in (sub, link)]

                    before = names()
                    doc.openTransaction("Change components")
                    if delete:
                        doc.removeObject("B")
                    if add:
                        sub.newObject("Part::Box", "C")
                    doc.commitTransaction()
                    doc.recompute()
                    after = names()
                    self.assertNotEqual(before, after)
                    for _ in range(2):
                        doc.undo()
                        doc.recompute()
                        self.assertEqual(names(), before)
                        doc.redo()
                        doc.recompute()
                        self.assertEqual(names(), after)

    def test_undo_of_inserting_a_component_leaves_no_broken_copy(self):
        """The copy of a component inserted as a link is made when the link has its linked
        object. That can be after the undo step was closed: undo then left the copy behind,
        without linked object and for good. It has to stay as long as redo refers to it."""
        for rigid in (True, False):
            with self.subTest(rigid=rigid):
                doc = App.newDocument("UndoInsertInSubAssembly")
                self.addCleanup(App.closeDocument, doc.Name)
                doc.UndoMode = 1
                source = doc.addObject("Part::Box", "Source")
                sub = doc.addObject("Assembly::AssemblyObject", "Sub")
                sub.newObject("Part::Box", "A")
                top = doc.addObject("Assembly::AssemblyObject", "Top")
                link = top.newObject("Assembly::AssemblyLink", "Link")
                link.LinkedObject = sub
                link.Rigid = rigid
                doc.recompute()
                before = [obj.Name for obj in link.Group]

                doc.openTransaction("Insert Component")
                sub.newObject("App::Link", "Inserted").LinkedObject = source
                doc.commitTransaction()
                doc.recompute()
                self.assertEqual(len(link.Group), len(before) + 1)

                for _ in range(2):
                    doc.undo()
                    doc.recompute()
                    # Redo wrote to the freed copy: one of these links got the linked object
                    others = [doc.addObject("App::Link", "Other") for _ in range(300)]
                    doc.redo()
                    doc.recompute()
                    self.assertEqual([obj for obj in others if obj.LinkedObject], [])
                    self.assertEqual(len(link.Group), len(before) + 1)
                    copies = [obj for obj in link.Group if obj.Name not in before]
                    self.assertEqual(copies[0].LinkedObject, doc.getObject("Inserted"))
                    self.assertTrue(link.isValid())

                doc.undo()
                doc.openTransaction("Change something else")
                sub.newObject("Part::Box", "B")
                doc.commitTransaction()
                self.assertEqual(doc.RedoCount, 0)
                doc.recompute()
                doc.recompute()
                self.assertEqual(len(link.Group), len(before) + 1)
                self.assertTrue(all(obj.LinkedObject for obj in link.Group if obj.Name != "Joints"))
                self.assertTrue(link.isValid())

    def _undo_insert_in_a_linked_sub_assembly(self, name, rigid):
        """Undo inserting a component in an assembly that a second one links to."""
        doc = App.newDocument(name)
        self.addCleanup(App.closeDocument, doc.Name)
        doc.UndoMode = 1
        source = doc.addObject("Part::Box", "Source")
        sub = doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Part::Box", "A")
        top = doc.addObject("Assembly::AssemblyObject", "Top")
        link = top.newObject("Assembly::AssemblyLink", "Link")
        link.LinkedObject = sub
        link.Rigid = rigid
        doc.recompute()
        doc.openTransaction("Insert Component")
        sub.newObject("App::Link", "Inserted").LinkedObject = source
        doc.commitTransaction()
        doc.recompute()
        doc.undo()
        doc.recompute()
        return doc, sub, top, link

    def test_broken_copy_goes_when_something_else_changes_after_undo(self):
        """Once redo is no longer possible the broken copy goes, also when the sub-assembly itself
        does not change: it kept the assembly from being recomputed."""
        for rigid in (True, False):
            with self.subTest(rigid=rigid):
                doc, _sub, top, link = self._undo_insert_in_a_linked_sub_assembly(
                    "UndoThenChangeElsewhere", rigid
                )
                doc.openTransaction("Change something else")
                top.newObject("Part::Box", "B")
                doc.commitTransaction()
                doc.recompute()
                doc.recompute()
                components = [obj for obj in link.Group if obj.Name != "Joints"]
                self.assertEqual([obj.LinkedObject.Name for obj in components], ["A"])
                self.assertTrue(link.isValid())
                self.assertFalse(doc.mustExecute())
                self.assertEqual([obj.Name for obj in doc.Objects if obj.State != ["Up-to-date"]], [])

    def test_change_without_transaction_keeps_what_redo_refers_to(self):
        """A change by a script leaves redo possible. The copy redo refers to was deleted then, and
        redo wrote to freed memory."""
        for rigid in (True, False):
            with self.subTest(rigid=rigid):
                doc, sub, _top, link = self._undo_insert_in_a_linked_sub_assembly(
                    "UndoThenChangeByScript", rigid
                )
                sub.newObject("Part::Box", "ByScript")
                self.assertEqual(doc.RedoCount, 1)
                others = [doc.addObject("App::Link", "Other") for _ in range(300)]
                doc.redo()
                self.assertEqual([obj for obj in others if obj.LinkedObject], [])
                doc.recompute()
                components = [obj.LinkedObject.Name for obj in link.Group if obj.Name != "Joints"]
                # Redo restores the group as it was, without the box of the script
                self.assertEqual(sorted(components), ["A", "Inserted"])

    def test_undo_of_a_joint_keeps_the_copy_that_redo_refers_to(self):
        """The copy of a joint, made after the undo step was closed, was deleted by the recompute
        after undo, and redo wrote to freed memory."""
        doc = App.newDocument("UndoJointInSubAssembly")
        self.addCleanup(App.closeDocument, doc.Name)
        doc.UndoMode = 1
        sub = doc.addObject("Assembly::AssemblyObject", "Sub")
        joints = sub.newObject("Assembly::JointGroup", "Joints")
        first = sub.newObject("Part::Box", "A")
        top = doc.addObject("Assembly::AssemblyObject", "Top")
        link = top.newObject("Assembly::AssemblyLink", "Link")
        link.LinkedObject = sub
        link.Rigid = False
        doc.recompute()

        doc.openTransaction("Add a component")
        second = sub.newObject("Part::Box", "C")
        doc.commitTransaction()
        doc.openTransaction("Add a joint")
        joint = joints.newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, 0)
        joint.Reference1 = [first, ["Face6", "Vertex7"]]
        joint.Reference2 = [second, ["Face6", "Vertex7"]]
        doc.commitTransaction()
        doc.recompute()

        def copies():
            group = [obj for obj in link.Group if obj.isDerivedFrom("Assembly::JointGroup")][0]
            return [obj for obj in group.Group if hasattr(obj, "Reference1")]

        self.assertEqual(len(copies()), 1)
        for _ in range(2):
            doc.undo()
            doc.undo()
            doc.recompute()
            others = [doc.addObject("App::FeaturePython", "Other") for _ in range(300)]
            for obj in others:
                obj.addProperty("App::PropertyXLinkSubHidden", "Reference1")
                obj.addProperty("App::PropertyXLinkSubHidden", "Reference2")
            doc.redo()
            doc.redo()
            doc.recompute()
            self.assertEqual([obj for obj in others if obj.Reference1 or obj.Reference2], [])
            self.assertEqual(len(copies()), 1)
            self.assertEqual(copies()[0].Reference2[0].LinkedObject, doc.getObject("C"))

    def test_assembly_link_rejects_cyclic_link(self):
        """An assembly link to an object that depends on it (its own parent assembly, or a
        link back to itself) used to crash on recompute or hang forever."""
        instance = self.assembly.newObject("Assembly::AssemblyLink", "Instance")
        with self.assertRaises(ValueError):
            instance.LinkedObject = self.assembly
        self.assertIsNone(instance.LinkedObject)

        first = self.doc.addObject("Assembly::AssemblyLink", "First")
        second = self.doc.addObject("Assembly::AssemblyLink", "Second")
        first.LinkedObject = second
        with self.assertRaises(ValueError):
            second.LinkedObject = first
        self.assertIsNone(second.LinkedObject)

        # linking another assembly still works
        other = self.doc.addObject("Assembly::AssemblyObject", "Other")
        instance.LinkedObject = other
        self.doc.recompute()
        self.assertEqual(instance.LinkedObject, other)

    def test_assembly_link_to_link_label_follows_retargeted_link(self):
        """The instance label of an assembly link to an assembly link names the assembly at
        the end. Linking the inner link to another assembly kept the old name ("First <2>")."""
        first = self.doc.addObject("Assembly::AssemblyObject", "First")
        second = self.doc.addObject("Assembly::AssemblyObject", "Second")
        inner = self.assembly.newObject("Assembly::AssemblyLink", "Inner")
        inner.LinkedObject = first
        outer = self.assembly.newObject("Assembly::AssemblyLink", "Outer")
        outer.LinkedObject = inner
        self.assertEqual(inner.Label, "First <1>")
        self.assertEqual(outer.Label, "First <2>")
        inner.LinkedObject = second
        self.assertEqual(inner.Label, "Second <1>")
        self.assertEqual(outer.Label, "Second <2>")
        # a relabel of the inner link alone changes no label
        inner.Label = "Inner link"
        self.assertEqual(outer.Label, "Second <2>")
        # a name given by the user is kept when the assembly is relabeled or replaced
        second.Label = "Renamed"
        self.assertEqual(inner.Label, "Inner link")
        self.assertEqual(outer.Label, "Renamed <2>")
        inner.LinkedObject = first
        self.assertEqual(inner.Label, "Inner link")
        self.assertEqual(outer.Label, "First <2>")

    def _openLabelDocuments(self):
        """An assembly "Asm" in the file "LabelSource" and the empty files "LabelParent" and
        "LabelUser", all in a folder that is removed after the test."""
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.addCleanup(self._closeLabelDocuments)
        docs = []
        for name in ("LabelSource", "LabelParent", "LabelUser"):
            doc = App.newDocument(name)
            doc.saveAs(str(Path(folder.name) / (name + ".FCStd")))
            docs.append(doc)
        source, parent, _ = docs
        asm = source.addObject("Assembly::AssemblyObject", "Asm")
        bracket = asm.newObject("Part::Box", "Bracket")
        bracket.addProperty("App::PropertyFloat", "Val")
        bracket.Val = 11
        asm.newObject("App::Part", "Case")
        source.recompute()
        parent.addObject("Assembly::AssemblyObject", "Top")
        return docs

    def _closeLabelDocuments(self):
        for name in ("LabelUser", "LabelParent", "LabelSource"):
            if name in App.listDocuments():
                App.closeDocument(name)

    def _reopenLabelDocuments(self):
        """Save, close and open the files again. Returns them in the same order."""
        names = ("LabelSource", "LabelParent", "LabelUser")
        files = []
        for name in names:
            App.getDocument(name).save()
            files.append(App.getDocument(name).FileName)
        self._closeLabelDocuments()
        # the files that need the others first: they open them
        for file in reversed(files):
            App.openDocument(file)
        return [App.getDocument(name) for name in names]

    def _insertSubAssembly(self, asm, name="Sub"):
        doc = App.getDocument("LabelParent")
        link = doc.Top.newObject("Assembly::AssemblyLink", name)
        link.LinkedObject = asm
        doc.recompute()
        return link

    def _componentLabels(self, link):
        return [obj.Label for obj in link.Group if hasattr(obj, "LinkedObject")]

    def _addLabelUser(self, doc, expression):
        user = doc.addObject("App::VarSet", "User")
        user.addProperty("App::PropertyFloat", "X")
        user.setExpression("X", expression)
        doc.recompute()
        return user

    def test_formula_on_sub_assembly_component_keeps_its_part(self):
        """The components of an inserted sub-assembly got their instance label only when the
        file was opened again. A formula of another file kept the old label ("Bracket"), which
        the next insertion gave to its own part: the formula silently read that one."""
        source, parent, other = self._openLabelDocuments()
        second = App.newDocument("LabelSecond")
        self.addCleanup(App.closeDocument, "LabelSecond")
        second.saveAs(str(Path(source.FileName).parent / "LabelSecond.FCStd"))
        asm2 = second.addObject("Assembly::AssemblyObject", "Asm")
        bracket = asm2.newObject("Part::Box", "Bracket")
        bracket.addProperty("App::PropertyFloat", "Val")
        bracket.Val = 99
        second.recompute()

        first = self._insertSubAssembly(source.Asm)
        reference = "<<{}>>.Val".format(first.Group[0].Label.replace(">", "\\>"))
        self._addLabelUser(parent, reference)
        self._addLabelUser(other, "LabelParent#" + reference)
        self.assertEqual((parent.User.X, other.User.X), (11, 11))

        source, parent, other = self._reopenLabelDocuments()
        self._insertSubAssembly(asm2)
        for doc in (parent, other):
            doc.User.touch()
            doc.recompute()
            self.assertEqual(doc.User.X, 11)
            self.assertNotIn("Invalid", doc.User.State)

    def test_broken_label_reference_ignores_new_sub_assembly_component(self):
        """A formula whose object is gone, like one left behind by an older version, stays
        broken as it is: a new component is never labelled "Bracket", even for a moment."""
        source, parent, other = self._openLabelDocuments()
        target = parent.addObject("App::VarSet", "Bracket")
        target.addProperty("App::PropertyFloat", "Val")
        target.Val = 5
        self._addLabelUser(parent, "<<Bracket>>.Val")
        self._addLabelUser(other, "LabelParent#<<Bracket>>.Val")
        sheet = other.addObject("Spreadsheet::Sheet", "Sheet")
        sheet.set("A1", "=LabelParent#<<Bracket>>.Val")
        other.recompute()
        self.assertEqual((parent.User.X, other.User.X, sheet.A1), (5, 5, 5))
        parent.removeObject("Bracket")

        for reopen in (False, True):
            if reopen:
                source, parent, other = self._reopenLabelDocuments()
            self._insertSubAssembly(source.Asm)
            for doc in (parent, other):
                doc.User.touch()
                doc.recompute()
                self.assertIn("Invalid", doc.User.State)
                self.assertTrue(doc.User.ExpressionEngine[0][1].endswith("<<Bracket>>.Val"))
            self.assertEqual(other.Sheet.getContents("A1"), "=LabelParent#<<Bracket>>.Val")

    def test_new_sub_assembly_component_keeps_formulas_with_duplicate_labels(self):
        """With duplicate labels allowed, a formula stays on the object it refers to when a
        component of the same name is inserted."""
        params = App.ParamGet("User parameter:BaseApp/Preferences/Document")
        self.addCleanup(params.SetBool, "DuplicateLabels", params.GetBool("DuplicateLabels"))
        params.SetBool("DuplicateLabels", True)
        source, parent, _ = self._openLabelDocuments()
        target = parent.addObject("App::VarSet", "Bracket")
        target.addProperty("App::PropertyFloat", "Val")
        target.Val = 5
        user = self._addLabelUser(parent, "<<Bracket>>.Val")
        self._insertSubAssembly(source.Asm)
        user.touch()
        parent.recompute()
        self.assertEqual(user.X, 5)
        self.assertEqual(user.ExpressionEngine, [("X", "<<Bracket>>.Val")])

    def test_sub_assembly_component_labels_survive_reopening(self):
        """Saving and opening the file again changes no label, for several insertions."""
        source, parent, _ = self._openLabelDocuments()
        self._insertSubAssembly(source.Asm)
        self._insertSubAssembly(source.Asm)
        links = [obj for obj in parent.Top.Group if obj.isDerivedFrom("Assembly::AssemblyLink")]
        before = [self._componentLabels(link) for link in links]
        self.assertEqual(before, [["Bracket <1>", "Case <1>"], ["Bracket <2>", "Case <2>"]])
        names = {obj.Name: obj.Label for obj in parent.Objects}

        source, parent, _ = self._reopenLabelDocuments()
        self.assertEqual({obj.Name: obj.Label for obj in parent.Objects}, names)

    def test_nested_sub_assembly_component_labels(self):
        """The labels are stable for a nested sub-assembly too, rigid or flexible, for link
        arrays and for names given by the user."""
        source, parent, _ = self._openLabelDocuments()
        outer = source.addObject("Assembly::AssemblyObject", "Outer")
        nested = outer.newObject("Assembly::AssemblyLink", "Nested")
        nested.LinkedObject = source.Asm
        array = outer.newObject("App::Link", "Array")
        array.LinkedObject = source.Bracket
        array.ElementCount = 2
        named = outer.newObject("App::Link", "Named")
        named.LinkedObject = source.Bracket
        named.Label = "Bracket <Left>"
        custom = outer.newObject("App::Link", "Custom")
        custom.LinkedObject = source.Bracket
        custom.Label = "Support"
        foreign = outer.newObject("App::Link", "Foreign")
        foreign.LinkedObject = source.Bracket
        foreign.Label = "Handle <2>"
        row = outer.newObject("App::Link", "Row")
        row.LinkedObject = source.Bracket
        row.ElementCount = 3
        row.Label = "Row"
        numbered = outer.newObject("Part::Box", "Numbered")
        numbered.Label = "Foo <2>"
        source.recompute()
        for rigid in (True, False):
            link = self._insertSubAssembly(outer)
            link.Rigid = rigid
            parent.recompute()
        first, second = [
            self._componentLabels(obj)
            for obj in parent.Top.Group
            if obj.isDerivedFrom("Assembly::AssemblyLink")
        ]
        self.assertIn("Asm <1>", first)
        self.assertIn("Asm <2>", second)
        self.assertIn("Bracket <Left>", first)
        self.assertIn("Support", first)
        self.assertIn("Support001", second)
        self.assertIn("Handle <2>", first)
        self.assertIn("Handle <3>", second)
        self.assertIn("Row", first)
        self.assertIn("Foo <2> <1>", first)
        self.assertIn("Foo <2> <2>", second)
        labels = [obj.Label for obj in parent.Objects]
        self.assertEqual(len(labels), len(set(labels)), labels)
        names = {obj.Name: obj.Label for obj in parent.Objects}

        source, parent, _ = self._reopenLabelDocuments()
        self.assertEqual({obj.Name: obj.Label for obj in parent.Objects}, names)

    def test_undo_sub_assembly_insertion_keeps_labels(self):
        """Undoing and redoing the insertion of a sub-assembly gives the same labels."""
        source, parent, _ = self._openLabelDocuments()
        parent.UndoMode = 1
        self._insertSubAssembly(source.Asm)
        parent.openTransaction("Insert")
        second = self._insertSubAssembly(source.Asm)
        parent.commitTransaction()
        name = second.Name
        labels = self._componentLabels(second)
        self.assertEqual(labels, ["Bracket <2>", "Case <2>"])
        parent.undo()
        self.assertIsNone(parent.getObject(name))
        parent.redo()
        self.assertEqual(self._componentLabels(parent.getObject(name)), labels)
        parent.undo()
        again = self._insertSubAssembly(source.Asm)
        self.assertEqual(self._componentLabels(again), labels)

    def test_component_added_to_source_assembly_later_gets_instance_label(self):
        """A component added to the source assembly gets its final label when the assembly
        links are synchronized, in the open file or when it is opened."""
        source, parent, _ = self._openLabelDocuments()
        link = self._insertSubAssembly(source.Asm)
        source.Asm.newObject("Part::Box", "Plate")
        source.recompute()
        link.touch()
        parent.recompute()
        self.assertEqual(self._componentLabels(link), ["Bracket <1>", "Case <1>", "Plate <1>"])

        source, parent, _ = self._reopenLabelDocuments()
        self.assertEqual(
            self._componentLabels(parent.Sub), ["Bracket <1>", "Case <1>", "Plate <1>"]
        )
        # added while the file of the link is closed
        parent.save()
        App.closeDocument("LabelUser")
        App.closeDocument("LabelParent")
        source.Asm.newObject("Part::Box", "Cover")
        source.recompute()
        parent = App.openDocument(str(Path(source.FileName).parent / "LabelParent.FCStd"))
        parent.recompute()
        labels = self._componentLabels(parent.Sub)
        self.assertEqual(labels, ["Bracket <1>", "Case <1>", "Plate <1>", "Cover <1>"])
        # a link array whose label is in use here
        parent.save()
        App.closeDocument("LabelParent")
        array = source.Asm.newObject("App::Link", "Array")
        array.LinkedObject = source.Bracket
        array.ElementCount = 2
        self.assertEqual(array.Label, "Bracket <1>")
        source.recompute()
        parent = App.openDocument(str(Path(source.FileName).parent / "LabelParent.FCStd"))
        parent.recompute()
        labels += ["Bracket <2>"]
        self.assertEqual(self._componentLabels(parent.Sub), labels)

    def test_part_inserted_in_open_source_assembly_gets_instance_label(self):
        """The insert commands add an empty link, which synchronizes the assembly links of open
        files, and link it afterwards. The component is added when the link has its part."""
        source, parent, _ = self._openLabelDocuments()
        sub = self._insertSubAssembly(source.Asm)
        parts = source.addObject("Part::Box", "Bolt"), source.addObject("App::Part", "Link")
        other = source.addObject("Assembly::AssemblyObject", "Other")
        for type, name, target in (
            ("App::Link", "Bolt", parts[0]),
            ("App::Link", "Link", parts[1]),
            ("Assembly::AssemblyLink", "Other", other),
        ):
            before = self._componentLabels(sub)
            link = source.Asm.newObject(type, name)
            parent.recompute()
            self.assertEqual(self._componentLabels(sub), before)
            link.LinkedObject = target
            source.recompute()
            parent.recompute()
            self.assertEqual(self._componentLabels(sub), before + [target.Label + " <1>"])
        self.assertEqual(parent.updateLinkLabels(), 0)

    def test_component_of_link_without_its_file_keeps_label(self):
        """A sub-assembly is complete even if the file of one of its parts is missing."""
        source, parent, other = self._openLabelDocuments()
        part = other.addObject("Part::Box", "Bolt")
        other.save()
        link = source.Asm.newObject("App::Link", "Link")
        link.LinkedObject = part
        source.recompute()
        source.save()
        parent.save()
        file = Path(other.FileName)
        self._closeLabelDocuments()
        file.unlink()
        source = App.openDocument(str(file.parent / "LabelSource.FCStd"))
        parent = App.openDocument(str(file.parent / "LabelParent.FCStd"))
        sub = self._insertSubAssembly(source.Asm)
        # The broken link stops the recompute of what depends on it: synchronize without one
        sub.Rigid = False
        self.assertEqual(self._componentLabels(sub), ["Bracket <1>", "Case <1>", "Bolt <1>"])

    def test_old_component_labels_are_kept_until_updated(self):
        """The labels of a file from an older version stay as they are when it is opened and
        work beside new ones, until updateLinkLabels() renames them."""
        source, parent, other = self._openLabelDocuments()
        old = self._insertSubAssembly(source.Asm, "Old")
        old.Label = "Asm"
        old.Group[0].Label = "Bracket"
        old.Group[1].Label = "Case"
        self._addLabelUser(parent, "<<Bracket>>.Val")
        self._addLabelUser(other, "LabelParent#<<Bracket>>.Val")
        bom = parent.Top.newObject("Assembly::BomObject", "Bom")
        bom.columnsNames = ["Name", "Quantity"]
        bom.detailSubAssemblies = True

        def check(expected):
            parent.recompute()
            links = [obj for obj in parent.Top.Group if obj.isDerivedFrom("Assembly::AssemblyLink")]
            self.assertEqual([[o.Label] + self._componentLabels(o) for o in links], expected)
            for doc in (parent, other):
                doc.User.touch()
                doc.recompute()
                self.assertNotIn("Invalid", doc.User.State)
                self.assertEqual(doc.User.X, 11)
            bom = parent.Bom
            bom.touch()
            parent.recompute()
            rows = [(bom.get(f"A{row}"), int(float(bom.get(f"B{row}")))) for row in (2, 3)]
            self.assertEqual(rows, [("Asm", len(links)), ("Bracket", 1)])

        check([["Asm", "Bracket", "Case"]])
        source, parent, other = self._reopenLabelDocuments()
        check([["Asm", "Bracket", "Case"]])

        # synchronising and a second insertion give new labels beside the old ones
        source.Asm.newObject("Part::Box", "Plate")
        source.recompute()
        parent.Old.touch()
        new = self._insertSubAssembly(source.Asm, "New")
        second = [new.Label, "Bracket <1>", "Case <1>", "Plate <2>"]
        check([["Asm", "Bracket", "Case", "Plate <1>"], second])

        self.assertEqual(parent.updateLinkLabels(), 3)
        first = ["Asm <2>", "Bracket <2>", "Case <2>", "Plate <1>"]
        check([first, second])
        source, parent, other = self._reopenLabelDocuments()
        check([first, second])
        self.assertEqual(parent.updateLinkLabels(), 0)

    def test_delete_linked_sub_assembly(self):
        """Deleting a sub-assembly used by a rigid assembly link crashed (access violation):
        the link synchronized while the document was breaking the links to the deleted
        sub-assembly and removed its own components from the document."""
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Part::Box", "SubBox")
        self.doc.recompute()
        instance = self.assembly.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = sub
        self.doc.recompute()
        self.assertEqual(len(instance.Group), 1)

        self.doc.removeObject("Sub")
        self.assertIsNone(instance.LinkedObject)
        self.assertIsNotNone(self.doc.getObject("SubBox"))
        self.doc.recompute()
        self.assembly.solve()

    def test_assembly_link_maps_generated_array_joint(self):
        self._check_generated_array_joint("Face1")

    def test_assembly_link_maps_generated_array_whole_element_joint(self):
        self._check_generated_array_joint("")

    def test_assembly_link_rigid_toggle_undo_redo(self):
        """Undoing or redoing a Rigid toggle must not create the joint copies a second time
        (they were duplicated and orphan objects were left in the document)."""
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        joints = sub.newObject("Assembly::JointGroup", "SubJoints")
        box1 = sub.newObject("Part::Box", "SubBox1")
        box2 = sub.newObject("Part::Box", "SubBox2")
        box2.Placement.Base = App.Vector(0, 0, 10)
        joint = joints.newObject("App::FeaturePython", "SubJoint")
        JointObject.Joint(joint, 0)
        joint.Reference1 = (box1, ["Face6", "Vertex6"])
        joint.Reference2 = (box2, ["Face5", "Vertex5"])
        instance = self.assembly.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = sub
        self.doc.recompute()
        self.doc.UndoMode = 1

        def state():
            return instance.Rigid, sorted(obj.Name for obj in self.doc.Objects)

        rigid = state()
        for value in (False, True):
            self.doc.openTransaction("Toggle Rigid")
            instance.Rigid = value
            self.doc.commitTransaction()
            self.doc.recompute()
            if not value:
                flexible = state()
        self.assertEqual(state(), rigid)

        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(state(), flexible)
        self.doc.undo()
        self.doc.recompute()
        self.assertEqual(state(), rigid)
        self.doc.redo()
        self.doc.recompute()
        self.assertEqual(state(), flexible)

    def test_flexible_assembly_link_synchronizes_joint_angle(self):
        """A flexible assembly link copies the joints of its sub-assembly. The Angle of an
        Angle joint was not kept in sync, so the parent assembly solved with a stale angle."""
        box1 = self.assembly.newObject("Part::Box", "Box1")
        box2 = self.assembly.newObject("Part::Box", "Box2")
        box2.Placement.Base = App.Vector(0, 0, 20)
        joint = self.jointgroup.newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, JointObject.JointTypes.index("Angle"))
        joint.Reference1 = (box1, ["Face6", "Vertex6"])
        joint.Reference2 = (box2, ["Face6", "Vertex6"])
        joint.Angle = 30
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        instance.Rigid = False
        self.doc.recompute()
        local_group = next(obj for obj in instance.Group if obj.TypeId == "Assembly::JointGroup")
        local_joint = local_group.Group[0]
        self.assertAlmostEqual(local_joint.Angle.Value, 30)

        joint.Angle = 60
        instance.touch()
        self.doc.recompute()
        self.assertAlmostEqual(local_joint.Angle.Value, 60)

    def test_flexible_assembly_link_synchronizes_detached_joint_placements(self):
        """The copy of a joint in a flexible assembly link keeps the placements of the
        detached JCS of the joint: they are not computed from the references. They stayed
        at the value of the copy, so the parent assembly solved with stale JCS."""
        box1 = self.assembly.newObject("Part::Box", "Box1")
        box2 = self.assembly.newObject("Part::Box", "Box2")
        box2.Placement.Base = App.Vector(0, 0, 20)
        self.doc.recompute()
        joint = self.jointgroup.newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        joint.Reference1 = (box1, ["Face6", "Vertex6"])
        joint.Reference2 = (box2, ["Face6", "Vertex6"])
        joint.Detach1 = True
        joint.Placement1 = App.Placement(App.Vector(1, 2, 3), App.Rotation())
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        instance.Rigid = False
        self.doc.recompute()
        local_group = next(obj for obj in instance.Group if obj.TypeId == "Assembly::JointGroup")
        local_joint = local_group.Group[0]
        self.assertTrue(local_joint.Placement1.isSame(joint.Placement1, 1e-9))

        joint.Placement1 = App.Placement(App.Vector(5, 6, 7), App.Rotation(30, 0, 0))
        joint.Detach2 = True
        joint.Placement2 = App.Placement(App.Vector(-5, 0, 0), App.Rotation(0, 0, 45))
        instance.touch()
        self.doc.recompute()
        self.assertTrue(local_joint.Detach2)
        for prop in ("Placement1", "Placement2"):
            local, source = getattr(local_joint, prop), getattr(joint, prop)
            self.assertTrue(local.isSame(source, 1e-9), f"{prop}: {local}")

    def _make_nested_sub_assembly(self, rigid_hinge):
        """A "Door" assembly with a panel joined to a part of its "Hinge" sub-assembly,
        used as a flexible sub-assembly of a parent assembly."""
        hinge = self.doc.addObject("Assembly::AssemblyObject", "Hinge")
        hinge_joints = hinge.newObject("Assembly::JointGroup", "HingeJoints")
        leaf1 = hinge.newObject("Part::Box", "Leaf1")
        leaf2 = hinge.newObject("Part::Box", "Leaf2")
        leaf2.Placement.Base = App.Vector(0, 0, 10)
        joint = hinge_joints.newObject("App::FeaturePython", "HingeJoint")
        JointObject.Joint(joint, 0)
        joint.Reference1 = (leaf1, ["Face6", "Vertex6"])
        joint.Reference2 = (leaf2, ["Face5", "Vertex5"])
        ground = hinge_joints.newObject("App::FeaturePython", "HingeGround")
        JointObject.GroundedJoint(ground, leaf1)
        self.doc.recompute()
        hinge.solve()

        panel = self.assembly.newObject("Part::Box", "Panel")
        panel.Placement.Base = App.Vector(0, 0, 20)
        hinge_link = self.assembly.newObject("Assembly::AssemblyLink", "HingeLink")
        hinge_link.LinkedObject = hinge
        hinge_link.Rigid = rigid_hinge
        self.doc.recompute()
        door_joint = self.jointgroup.newObject("App::FeaturePython", "DoorJoint")
        JointObject.Joint(door_joint, 0)
        if rigid_hinge:
            door_joint.Reference1 = (hinge_link, ["Leaf2.Face6", "Leaf2.Vertex6"])
        else:
            local_leaf2 = next(
                obj
                for obj in hinge_link.Group
                if obj.TypeId == "App::Link" and obj.LinkedObject == leaf2
            )
            door_joint.Reference1 = (local_leaf2, ["Face6", "Vertex6"])
        door_joint.Reference2 = (panel, ["Face5", "Vertex5"])
        self.doc.recompute()

        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        instance.Rigid = False
        self.doc.recompute()

        local_hinge = next(o for o in instance.Group if o.TypeId == "Assembly::AssemblyLink")
        local_panel = next(o for o in instance.Group if o.TypeId == "App::Link")
        local_group = next(o for o in instance.Group if o.TypeId == "Assembly::JointGroup")
        self.assertEqual(local_hinge.LinkedObject, hinge_link)
        self.assertEqual(local_panel.LinkedObject, panel)
        self.assertEqual(len(local_group.Group), 1)
        return parent, local_hinge, local_panel, local_group.Group[0]

    def test_flexible_assembly_link_maps_joint_to_nested_flexible_sub_assembly(self):
        """Issue #31362: the joints of a flexible sub-assembly that reference a part of one of
        its own flexible sub-assemblies were not mapped onto the corresponding part of the
        nested assembly link ("Could not map external component"), so the copies kept
        referencing the parts of the sub-assembly itself, and the parent assembly did not
        solve the joints of the nested sub-assembly."""
        parent, local_hinge, local_panel, local_joint = self._make_nested_sub_assembly(False)
        self.assertFalse(local_hinge.Rigid)
        local_leaves = {
            obj.LinkedObject.Name: obj for obj in local_hinge.Group if obj.TypeId == "App::Link"
        }
        local_leaf1, local_leaf2 = local_leaves["Leaf1"], local_leaves["Leaf2"]
        self.assertEqual(local_joint.Reference1, (local_leaf2, ["Face6", "Vertex6"]))
        self.assertEqual(local_joint.Reference2, (local_panel, ["Face5", "Vertex5"]))

        leaf1, leaf2 = self.doc.getObject("Leaf1"), self.doc.getObject("Leaf2")
        relative = leaf1.Placement.inverse().multiply(leaf2.Placement)
        parent_joints = parent.newObject("Assembly::JointGroup", "ParentJoints")
        ground = parent_joints.newObject("App::FeaturePython", "ParentGround")
        JointObject.GroundedJoint(ground, local_panel)
        self.doc.recompute()
        local_leaf1.Placement = App.Placement(App.Vector(100, 37, -5), App.Rotation(30, 10, 0))
        local_leaf2.Placement = App.Placement(App.Vector(-40, 12, 60), App.Rotation(0, 20, 45))
        parent.solve()
        # The joint of the nested hinge holds its leaves together in the parent assembly.
        solved = local_leaf1.Placement.inverse().multiply(local_leaf2.Placement)
        self.assertTrue(solved.isSame(relative, 1e-6), f"{solved} != {relative}")

    def test_flexible_assembly_link_maps_joint_to_nested_rigid_sub_assembly(self):
        """A joint on a rigid sub-assembly of a flexible sub-assembly references the whole
        nested assembly link."""
        _, local_hinge, local_panel, local_joint = self._make_nested_sub_assembly(True)
        self.assertTrue(local_hinge.Rigid)
        self.assertEqual(local_joint.Reference1, (local_hinge, ["Leaf2.Face6", "Leaf2.Vertex6"]))
        self.assertEqual(local_joint.Reference2, (local_panel, ["Face5", "Vertex5"]))

    def _check_generated_array_joint(self, sub):
        source = self.doc.addObject("Part::Box", "ArraySource")
        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        array.LinkedObject = source
        array.Occurrences = 3
        array.ShowElement = True
        self.doc.recompute()
        joint = self.jointgroup.newObject("App::FeaturePython", "Joint")
        JointObject.Joint(joint, 0)
        joint.Reference1 = (array.ElementList[1], [sub])
        joint.Reference2 = (array.ElementList[2], ["Face1"])
        parent = self.doc.addObject("Assembly::AssemblyObject", "ParentAssembly")
        instance = parent.newObject("Assembly::AssemblyLink", "Instance")
        instance.LinkedObject = self.assembly
        instance.Rigid = False
        self.doc.recompute()
        local_array = next(obj for obj in instance.Group if obj.TypeId == "App::Link")
        local_group = next(obj for obj in instance.Group if obj.TypeId == "Assembly::JointGroup")
        local_joint = local_group.Group[0]
        self.assertEqual(local_joint.Reference1, (local_array, ["1." + sub]))
        self.assertIsNotNone(local_array.getSubObject("1." + sub))

    def test_create_assembly(self):
        """Create an assembly."""
        operation = "Create Assembly Object"
        _msg("  Test '{}'".format(operation))
        self.assertTrue(self.assembly, "'{}' failed".format(operation))

    def test_create_jointGroup(self):
        """Create a joint group in an assembly."""
        operation = "Create JointGroup Object"
        _msg("  Test '{}'".format(operation))
        self.assertTrue(self.jointgroup, "'{}' failed".format(operation))

    def test_create_joint(self):
        """Create a joint in an assembly."""
        operation = "Create Joint Object"
        _msg("  Test '{}'".format(operation))

        joint = self.jointgroup.newObject("App::FeaturePython", "testJoint")
        self.assertTrue(joint, "'{}' failed (FeaturePython creation failed)".format(operation))
        JointObject.Joint(joint, 0)

        self.assertTrue(hasattr(joint, "JointType"), "'{}' failed".format(operation))

    def test_joints_in_nested_group_are_detected(self):
        """Joints remain active when organized in a folder under JointGroup."""
        box1 = self.assembly.newObject("Part::Box", "Box1")
        box2 = self.assembly.newObject("Part::Box", "Box2")
        folder = self.jointgroup.newObject("App::DocumentObjectGroup", "JointFolder")
        joint = folder.newObject("App::FeaturePython", "NestedJoint")
        JointObject.Joint(joint, 0)
        self.doc.recompute()
        joint.Proxy.setJointConnectors(
            joint,
            [[box1, ["Face1", "Face1"]], [box2, ["Face1", "Face1"]]],
        )

        self.assertIn(joint, self.assembly.Joints)

    def test_create_grounded_joint(self):
        """Create a grounded joint in an assembly."""
        operation = "Create Grounded Joint Object"
        _msg("  Test '{}'".format(operation))

        groundedjoint = self.jointgroup.newObject("App::FeaturePython", "testJoint")
        self.assertTrue(
            groundedjoint, "'{}' failed (FeaturePython creation failed)".format(operation)
        )

        box = self.assembly.newObject("Part::Box", "Box")

        JointObject.GroundedJoint(groundedjoint, box)

        self.assertTrue(
            hasattr(groundedjoint, "ObjectToGround"),
            "'{}' failed: No attribute 'ObjectToGround'".format(operation),
        )
        self.assertTrue(
            groundedjoint.ObjectToGround == box,
            "'{}' failed: ObjectToGround not set correctly.".format(operation),
        )

    def test_grounded_joint_in_nested_folder_grounds_the_assembly(self):
        """A grounded joint organized in a folder of the joint group still grounds the
        assembly, as for the solver: Toggle Grounded must find it to unground the part,
        and inserting a component must not ground another one."""
        box = self.assembly.newObject("Part::Box", "Box")
        folder = self.jointgroup.newObject("App::DocumentObjectGroup", "JointFolder")
        subfolder = folder.newObject("App::DocumentObjectGroup", "JointSubFolder")
        grounded = subfolder.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounded, box)
        self.doc.recompute()

        self.assertTrue(self.assembly.isPartGrounded(box))
        with patch("UtilsAssembly.activeAssembly", return_value=self.assembly):
            self.assertTrue(UtilsAssembly.isAssemblyGrounded())
        self.assertEqual(UtilsAssembly.getGroundedJoints(self.assembly), [grounded])

    def test_toggle_grounded_joint(self):
        """test grounding and ungrounding a part, added because of github.com/freecad/freecad/issues/28440"""
        operation = "Toggle Grounded Joint"
        _msg("  Test '{}'".format(operation))

        box = self.assembly.newObject("Part::Box", "Box")

        # ground the part
        groundedjoint = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(groundedjoint, box)
        self.doc.recompute()

        # verify grounded
        self.assertTrue(
            hasattr(groundedjoint, "ObjectToGround"),
            "'{}' failed: No attribute 'ObjectToGround'".format(operation),
        )
        self.assertEqual(
            groundedjoint.ObjectToGround,
            box,
            "'{}' failed: ObjectToGround not set correctly".format(operation),
        )

        # unground the part
        self.doc.removeObject(groundedjoint.Name)
        self.doc.recompute()

        # verify no grounded joints remain in this part
        for joint in self.jointgroup.Group:
            if hasattr(joint, "ObjectToGround"):
                self.assertNotEqual(
                    joint.ObjectToGround,
                    box,
                    "'{}' failed: part still grounded after toggle".format(operation),
                )

    def test_find_placement(self):
        """Test find placement of joint."""
        operation = "Find placement"
        _msg("  Test '{}'".format(operation))

        joint = self.jointgroup.newObject("App::FeaturePython", "testJoint")
        JointObject.Joint(joint, 0)

        L = 2
        W = 3
        H = 7
        box = self.assembly.newObject("Part::Box", "Box")
        box.Length = L
        box.Width = W
        box.Height = H
        box.Placement = App.Placement(App.Vector(10, 20, 30), App.Rotation(15, 25, 35))

        # Step 0 : box with placement. No element selected
        ref = [self.assembly, [box.Name + ".", box.Name + "."]]
        plc = joint.Proxy.findPlacement(joint, ref)
        targetPlc = App.Placement(App.Vector(), App.Rotation())
        self.assertTrue(plc.isSame(targetPlc, 1e-6), "'{}' failed - Step 0".format(operation))

        # Step 1 : box with placement. Face + Vertex
        ref = [self.assembly, [box.Name + ".Face6", box.Name + ".Vertex7"]]
        plc = joint.Proxy.findPlacement(joint, ref)
        targetPlc = App.Placement(App.Vector(L, W, H), App.Rotation())
        self.assertTrue(plc.isSame(targetPlc, 1e-6), "'{}' failed - Step 1".format(operation))

        # Step 2 : box with placement. Edge + Vertex
        ref = [self.assembly, [box.Name + ".Edge8", box.Name + ".Vertex8"]]
        plc = joint.Proxy.findPlacement(joint, ref)
        targetPlc = App.Placement(App.Vector(L, W, 0), App.Rotation(0, -90, 270))
        self.assertTrue(plc.isSame(targetPlc, 1e-6), "'{}' failed - Step 2".format(operation))

        # Step 3 : box with placement. Vertex
        ref = [self.assembly, [box.Name + ".Vertex3", box.Name + ".Vertex3"]]
        plc = joint.Proxy.findPlacement(joint, ref)
        targetPlc = App.Placement(App.Vector(0, W, H), App.Rotation())
        _msg("  plc '{}'".format(plc))
        _msg("  targetPlc '{}'".format(targetPlc))
        self.assertTrue(plc.isSame(targetPlc, 1e-6), "'{}' failed - Step 3".format(operation))

        # Step 4 : box with placement. Face
        ref = [self.assembly, [box.Name + ".Face2", box.Name + ".Face2"]]
        plc = joint.Proxy.findPlacement(joint, ref)
        targetPlc = App.Placement(App.Vector(L, W / 2, H / 2), App.Rotation(0, -90, 180))
        _msg("  plc '{}'".format(plc))
        _msg("  targetPlc '{}'".format(targetPlc))
        self.assertTrue(plc.isSame(targetPlc, 1e-6), "'{}' failed - Step 4".format(operation))

    def test_solve_assembly(self):
        """Test solving an assembly."""
        operation = "Solve assembly"
        _msg("  Test '{}'".format(operation))

        box = self.assembly.newObject("Part::Box", "Box")
        box.Length = 10
        box.Width = 10
        box.Height = 10
        box.Placement = App.Placement(App.Vector(10, 20, 30), App.Rotation(15, 25, 35))

        box2 = self.assembly.newObject("Part::Box", "Box")
        box2.Length = 10
        box2.Width = 10
        box2.Height = 10
        box2.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation(45, 55, 65))

        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, box2)

        joint = self.jointgroup.newObject("App::FeaturePython", "testJoint")
        JointObject.Joint(joint, 0)

        refs = [
            [box2, ["Face6", "Vertex7"]],
            [box, ["Face6", "Vertex7"]],
        ]

        joint.Proxy.setJointConnectors(joint, refs)

        self.assertTrue(box.Placement.isSame(box2.Placement, 1e-6), "'{}'".format(operation))

    def test_presolve_keeps_joint_suppressed(self):
        """Changing an offset of a suppressed joint must not unsuppress it."""
        box = self.assembly.newObject("Part::Box", "Box")
        box2 = self.assembly.newObject("Part::Box", "Box")
        box2.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation())
        self.doc.recompute()
        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, box2)
        joint = self.jointgroup.newObject("App::FeaturePython", "testJoint")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        joint.Proxy.setJointConnectors(
            joint, [[box2, ["Face6", "Vertex7"]], [box, ["Face6", "Vertex7"]]]
        )
        self.assertTrue(box.Placement.isSame(box2.Placement, 1e-6))
        self.assertFalse(joint.Suppressed)

        joint.Suppressed = True
        # A suppressed joint has no effect: the part it joins must stay where it is.
        box.Placement = App.Placement(App.Vector(-100, 0, 0), App.Rotation())
        before = App.Placement(box.Placement)
        joint.Offset1 = App.Placement(App.Vector(0, 0, 5), App.Rotation())
        self.assertTrue(joint.Suppressed)
        self.assertTrue(box.Placement.isSame(before, 1e-6))

        joint.Proxy.flipOnePart(joint)
        self.assertTrue(joint.Suppressed)
        self.assertTrue(box.Placement.isSame(before, 1e-6))

    def test_clearing_second_reference_restores_presolved_part(self):
        """Removing the second reference while a joint is edited puts back the part the
        reference selection moved, also for Angle and Perpendicular joints, whose
        references are first tilted out of parallel."""
        for joint_type in ("Fixed", "Angle", "Perpendicular"):
            with self.subTest(joint_type=joint_type):
                grounded = self.assembly.newObject("Part::Box", "Grounded")
                moving = self.assembly.newObject("Part::Box", "Moving")
                moving.Placement = App.Placement(App.Vector(40, 50, 60), App.Rotation())
                self.doc.recompute()
                ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
                JointObject.GroundedJoint(ground, grounded)
                joint = self.jointgroup.newObject("App::FeaturePython", joint_type)
                JointObject.Joint(joint, JointObject.JointTypes.index(joint_type))
                if joint_type == "Angle":
                    joint.Angle = 30
                before = App.Placement(moving.Placement)
                first = [grounded, ["Face6", "Vertex7"]]

                joint.Proxy.setJointConnectors(joint, [first, [moving, ["Face6", "Vertex7"]]])
                self.assertFalse(moving.Placement.isSame(before, 1e-6))
                joint.Proxy.setJointConnectors(joint, [first])

                self.assertTrue(moving.Placement.isSame(before, 1e-6), str(moving.Placement))
                for obj in (joint, ground, moving, grounded):
                    self.doc.removeObject(obj.Name)

    def test_grounded_rigid_group_preserves_member_placements_on_solve(self):
        representative = self.assembly.newObject("Part::Box", "ARepresentative")
        grounded = self.assembly.newObject("Part::Box", "ZGrounded")
        representative.Placement.Base = App.Vector(10, 3, 2)
        grounded.Placement.Base = App.Vector(32, 7, 5)
        self.doc.recompute()

        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, grounded)
        group = self.jointgroup.newObject("App::FeaturePython", "RigidGroupJoint")
        # The solver chooses the representative by internal name, independent of member order.
        JointObject.RigidGroupJoint(group, [grounded, representative])
        self.doc.recompute()

        self.assertLess(representative.Name, grounded.Name)
        self.assertEqual(ground.ObjectToGround, grounded)
        self.assertNotIn("ReadOnly", representative.getPropertyStatus("Placement"))
        self.assertFalse(group.Suppressed)
        before = [(part, App.Placement(part.Placement)) for part in (representative, grounded)]

        self.assertEqual(self.assembly.solve(), 0)
        for part, placement in before:
            with self.subTest(part=part.Name):
                self.assertTrue(part.Placement.isSame(placement, 1e-6))

    def _rigid_group_kinematic_fixture(self):
        import Dynamics
        from CommandCreateSimulation import Motion

        ground = self.assembly.newObject("Part::Box", "Ground")
        driven = self.assembly.newObject("Part::Box", "Driven")
        member = self.assembly.newObject("Part::Box", "Member")
        other = self.assembly.newObject("Part::Box", "Other")
        member.Placement.Base = App.Vector(20, 0, 0)
        other.Placement.Base = App.Vector(40, 0, 0)
        grounding = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounding, ground)
        revolute = self.jointgroup.newObject("App::FeaturePython", "Revolute")
        JointObject.Joint(revolute, JointObject.JointTypes.index("Revolute"))
        revolute.Detach1 = revolute.Detach2 = True
        revolute.Reference1 = (ground, [""])
        revolute.Reference2 = (driven, [""])
        self.doc.recompute()

        study = Dynamics.create_study(self.assembly)
        study.EndTime = "1 s"
        study.OutputStep = "0.5 s"
        motion = self.doc.addObject("App::FeaturePython", "Motion")
        Motion(motion, "Angular", revolute, "initialValue + time")
        study.addObject(motion)
        return driven, member, other, study

    def _kinematic_end_positions(self, study):
        self.assertEqual(self.assembly.generateSimulation(study), 0)
        bodies = self.assembly.getSimulationResults()["Bodies"]
        return {name: App.Vector(*body["Placements"][-1][:3]) for name, body in bodies.items()}

    def test_kinematic_simulation_uses_rigid_groups_changed_since_last_solve(self):
        driven, member, other, study = self._rigid_group_kinematic_fixture()
        rotated = App.Rotation(App.Vector(0, 0, 1), 57.29577951308232)

        # Created after the last solve: the member must turn with the driven part.
        group = self.jointgroup.newObject("App::FeaturePython", "RigidGroup")
        JointObject.RigidGroupJoint(group, [driven, member])
        positions = self._kinematic_end_positions(study)
        self.assertIn(member.Name, positions)
        self.assertLess((positions[member.Name] - rotated.multVec(App.Vector(20, 0, 0))).Length, 1e-6)

        # Edited after a solve: the group now holds the other part, not the member.
        self.assertEqual(self.assembly.solve(), 0)
        group.ObjectsToRigidGroup = [driven, other]
        positions = self._kinematic_end_positions(study)
        self.assertNotIn(member.Name, positions)
        self.assertLess((positions[other.Name] - rotated.multVec(App.Vector(40, 0, 0))).Length, 1e-6)

    def test_kinematic_simulation_after_deleting_rigid_group_member(self):
        driven, member, other, study = self._rigid_group_kinematic_fixture()
        self.doc.UndoMode = 0  # really free the deleted member
        group = self.jointgroup.newObject("App::FeaturePython", "RigidGroup")
        JointObject.RigidGroupJoint(group, [driven, member])
        self.assertEqual(self.assembly.solve(), 0)

        # The last solve's rigid clusters still point to the deleted member.
        self.doc.removeObject(member.Name)
        positions = self._kinematic_end_positions(study)
        self.assertEqual(set(positions), {"Ground", driven.Name})

    def test_simulation_playback_after_deleting_a_simulated_part(self):
        driven, member, other, study = self._rigid_group_kinematic_fixture()
        self.doc.UndoMode = 0  # really free the deleted part
        fixed = self.jointgroup.newObject("App::FeaturePython", "Fixed")
        JointObject.Joint(fixed, JointObject.JointTypes.index("Fixed"))
        fixed.Detach1 = fixed.Detach2 = True
        fixed.Reference1 = (driven, [""])
        fixed.Reference2 = (member, [""])
        fixed.Placement1 = App.Placement(App.Vector(20, 0, 0), App.Rotation())
        self.assertEqual(self.assembly.generateSimulation(study), 0)
        last = self.assembly.numberOfFrames() - 1

        # The playback must not write to the deleted part; the others still move.
        self.doc.removeObject(fixed.Name)
        self.doc.removeObject(member.Name)
        self.assembly.updateForFrame(last)
        self.assertAlmostEqual(driven.Placement.Rotation.Angle, 1.0, places=6)

    def test_rigid_clusters_after_deleting_a_member(self):
        ground = self.assembly.newObject("Part::Box", "Ground")
        member = self.assembly.newObject("Part::Box", "Member")
        other = self.assembly.newObject("Part::Box", "Other")
        free = self.assembly.newObject("Part::Box", "Free")
        self.doc.UndoMode = 0  # really free the deleted part
        grounding = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounding, ground)
        group = self.jointgroup.newObject("App::FeaturePython", "RigidGroup")
        JointObject.RigidGroupJoint(group, [ground, member, other])
        self.doc.recompute()
        self.assertEqual(self.assembly.solve(), 0)
        self.assertTrue(self.assembly.isPartGrounded(other))

        # No solve rebuilds the clusters here: they must not name the deleted member,
        # and the remaining members stay one cluster.
        self.doc.removeObject(member.Name)
        self.assertTrue(self.assembly.isPartGrounded(other))
        self.assertFalse(self.assembly.isPartGrounded(free))

    def test_slider_limits_preserve_precision_in_asmt(self):
        ground = self.assembly.newObject("Part::Box", "Ground")
        moving = self.assembly.newObject("Part::Box", "Moving")
        moving.Placement.Base = App.Vector(0, 0, 5)
        self.doc.recompute()

        grounding = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounding, ground)
        slider = self.jointgroup.newObject("App::FeaturePython", "Slider")
        JointObject.Joint(slider, JointObject.JointTypes.index("Slider"))
        slider.Detach1 = slider.Detach2 = True
        slider.Reference1 = (ground, [""])
        slider.Reference2 = (moving, [""])
        self.doc.recompute()

        minimum, maximum = 2.3e-7, 9.8765432
        slider.LengthMin, slider.LengthMax = minimum, maximum
        slider.EnableLengthMin = slider.EnableLengthMax = True
        self.assertEqual((slider.LengthMin.Value, slider.LengthMax.Value), (minimum, maximum))

        exported = self._exported_asmt_limits("TranslationLimit")
        for suffix, value in (("Min", minimum), ("Max", maximum)):
            with self.subTest(limit=suffix):
                self.assertEqual(float(exported[slider.FullName + "-LimitLen" + suffix]), value)

        self.assertEqual(self.assembly.solve(), 0)

    def test_revolute_limits_preserve_precision_in_asmt(self):
        ground = self.assembly.newObject("Part::Box", "Ground")
        moving = self.assembly.newObject("Part::Box", "Moving")
        moving.Placement.Base = App.Vector(0, 0, 20)
        self.doc.recompute()

        grounding = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(grounding, ground)
        revolute = self.jointgroup.newObject("App::FeaturePython", "Revolute")
        JointObject.Joint(revolute, JointObject.JointTypes.index("Revolute"))
        revolute.Detach1 = revolute.Detach2 = True
        revolute.Reference1 = (ground, [""])
        revolute.Reference2 = (moving, [""])
        # Coincident joint frames place the initial angle inside the limits.
        revolute.Placement1.Base = App.Vector(0, 0, 20)

        minimum, maximum = -2.3e-7, 45.1234567
        revolute.AngleMin, revolute.AngleMax = minimum, maximum
        revolute.EnableAngleMin = revolute.EnableAngleMax = True
        self.doc.recompute()
        self.assertEqual((revolute.AngleMin.Value, revolute.AngleMax.Value), (minimum, maximum))

        exported = self._exported_asmt_limits("RotationLimit")
        radians = "*pi/180.0"
        for suffix, value in (("Min", minimum), ("Max", maximum)):
            with self.subTest(limit=suffix):
                expression = exported[revolute.FullName + "-LimitRot" + suffix]
                self.assertTrue(expression.endswith(radians), expression)
                self.assertEqual(float(expression.removesuffix(radians)), value)

        self.assertEqual(self.assembly.solve(), 0)

    def _exported_asmt_limits(self, record_type):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "JointLimits.asmt"
            self.assembly.exportAsASMT(str(path))
            lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]

        starts = [index for index, line in enumerate(lines) if line == record_type]
        self.assertEqual(len(starts), 2)
        exported = {}
        for start, end in zip(starts, starts[1:] + [len(lines)]):
            record = lines[start + 1 : end]
            name = record[record.index("Name") + 1]
            exported[name] = record[record.index("Limit") + 1]
        return exported

    def test_rack_pinion_with_slider_offset(self):
        """Rack and pinion joint whose rack slider has a yaw offset, see
        github.com/freecad/freecad/issues/17563"""
        operation = "Rack and pinion with slider offset"
        _msg("  Test '{}'".format(operation))

        ground = self.assembly.newObject("Part::Box", "Ground")
        ground.Length = 200
        ground.Width = 200
        ground.Height = 10

        rack = self.assembly.newObject("Part::Box", "Rack")
        rack.Length = 10
        rack.Width = 100
        rack.Height = 10
        rack.Placement.Base = App.Vector(50, 0, 10)

        pinion = self.assembly.newObject("Part::Cylinder", "Pinion")
        pinion.Radius = 10
        pinion.Height = 10
        pinion.Placement.Base = App.Vector(30, 50, 10)
        self.doc.recompute()

        # Attach to real faces, but specify the JCS explicitly so the test does
        # not depend on OpenCASCADE's orientation of those faces.
        along_rack = App.Rotation(App.Vector(1, 0, 0), -90)
        yaw_offset = App.Rotation(App.Vector(0, 0, 1), -90)

        slider = self.jointgroup.newObject("App::FeaturePython", "Slider")
        JointObject.Joint(slider, JointObject.JointTypes.index("Slider"))
        slider.Detach1 = True
        slider.Detach2 = True
        slider.Reference1 = (ground, ["Face1"])
        slider.Reference2 = (rack, ["Face1"])
        slider.Placement1 = App.Placement(App.Vector(), along_rack)
        slider.Placement2 = App.Placement(App.Vector(), along_rack * yaw_offset)

        rackPinion = self.jointgroup.newObject("App::FeaturePython", "RackPinion")
        JointObject.Joint(rackPinion, JointObject.JointTypes.index("RackPinion"))
        rackPinion.Detach1 = True
        rackPinion.Reference1 = (rack, ["Face1"])
        rackPinion.Reference2 = (pinion, ["Face1"])
        rackPinion.Placement1 = App.Placement(App.Vector(), along_rack)
        rackPinion.Distance = 10

        self.doc.recompute()

        slider_axis = UtilsAssembly.getJcsGlobalPlc(
            slider.Placement2, slider.Reference2
        ).Rotation.multVec(App.Vector(0, 0, 1))
        rack_axis = UtilsAssembly.getJcsGlobalPlc(
            rackPinion.Placement1, rackPinion.Reference1
        ).Rotation.multVec(App.Vector(0, 0, 1))
        self.assertLess(slider_axis.cross(rack_axis).Length, 1e-7)

        # The rack and pinion joint must reach the solver: it is silently dropped when
        # the rack cannot be identified from its slider. Look for its pitchRadius field
        # rather than its type name, which the solver derives from the compiler-specific
        # typeid name and is only readable with MSVC.
        with tempfile.TemporaryDirectory() as temp_dir:
            fileName = os.path.join(temp_dir, "rackPinion.asmt")
            self.assembly.exportAsASMT(fileName)
            with open(fileName) as asmt:
                content = asmt.read()
        self.assertIn(
            "pitchRadius",
            content,
            "'{}' failed - joint not exported; slider state: {}, rack-pinion state: {}; "
            "exported assembly: {}".format(
                operation, slider.State, rackPinion.State, content[-2500:]
            ),
        )

    def _point(self, sub):
        shape = Part.getShape(self.assembly, sub, App.Matrix(), True)
        self.assertGreater(len(shape.Vertexes), 0, sub)
        return shape.Vertexes[0].Point

    def _component(self, full):
        comp, rel = UtilsAssembly.getComponentReference(self.assembly, self.assembly, full)
        self.assertIsNotNone(comp, full)
        return comp, rel

    def _assert_marker(self, full, vertex_rel=None):
        comp, rel = self._component(full)
        if vertex_rel is None:
            vertex_rel = rel
        ref = (comp, [rel, vertex_rel])
        marker = UtilsAssembly.getJcsGlobalPlc(UtilsAssembly.findPlacement(ref), ref)
        gap = (marker.Base - self._point(full)).Length
        self.assertLess(gap, 1e-6, "marker gap {:.4f} mm".format(gap))
        return comp, rel, ref

    def _fixed_to_target(self, target, comp, rel, vertex_rel=None):
        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, target)
        joint = self.jointgroup.newObject("App::FeaturePython", "FixedJoint")
        JointObject.Joint(joint, 0)
        target_comp, target_rel = self._component(target.Name + ".Vertex1")
        if vertex_rel is None:
            vertex_rel = rel
        joint.Proxy.setJointConnectors(
            joint,
            [(target_comp, [target_rel, target_rel]), (comp, [rel, vertex_rel])],
        )
        self.doc.recompute()
        self.assertEqual(self.assembly.solve(), 0)

    def _box(self, parent, name, length, width, height, placement):
        maker = parent.newObject if hasattr(parent, "newObject") else parent.addObject
        box = maker("Part::Box", name)
        box.Length = length
        box.Width = width
        box.Height = height
        box.Placement = placement
        return box

    def _linear_array(self, linked, occurrences, offset, spacing=False):
        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        array.LinkedObject = linked
        array.Occurrences = occurrences
        array.Offset = offset
        array.ShowElement = True
        if spacing:
            array.Mode = "Spacing"
        return array

    def _move(self, obj, placement):
        if hasattr(self.doc, "commitCompatibilityMutation"):

            def mutate():
                obj.Placement = placement
                return True

            committed = self.doc.commitCompatibilityMutation(
                mutate, structural=True, recompute=True
            )
            self.assertTrue(committed["committed"], committed)
        else:
            obj.Placement = placement
        self.doc.recompute()
        self.assertEqual(self.assembly.solve(), 0)

    def _assert_stored(self, true, target, ref, limit, solved_limit=None):
        stored = UtilsAssembly.getJcsGlobalPlc(self.doc.getObject("FixedJoint").Placement2, ref)
        gap = (stored.Base - true).Length
        self.assertLess(gap, limit, "stored gap {:.4f} mm".format(gap))
        solved_limit = limit if solved_limit is None else solved_limit
        solved = (true - self._point(target.Name + ".Vertex1")).Length
        self.assertLess(solved, solved_limit, "solved gap {:.4f} mm".format(solved))

    def _circle(self, face_sub):
        edge = Part.getShape(self.assembly, face_sub, App.Matrix(), True).getElement("Edge1")
        self.assertEqual(edge.Curve.TypeId, "Part::GeomCircle", face_sub)
        return edge.Curve.Location

    def _axes(self, face_full):
        dot = face_full.rfind(".")
        shape = Part.getShape(self.assembly, face_full[: dot + 1], App.Matrix(), True)
        face = shape.getElement(face_full[dot + 1 :])
        edge = face.getElement("Edge2")
        self.assertEqual(edge.Curve.TypeId, "Part::GeomBSplineCurve", face_full)
        axes = [
            other.Surface
            for other in shape.Faces
            if other.Surface.TypeId == "Part::GeomCylinder"
            and any(
                item.Curve.TypeId == "Part::GeomBSplineCurve"
                and item.CenterOfGravity == edge.CenterOfGravity
                and item.Length == edge.Length
                for item in other.Edges
            )
        ]
        line1 = Part.Line(axes[0].Center, axes[0].Center + axes[0].Axis)
        line2 = Part.Line(axes[1].Center, axes[1].Center + axes[1].Axis)
        point = line1.intersect(line2, Part.Precision.confusion())[0]
        return App.Vector(point.X, point.Y, point.Z)

    def test_link_array_fixed_joint_uses_inner_source_placement_once(self):
        _msg("  Test 'Link array joint matches inner source placement'")
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Assembly::JointGroup", "SubJoints")
        source = self._box(
            sub,
            "Source",
            10,
            20,
            30,
            App.Placement(App.Vector(0, 40, 15), App.Rotation(App.Vector(0, 0, 1), 90)),
        )
        array = self._linear_array(sub, 2, 100)
        target = self._box(
            self.assembly,
            "Target",
            10,
            20,
            30,
            App.Placement(App.Vector(0, 200, 0), App.Rotation()),
        )
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = sub
        plain.Placement = App.Placement(App.Vector(0, -80, 0), App.Rotation())
        self.doc.recompute()

        element = array.ElementList[1]
        self.assertGreater(element.Placement.Base.x, 50)
        full = "{}.{}.Sub.Source.Vertex1".format(array.Name, element.Name)
        comp, rel, _ref = self._assert_marker(full)
        edge_comp, edge_rel = self._component(
            "{}.{}.Sub.Source.Edge1".format(array.Name, element.Name)
        )
        edge_ref = (edge_comp, [edge_rel, rel])
        edge_marker = UtilsAssembly.getJcsGlobalPlc(UtilsAssembly.findPlacement(edge_ref), edge_ref)
        edge_gap = (edge_marker.Base - self._point(full)).Length
        self.assertLess(edge_gap, 1e-6, "marker gap {:.4f} mm".format(edge_gap))
        plain_full = "Plain.Sub.Source.Vertex1"
        _plain_comp, _plain_rel, plain_ref = self._assert_marker(plain_full)
        self.assertEqual(UtilsAssembly.getObject(plain_ref).Name, source.Name)

        self._fixed_to_target(target, comp, rel)
        solved = (self._point(full) - self._point(target.Name + ".Vertex1")).Length
        self.assertLess(solved, 1e-5, "solved gap {:.4f} mm".format(solved))

    def test_link_array_fixed_joint_ignores_source_object_placement(self):
        _msg("  Test 'Link array joint ignores source object placement'")
        source = self._box(
            self.doc, "Source", 10, 20, 30, App.Placement(App.Vector(0, 80, 15), App.Rotation())
        )
        array = self._linear_array(source, 2, 100)
        target = self._box(
            self.assembly,
            "Target",
            10,
            20,
            30,
            App.Placement(App.Vector(0, 200, 0), App.Rotation()),
        )
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        self.doc.recompute()

        element = array.ElementList[1]
        full = "{}.{}.{}.Vertex1".format(array.Name, element.Name, source.Name)
        comp, rel, _ref = self._assert_marker(full)
        self._assert_marker(plain.Name + ".Vertex1")

        self._fixed_to_target(target, comp, rel)
        solved = (self._point(full) - self._point(target.Name + ".Vertex1")).Length
        self.assertLess(solved, 1e-5, "solved gap {:.4f} mm".format(solved))

    def test_link_array_joint_follows_moved_inner_body(self):
        _msg("  Test 'Link array joint follows a moved inner body'")
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Assembly::JointGroup", "SubJoints")
        inner = self._box(
            sub, "InnerBox", 10, 10, 10, App.Placement(App.Vector(0, 30, 0), App.Rotation())
        )
        array = self._linear_array(sub, 3, 120, spacing=True)
        target = self._box(self.assembly, "Target", 20, 20, 20, App.Placement())
        self.doc.recompute()

        full = "{}.{}.Sub.InnerBox.Vertex1".format(array.Name, array.ElementList[1].Name)
        comp, rel, ref = self._assert_marker(full)
        self._fixed_to_target(target, comp, rel)
        self._assert_stored(self._point(full), target, ref, 1e-6)

        self._move(inner, App.Placement(App.Vector(0, 70, 0), App.Rotation()))
        self._assert_stored(self._point(full), target, ref, 1e-6)

    def test_link_array_joint_follows_moved_inner_cylinder_bottom(self):
        _msg("  Test 'Link array joint follows a moved cylinder bottom circle'")
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Assembly::JointGroup", "SubJoints")
        inner = sub.newObject("Part::Cylinder", "InnerCyl")
        inner.Radius = 5
        inner.Height = 10
        inner.Placement = App.Placement(App.Vector(0, 30, 0), App.Rotation())
        array = self._linear_array(sub, 3, 120, spacing=True)
        target = self._box(self.assembly, "Target", 20, 20, 20, App.Placement())
        self.doc.recompute()

        bottom_index = None
        bottom_face = None
        for index, face in enumerate(inner.Shape.Faces, 1):
            if face.Surface.TypeId != "Part::GeomPlane":
                continue
            if bottom_face is None or face.CenterOfGravity.z < bottom_face.CenterOfGravity.z:
                bottom_face = face
                bottom_index = index
        self.assertEqual(len(bottom_face.Edges), 1)
        self.assertEqual(bottom_face.getElement("Edge1").Curve.TypeId, "Part::GeomCircle")
        self.assertNotEqual(inner.Shape.getElement("Edge1").Curve.TypeId, "Part::GeomCircle")

        element = array.ElementList[1]
        face_full = "{}.{}.Sub.InnerCyl.Face{}".format(array.Name, element.Name, bottom_index)
        comp, face_rel = self._component(face_full)
        _edge_comp, edge_rel = self._component(
            "{}.{}.Sub.InnerCyl.Edge1".format(array.Name, element.Name)
        )
        self.assertTrue(face_rel.endswith("Face{}".format(bottom_index)), face_rel)
        self.assertTrue(edge_rel.endswith("Edge1"), edge_rel)
        ref = (comp, [face_rel, edge_rel])
        marker = UtilsAssembly.getJcsGlobalPlc(UtilsAssembly.findPlacement(ref), ref)
        gap = (marker.Base - self._circle(face_full)).Length
        self.assertLess(gap, 1e-6, "marker gap {:.4f} mm".format(gap))

        self._fixed_to_target(target, comp, face_rel, edge_rel)
        self._assert_stored(self._circle(face_full), target, ref, 1e-6)
        self._move(inner, App.Placement(App.Vector(0, 70, 0), App.Rotation()))
        self._assert_stored(self._circle(face_full), target, ref, 1e-6)

    def test_link_array_joint_follows_moved_cylinder_intersection(self):
        _msg("  Test 'Link array joint follows a moved cylinder intersection'")
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Assembly::JointGroup", "SubJoints")
        inner = sub.newObject("Part::Feature", "Fusion")
        inner.Shape = Part.makeCylinder(5, 40).fuse(
            Part.makeCylinder(8, 40, App.Vector(-20, 0, 20), App.Vector(1, 0, 0))
        )
        inner.Placement = App.Placement(App.Vector(0, 30, 0), App.Rotation())
        array = self._linear_array(sub, 2, 100)
        target = self._box(self.assembly, "Target", 20, 20, 20, App.Placement())
        self.doc.recompute()

        full = "{}.{}.Sub.Fusion.Face1".format(array.Name, array.ElementList[1].Name)
        comp, rel = self._component(full)
        _edge_comp, edge_rel = self._component(full.replace("Face1", "Edge2"))
        ref = (comp, [rel, edge_rel])
        marker = UtilsAssembly.getJcsGlobalPlc(UtilsAssembly.findPlacement(ref), ref)
        gap = (marker.Base - self._axes(full)).Length
        self.assertLess(gap, 1e-6, "marker gap {:.4f} mm".format(gap))
        self._fixed_to_target(target, comp, rel, edge_rel)
        self._assert_stored(self._axes(full), target, ref, 1e-6)
        self._move(inner, App.Placement(App.Vector(0, 70, 0), App.Rotation()))
        self._assert_stored(self._axes(full), target, ref, 1e-6)

    def _check_pattern_array_joint(self, kind):
        _msg("  Test 'Link array joint on a {} pattern'".format(kind.lower()))
        sub = self.doc.addObject("Assembly::AssemblyObject", "Sub")
        sub.newObject("Assembly::JointGroup", "SubJoints")
        rotation = App.Rotation(App.Vector(0, 0, 1), 90)
        inner = self._box(
            sub, "InnerBox", 10, 10, 10, App.Placement(App.Vector(0, 30, 15), rotation)
        )
        array = self.assembly.newObject("Part::LinkArray" + kind, "Array")
        array.LinkedObject = sub
        array.ShowElement = True
        if kind == "Circular":
            array.Axis = (None, ["Z_Axis"])
            array.BinormalAxis = (None, ["Y_Axis"])
        elif kind in ("Path", "Point"):
            pattern = self.doc.addObject("Part::Feature", "Pattern")
            pattern.Shape = Part.makePolygon([App.Vector(), App.Vector(120, 0, 0)])
            if kind == "Path":
                array.Path = (pattern, ["Edge1"])
                array.Count = 2
            else:
                array.PointObject = pattern
        target = self._box(self.assembly, "Target", 20, 20, 20, App.Placement())
        self.doc.recompute()

        self.assertGreaterEqual(len(array.ElementList), 2)
        element = array.ElementList[1]
        self.assertFalse(element.Placement.isIdentity())
        full = "{}.{}.Sub.InnerBox.Vertex1".format(array.Name, element.Name)
        comp, rel, ref = self._assert_marker(full)
        self._fixed_to_target(target, comp, rel)
        solved = (self._point(full) - self._point(target.Name + ".Vertex1")).Length
        self.assertLess(solved, 1e-5, "solved gap {:.4f} mm".format(solved))
        self._move(inner, App.Placement(App.Vector(0, 70, 15), rotation))
        self._assert_stored(self._point(full), target, ref, 1e-6, 1e-5)

    def test_link_array_replaces_link_component(self):
        """A link array made from a component that is a link takes its place: same linked
        object and placement, and the joints of the component go to the first element"""
        _msg("  Test 'Link array replaces a link component'")
        source = self._box(
            self.doc, "Source", 10, 20, 30, App.Placement(App.Vector(0, 80, 15), App.Rotation())
        )
        target = self._box(self.assembly, "Target", 10, 20, 30, App.Placement())
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        plain.Placement = App.Placement(
            App.Vector(50, 0, 0), App.Rotation(App.Vector(0, 0, 1), 30)
        )
        other = self.assembly.newObject("App::Link", "Other")
        other.LinkedObject = source
        self.doc.recompute()

        comp, rel = self._component(plain.Name + ".Vertex1")
        self._fixed_to_target(target, comp, rel)
        joint = self.doc.getObject("FixedJoint")
        otherComp, otherRel = self._component(other.Name + ".Vertex1")
        otherJoint = self.jointgroup.newObject("App::FeaturePython", "OtherJoint")
        JointObject.Joint(otherJoint, 0)
        targetComp, targetRel = self._component(target.Name + ".Vertex2")
        otherJoint.Proxy.setJointConnectors(
            otherJoint,
            [(targetComp, [targetRel, targetRel]), (otherComp, [otherRel, otherRel])],
        )
        self.doc.recompute()
        self.assertEqual(self.assembly.solve(), 0)
        placement = plain.Placement
        point = self._point(plain.Name + ".Vertex1")

        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        array.Occurrences = 3
        array.Offset = 100
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        self.doc.recompute()

        self.assertIsNone(self.doc.getObject("Plain"))
        self.assertEqual(array.LinkedObject, source)
        self.assertTrue(array.Placement.isSame(placement, 1e-9))
        first = array.ElementList[0].Name
        self.assertEqual(joint.Reference2[0], array)
        self.assertEqual(list(joint.Reference2[1]), [first + ".Vertex1"] * 2)
        # The joint of another component is left alone
        self.assertEqual(otherJoint.Reference2[0], other)
        self.assertEqual(list(otherJoint.Reference2[1]), ["Vertex1", "Vertex1"])

        self.assertEqual(self.assembly.solve(), 0)
        moved = self._point("{}.{}.Vertex1".format(array.Name, first))
        self.assertLess((moved - point).Length, 1e-5)
        self.assertLess((moved - self._point(target.Name + ".Vertex1")).Length, 1e-5)

    def test_link_array_replaces_grounded_link_component(self):
        """The grounding of a link component goes to the link array that replaces it"""
        _msg("  Test 'Link array replaces a grounded link component'")
        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, plain)
        self.doc.recompute()

        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        self.doc.recompute()

        self.assertIsNone(self.doc.getObject("Plain"))
        self.assertEqual(ground.ObjectToGround, array)

    def test_link_array_replaces_link_component_of_rigid_group(self):
        """The link array that replaces a link component takes its place in its rigid groups.
        The group lost the component, so the array no longer moved with the other members."""
        _msg("  Test 'Link array replaces a link component of a rigid group'")
        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        other = self._box(
            self.assembly, "Other", 10, 20, 30, App.Placement(App.Vector(0, 0, 50), App.Rotation())
        )
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        plain.Placement = App.Placement(App.Vector(30, 0, 0), App.Rotation())
        self.doc.recompute()
        group = self.jointgroup.newObject("App::FeaturePython", "RigidGroupJoint")
        JointObject.RigidGroupJoint(group, [other, plain])
        self.doc.recompute()

        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        self.doc.recompute()

        self.assertEqual(group.ObjectsToRigidGroup, [other, array])
        relative = App.Placement(App.Vector(30, 0, -50), App.Rotation())
        self.assertTrue(group.RigidPlacements[1].isSame(relative, 1e-9), group.RigidPlacements)

    def test_link_array_replaces_link_component_everywhere(self):
        """Simulation inputs, snapshots and exploded views of a link component refer to the
        link array that replaces it. They silently lost the component."""
        _msg("  Test 'Link array replaces a link component everywhere'")
        import CommandCreateSnapshot
        import Dynamics
        import PointMeasurement

        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        other = self._box(self.assembly, "Other", 10, 20, 30, App.Placement())
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        plain.Placement = App.Placement(App.Vector(50, 0, 0), App.Rotation())
        self.doc.recompute()
        study = Dynamics.create_study(self.assembly)
        load = Dynamics.create_load(study, "SpringDamper", plain, body_j=other)
        attached = Dynamics.create_load(study, "Force", plain)
        attached.AttachmentSupport = (plain, "Face6")
        attached.MapMode = "FlatFace"
        self.doc.recompute()
        position = App.Placement(attached.Placement)
        self.assertGreater(position.Base.z, 1)
        attachment = App.Placement(load.AttachmentI)
        velocity = Dynamics.create_initial_velocity(study, "Linear", plain)
        contact = Dynamics.create_contact(study, other, plain)
        excluding = Dynamics.create_contact(study, mode=Dynamics.Contact.MODES[1])
        Dynamics.set_contact_exclusions(excluding, [(other, plain)])
        measurement = PointMeasurement.create(study)
        measurement.Point = (plain, ["Vertex1"])
        snapshot = UtilsAssembly.getSnapshotGroup(self.assembly).newObject(
            "App::FeaturePython", "Snapshot"
        )
        CommandCreateSnapshot.Snapshot(snapshot)
        captured = [obj.Name for obj in snapshot.Components]
        step = self.assembly.newObject("App::FeaturePython", "Move")
        # As an ExplodedViewStep, whose module needs the GUI
        step.addProperty("App::PropertyXLinkSubHidden", "References")
        step.References = [self.assembly, ["Other.", "Plain."]]

        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        self.doc.recompute()

        first = array.ElementList[0].Name + "."
        self.assertEqual((load.BodyI, load.BodyJ), (array, other))
        self.assertTrue(load.AttachmentI.isSame(attachment, 1e-9), load.AttachmentI)
        self.assertEqual(attached.BodyI, array)
        self.assertEqual(attached.AttachmentSupport, [(array, (first + "Face6",))])
        self.assertNotIn("Invalid", attached.State)
        self.assertTrue(attached.Placement.isSame(position, 1e-9), attached.Placement)
        self.assertEqual(velocity.Component, array)
        self.assertEqual((contact.ComponentI, contact.ComponentJ), (other, array))
        self.assertEqual(Dynamics.contact_exclusions(excluding), [(other, array)])
        self.assertEqual(measurement.Point, (array, [first + "Vertex1"]))
        self.assertEqual(
            [obj.Name for obj in snapshot.Components],
            ["Array" if name == "Plain" else name for name in captured],
        )
        self.assertEqual(len(snapshot.Placements), len(captured))
        self.assertEqual(list(step.References[1]), ["Other.", "Array."])

    def _joint_to_part_in_sub_assembly(self, link_type, levels):
        """A joint of the assembly to a face of a link, "Plain", in a sub-assembly that the
        assembly links to through 'levels' links"""
        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        inner = self.doc.addObject("Assembly::AssemblyObject", "Inner")
        plain = inner.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        plain.Placement.Base = App.Vector(5, 6, 7)
        for level in range(levels):
            last = level == levels - 1
            outer = self.assembly
            if not last:
                outer = self.doc.addObject("Assembly::AssemblyObject", "Outer")
            link = outer.newObject(link_type, "SubLink")
            link.LinkedObject = inner
            self.doc.recompute()
            inner = outer
        link.Placement.Base = App.Vector(100, 0, 0)
        target = self._box(self.assembly, "Target", 10, 20, 30, App.Placement())
        self.doc.recompute()
        path = ""
        obj = link
        while not path.startswith("Plain") and ".Plain" not in path:
            path += next(s for s in obj.getSubObjects() if s.startswith(("Plain", "SubLink")))
            obj = link.getSubObject(path, 1)
        self._fixed_to_target(target, link, path + "Face6", path + "Vertex1")
        joint = self.doc.getObject("FixedJoint")
        self.assertNotIn("Invalid", joint.State)
        self.assertGreater(joint.Placement2.Base.Length, 1)
        return plain, link, joint, path

    def _check_replaced_in_joints_of_parent_assembly(self, levels):
        """A joint of an assembly to a part of its sub-assembly holds the path to that part.
        The path led nowhere after the replacement, and the joint moved to the origin without
        any message."""
        plain, link, joint, path = self._joint_to_part_in_sub_assembly("App::Link", levels)
        step = self.assembly.newObject("App::FeaturePython", "Move")
        step.addProperty("App::PropertyXLinkSubHidden", "References")
        step.References = [self.assembly, [f"{link.Name}.{path}"]]
        placement = App.Placement(link.Placement)
        before = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)

        inner = plain.getParentGeoFeatureGroup()
        array = inner.newObject("Part::LinkArrayLinear", "Array")
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        self.doc.recompute()
        self.assembly.solve()

        new_path = path.replace("Plain", array.Name)
        first = new_path + array.ElementList[0].Name + "."
        self.assertEqual(joint.Reference2, (link, [first + "Face6", first + "Vertex1"]))
        self.assertNotIn("Invalid", joint.State)
        after = UtilsAssembly.getJcsGlobalPlc(joint.Placement2, joint.Reference2)
        self.assertTrue(after.isSame(before, 1e-6), f"{after} != {before}")
        self.assertTrue(link.Placement.isSame(placement, 1e-6), link.Placement)
        self.assertEqual(list(step.References[1]), [f"{link.Name}.{new_path}"])

    def test_link_array_replaces_component_in_joints_of_parent_assembly(self):
        self._check_replaced_in_joints_of_parent_assembly(1)

    def test_link_array_replaces_component_in_joints_two_assemblies_up(self):
        self._check_replaced_in_joints_of_parent_assembly(2)

    def _check_joint_to_missing_part_of_sub_assembly(self, replaced):
        """The parts of an assembly link are copies, made again when a part of its assembly is
        replaced or deleted. The joint to such a part moved to the origin of the assembly link
        without any message."""
        plain, _link, joint, _path = self._joint_to_part_in_sub_assembly(
            "Assembly::AssemblyLink", 1
        )
        placement = App.Placement(joint.Placement2)
        if replaced:
            inner = plain.getParentGeoFeatureGroup()
            array = inner.newObject("Part::LinkArrayLinear", "Array")
            UtilsAssembly.replaceComponentByLinkArray(plain, array)
        else:
            self.doc.removeObject(plain.Name)
        self.doc.recompute()
        self.assertIn("Invalid", joint.State)
        self.assertTrue(joint.Placement2.isSame(placement, 1e-9), joint.Placement2)

    def test_joint_to_replaced_part_of_sub_assembly_is_invalid(self):
        self._check_joint_to_missing_part_of_sub_assembly(True)

    def test_joint_to_deleted_part_of_sub_assembly_is_invalid(self):
        self._check_joint_to_missing_part_of_sub_assembly(False)

    def test_link_array_replacement_is_redone_with_its_joint(self):
        """A joint was computed as soon as redo gave it its reference to the array, which had
        no elements yet. The joint was then invalid."""
        _msg("  Test 'Link array replacement is redone with its joint'")
        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        target = self._box(self.assembly, "Target", 10, 20, 30, App.Placement())
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        self.doc.recompute()
        self._fixed_to_target(target, plain, "Face6", "Vertex1")
        joint = self.doc.getObject("FixedJoint")
        self.doc.UndoMode = 1
        self.doc.openTransaction("Array")
        array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
        UtilsAssembly.replaceComponentByLinkArray(plain, array)
        # The panel of the array changes it before it closes
        array.Occurrences = 3
        array.recompute()
        self.doc.commitTransaction()
        placement = App.Placement(joint.Placement2)

        self.doc.undo()
        self.assertEqual(joint.Reference2[0], self.doc.getObject("Plain"))
        self.doc.redo()
        self.assertEqual(joint.Reference2[0], self.doc.getObject("Array"))
        self.assertNotIn("Invalid", joint.State)
        self.assertTrue(joint.Placement2.isSame(placement, 1e-9), joint.Placement2)

    def test_snapshot_survives_cancelled_link_array(self):
        """The rollback removes the array first, then brings the component back. The snapshot
        took the removal for a deleted component and dropped its placement."""
        _msg("  Test 'Snapshot survives a cancelled link array'")
        import CommandCreateSnapshot

        source = self._box(self.doc, "Source", 10, 20, 30, App.Placement())
        plain = self.assembly.newObject("App::Link", "Plain")
        plain.LinkedObject = source
        self._box(self.assembly, "Other", 10, 20, 30, App.Placement())
        self.doc.recompute()
        snapshot = UtilsAssembly.getSnapshotGroup(self.assembly).newObject(
            "App::FeaturePython", "Snapshot"
        )
        CommandCreateSnapshot.Snapshot(snapshot)
        count = len(snapshot.Components)
        for end in ("abort", "undo"):
            with self.subTest(end=end):
                self.doc.UndoMode = 1
                self.doc.openTransaction("Array")
                array = self.assembly.newObject("Part::LinkArrayLinear", "Array")
                UtilsAssembly.replaceComponentByLinkArray(self.doc.getObject("Plain"), array)
                if end == "abort":
                    self.doc.abortTransaction()
                else:
                    self.doc.commitTransaction()
                    self.doc.undo()
                self.assertIn(self.doc.getObject("Plain"), snapshot.Components)
                self.assertEqual(len(snapshot.Components), count)
                self.assertEqual(len(snapshot.Placements), count)
                self.assertEqual(len(snapshot.Visibilities), count)

    def test_link_array_joint_on_polar_pattern(self):
        self._check_pattern_array_joint("Polar")

    def test_link_array_joint_on_circular_pattern(self):
        self._check_pattern_array_joint("Circular")

    def test_link_array_joint_on_path_pattern(self):
        self._check_pattern_array_joint("Path")

    def test_link_array_joint_on_point_pattern(self):
        self._check_pattern_array_joint("Point")

    def test_undo_solve_after_part_deleted(self):
        """undoSolve() must skip parts deleted since the solve instead of using
        dangling pointers (access violation)."""
        operation = "Undo solve after a part was deleted"
        _msg("  Test '{}'".format(operation))

        grounded = self.assembly.newObject("Part::Box", "Grounded")
        deleted = self.assembly.newObject("Part::Box", "Deleted")
        kept = self.assembly.newObject("Part::Box", "Kept")
        self.doc.recompute()

        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, grounded)
        for part in (deleted, kept):
            joint = self.jointgroup.newObject("App::FeaturePython", "Fixed" + part.Name)
            JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
            joint.Proxy.setJointConnectors(
                joint,
                [[grounded, ["Face6", "Vertex7"]], [part, ["Face6", "Vertex7"]]],
            )
        self.doc.recompute()

        self.assertEqual(self.assembly.solve(True), 0)
        solved = App.Placement(kept.Placement)

        kept.Placement = App.Placement(App.Vector(100, 200, 300), App.Rotation())
        self.doc.removeObject("Fixed" + deleted.Name)
        self.doc.removeObject(deleted.Name)

        self.assembly.undoSolve()

        self.assertTrue(
            kept.Placement.isSame(solved, 1e-7),
            "'{}' failed - {} not restored to {}".format(operation, kept.Placement, solved),
        )

    def test_undo_solve_ignores_objects_created_after_a_part_was_freed(self):
        """undoSolve() must not write a freed part's saved placement onto a new object
        that the allocator placed at the same address."""
        self.doc.UndoMode = 0  # really free the deleted part
        grounded = self.assembly.newObject("Part::Box", "Grounded")
        deleted = self.assembly.newObject("Part::Box", "Deleted")
        deleted.Placement = App.Placement(App.Vector(7.25, 8.5, 9.75), App.Rotation())
        self.doc.recompute()

        ground = self.jointgroup.newObject("App::FeaturePython", "GroundedJoint")
        JointObject.GroundedJoint(ground, grounded)
        joint = self.jointgroup.newObject("App::FeaturePython", "FixedDeleted")
        JointObject.Joint(joint, JointObject.JointTypes.index("Fixed"))
        joint.Proxy.setJointConnectors(
            joint, [[grounded, ["Face6", "Vertex7"]], [deleted, ["Face6", "Vertex7"]]]
        )
        self.doc.recompute()
        self.assertEqual(self.assembly.solve(True), 0)

        self.doc.removeObject(joint.Name)
        self.doc.removeObject(deleted.Name)
        far = App.Placement(App.Vector(1000, 0, 0), App.Rotation())
        fresh = []
        for i in range(200):
            box = self.doc.addObject("Part::Box", "Fresh{}".format(i))
            box.Placement = far
            fresh.append(box)

        self.assembly.undoSolve()

        moved = [box.Name for box in fresh if not box.Placement.isSame(far, 1e-9)]
        self.assertEqual(moved, [])
