# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2018 Bernd Hahnebach <bernd@bimstatik.org>              *
# *                                                                         *
# *   This file is part of the FreeCAD CAx development system.              *
# *                                                                         *
# *   This program is free software; you can redistribute it and/or modify  *
# *   it under the terms of the GNU Lesser General Public License (LGPL)    *
# *   as published by the Free Software Foundation; either version 2 of     *
# *   the License, or (at your option) any later version.                   *
# *   for detail see the LICENCE text file.                                 *
# *                                                                         *
# *   This program is distributed in the hope that it will be useful,       *
# *   but WITHOUT ANY WARRANTY; without even the implied warranty of        *
# *   MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the         *
# *   GNU Library General Public License for more details.                  *
# *                                                                         *
# *   You should have received a copy of the GNU Library General Public     *
# *   License along with this program; if not, write to the Free Software   *
# *   Foundation, Inc., 59 Temple Place, Suite 330, Boston, MA  02111-1307  *
# *   USA                                                                   *
# *                                                                         *
# ***************************************************************************

__title__ = "Solver elmer FEM unit tests"
__author__ = "Bernd Hahnebach"
__url__ = "https://www.freecad.org"

import re
import unittest
from os.path import join
from unittest import mock

import FreeCAD

from femsolver.elmer import writer
from . import support_utils as testtools
from .support_utils import fcc_print
from .support_utils import get_namefromdef


class TestSolverElmer(unittest.TestCase):
    fcc_print("import TestSolverElmer")

    # ********************************************************************************************
    def setUp(self):
        # setUp is executed before every test

        # new document
        self.document = FreeCAD.newDocument(self.__class__.__name__)

        # more inits
        self.pre_dir_name = "solver_elmer_"
        self.ending = ".sif"
        self.infilename = "case"
        self.test_file_dir = join(testtools.get_fem_test_home_dir(), "elmer")
        # set Units
        # since in Elmer writer the FreeCAD pref is used, here we need to set the FreeCAD pref
        # the use of FreeCAD.Units.setScheme would not take affect because the pref is not changed
        # see https://forum.freecad.org/viewtopic.php?t=48451
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Units")
        self.saved_unit_schema = param.GetInt("UserSchema")

    # ********************************************************************************************
    def tearDown(self):
        # set back unit unit schema
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Units")
        unit_schema = param.GetInt("UserSchema")
        if unit_schema != self.saved_unit_schema:
            fcc_print(f"Reset unit schema back to {self.saved_unit_schema}")
            param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Units")
            param.SetInt("UserSchema", self.saved_unit_schema)

        # tearDown is executed after every test
        FreeCAD.closeDocument(self.document.Name)
        fcc_print("")

    # ********************************************************************************************
    def test_00print(self):
        # since method name starts with 00 this will be run first
        # this test just prints a line with stars

        fcc_print(
            "\n{0}\n{1} run FEM TestSolverElmer tests {2}\n{0}".format(
                100 * "*", 10 * "*", 55 * "*"
            )
        )

    # ********************************************************************************************
    def set_unit_schema(self, new_unit_schema=0):
        fcc_print(
            "\nSaved unit schema: {}. Set unit schema to {}.".format(
                self.saved_unit_schema, new_unit_schema
            )
        )
        param = FreeCAD.ParamGet("User parameter:BaseApp/Preferences/Units")
        param.SetInt("UserSchema", new_unit_schema)

    # ********************************************************************************************
    def test_box_static_0_mm(self):
        fcc_print("")
        self.set_unit_schema(0)  # mm/kg/s

        # set up the Elmer static analysis example
        from femexamples.boxanalysis_static import setup

        setup(self.document, "elmer", test_mode=True)

        # for information:
        # elmer needs gmsh mesho object
        # FIXME error message on Python solver run
        # the examples do use a gmsh mesh object thus ok

        base_name = get_namefromdef("test_")
        analysis_dir = testtools.get_fem_test_tmp_dir(self.pre_dir_name + base_name)

        # save the file
        save_fc_file = join(analysis_dir, base_name + ".FCStd")
        # fcc_print("Save FreeCAD file to {}...".format(save_fc_file))
        self.document.saveAs(save_fc_file)

        # write input files
        # fcc_print("Checking FEM input file writing for Elmer solver framework solver ...")
        w = writer.Writer(self.document.SolverElmer, analysis_dir, testmode=True)
        w.write_solver_input()

        fcc_print("Test writing STARTINFO file")
        startinfo_given = join(self.test_file_dir, "ELMERSOLVER_STARTINFO")
        startinfo_totest = join(analysis_dir, "ELMERSOLVER_STARTINFO")
        # fcc_print("Comparing {} to {}".format(startinfo_given, startinfo_totest))
        ret = testtools.compare_files(startinfo_given, startinfo_totest)
        self.assertFalse(ret, f"STARTINFO write file test failed.\n{ret}")

        fcc_print("Test writing case file")
        casefile_given = join(self.test_file_dir, base_name + self.ending)
        casefile_totest = join(analysis_dir, self.infilename + self.ending)
        # fcc_print("Comparing {} to {}".format(casefile_given, casefile_totest))
        ret = testtools.compare_files(casefile_given, casefile_totest)
        self.assertFalse(ret, f"case write file test failed.\n{ret}")

    # ********************************************************************************************
    def test_ccxcantilever_faceload_0_mm(self):
        fcc_print("")
        self.set_unit_schema(0)  # mm/kg/s
        from femexamples.ccx_cantilever_faceload import setup

        setup(self.document, "elmer", test_mode=True)
        self.input_file_writing_test(get_namefromdef("test_"))

    # ********************************************************************************************
    def test_ccxcantilever_faceload_1_si(self):
        fcc_print("")
        self.set_unit_schema(1)  # SI-units m/kg/s
        from femexamples.ccx_cantilever_faceload import setup

        setup(self.document, "elmer", test_mode=True)
        self.input_file_writing_test(get_namefromdef("test_"))

    # ********************************************************************************************
    def test_ccxcantilever_nodeload_0_mm(self):
        fcc_print("")
        self.set_unit_schema(0)  # mm/kg/s
        from femexamples.ccx_cantilever_nodeload import setup

        setup(self.document, "elmer", test_mode=True)
        self.input_file_writing_test(get_namefromdef("test_"))

    # ********************************************************************************************
    def test_ccxcantilever_prescribeddisplacement_0_mm(self):
        fcc_print("")
        self.set_unit_schema(0)  # mm/kg/s
        from femexamples.ccx_cantilever_prescribeddisplacement import setup

        setup(self.document, "elmer", test_mode=True)
        self.input_file_writing_test(get_namefromdef("test_"))

    # ********************************************************************************************
    def test_constant_vacuum_permittivity(self):
        # the constant object holds a real F/m quantity and Elmer gets it in SI units
        import ObjectsFem

        analysis = ObjectsFem.makeAnalysis(self.document)
        solver = ObjectsFem.makeSolverElmer(self.document)
        constant = ObjectsFem.makeConstantVacuumPermittivity(self.document)
        analysis.addObject(solver)
        analysis.addObject(constant)
        self.document.recompute()

        def written():
            w = writer.Writer(solver, testtools.get_fem_test_tmp_dir("elmer_permittivity"))
            w._handleRedifinedConstants()
            return FreeCAD.Units.Quantity(w.constsdef["PermittivityOfVacuum"]).getValueAs("F/m")

        self.assertAlmostEqual(
            constant.VacuumPermittivity.getValueAs("F/m").Value, 8.85419e-12, delta=1e-17
        )
        self.assertAlmostEqual(written().Value, 8.85419e-12, delta=1e-17)

        constant.setExpression("VacuumPermittivity", None)
        constant.VacuumPermittivity = FreeCAD.Units.Quantity("1e-11 F/m")
        self.assertAlmostEqual(written().Value, 1e-11, delta=1e-17)

        # documents of older versions bound a unitless expression meant in F/m
        constant.setExpression("VacuumPermittivity", "8.85419e-12")
        self.document.recompute()
        constant.Proxy.onDocumentRestored(constant)
        # a restored document is not recomputed
        self.assertAlmostEqual(
            constant.VacuumPermittivity.getValueAs("F/m").Value, 8.85419e-12, delta=1e-17
        )
        self.assertAlmostEqual(written().Value, 8.85419e-12, delta=1e-17)

    # ********************************************************************************************
    def test_case_file_non_ascii_material_name(self):
        # the case file holds the material name, written in the locale encoding it could not be
        # written when the name had a character outside of it
        from femexamples.boxanalysis_static import setup

        setup(self.document, "elmer", test_mode=True)
        material_obj = self.document.MechanicalMaterial
        material = material_obj.Material
        material["Name"] = "Acier Ωμέγα 日本"
        material_obj.Material = material
        self.document.recompute()

        working_dir = testtools.get_fem_test_tmp_dir(self.pre_dir_name + "non_ascii")
        w = writer.Writer(self.document.SolverElmer, working_dir, testmode=True)
        w.write_solver_input()
        with open(join(working_dir, self.infilename + self.ending), encoding="utf-8") as f:
            self.assertIn('Name = String "Acier Ωμέγα 日本"', f.read())

    # ********************************************************************************************
    def test_material_without_references(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34384
        # a material without references is only for the bodies no other material references,
        # wherever it is in the analysis
        import ObjectsFem
        from femexamples.thermomech_bimetal import setup

        setup(self.document, "elmer", test_mode=True)
        analysis = self.document.Analysis
        copper = self.document.MaterialCopper
        invar = self.document.MaterialInvar
        default = ObjectsFem.makeMaterialSolid(self.document, "MaterialDefault")
        material = copper.Material
        material["Name"] = "Default"
        material["ThermalConductivity"] = "50 W/m/K"
        material["YoungsModulus"] = "210 GPa"
        default.Material = material
        others = [obj for obj in analysis.Group if obj not in (copper, invar)]

        working_dir = testtools.get_fem_test_tmp_dir(self.pre_dir_name + "no_references")

        def written(materials):
            analysis.Group = others + materials
            w = writer.Writer(self.document.SolverElmer, working_dir, testmode=True)
            # the mesh of the example has no groups
            with mock.patch.object(w, "getAllBodies", return_value=["Solid1", "Solid2"]):
                w.write_solver_input()
            with open(join(working_dir, self.infilename + self.ending), encoding="utf-8") as f:
                sif = f.read()
            values = []
            for key in ("Heat Conductivity", "Youngs Modulus"):
                found = re.findall(rf"^\s*{key} = Real (\S+)", sif, re.MULTILINE)
                values.append(sorted(round(float(value), 3) for value in found))
            return values

        assigned = [[13.5, 398.0], [119e9, 140e9]]
        self.assertEqual(written([copper, invar, default]), assigned)
        self.assertEqual(written([default, copper, invar]), assigned)
        self.assertEqual(written([copper, default]), [[50.0, 398.0], [119e9, 210e9]])

    # ********************************************************************************************
    def test_body_heat_source_total_power(self):
        # https://github.com/FreeCAD/FreeCAD/issues/34416
        # the total power is divided by the mass of the body, a face has none
        import ObjectsFem
        from femsolver.elmer.equations import heat_writer

        analysis = ObjectsFem.makeAnalysis(self.document, "Analysis")
        solver = ObjectsFem.makeSolverElmer(self.document, "SolverElmer")
        material_obj = ObjectsFem.makeMaterialSolid(self.document, "Material")
        material = material_obj.Material
        material["Density"] = "8000 kg/m^3"
        material_obj.Material = material
        heat_source = ObjectsFem.makeConstraintBodyHeatSource(self.document, "HeatSource")
        heat_source.Mode = "Total Power"
        heat_source.TotalPower = "10 W"
        for obj in (solver, material_obj, heat_source):
            analysis.addObject(obj)
        box = self.document.addObject("Part::Box", "Box")
        plane = self.document.addObject("Part::Plane", "Plane")
        self.document.recompute()

        w = writer.Writer(solver, testtools.get_fem_test_tmp_dir(self.pre_dir_name + "power"))
        heat = heat_writer.Heatwriter(w, solver)
        with mock.patch.object(w, "bodyForce") as body_force:
            heat_source.References = [(plane, "Face1")]
            with self.assertRaises(writer.WriteError):
                heat._outputHeatBodyForce(heat_source, "Face1")
            body_force.assert_not_called()

            # 10 x 10 x 10 mm
            heat_source.References = [(box, "Solid1")]
            heat._outputHeatBodyForce(heat_source, "Solid1")
            name, key, value = body_force.call_args.args
        self.assertEqual((name, key), ("Solid1", "Heat Source"))
        self.assertAlmostEqual(value, 10 / (8000 * 1e-6), places=6)

    # ********************************************************************************************
    def test_load_results_without_gui(self):
        # after a run, the result pipeline is created and its default display mode set. Without
        # GUI (scripts, FreeCADCmd) there is no view object: loading the results failed with
        # AttributeError after the pipeline had been added
        if "BUILD_FEM_VTK" not in FreeCAD.__cmake__:
            self.skipTest("FEM was built without VTK, there is no result pipeline")
        import ObjectsFem
        from femsolver.elmer import elmertools

        analysis = ObjectsFem.makeAnalysis(self.document, "Analysis")
        solver = ObjectsFem.makeSolverElmer(self.document, "SolverElmer")
        analysis.addObject(solver)
        solver.WorkingDirectory = testtools.get_fem_test_tmp_dir(self.pre_dir_name + "results")

        tool = elmertools.ElmerTools(solver)
        tool._load_vtk_results()

        pipelines = [r for r in solver.Results if r.isDerivedFrom("Fem::FemPostPipeline")]
        self.assertEqual(len(pipelines), 1)
        self.assertIn(pipelines[0], analysis.Group)

    # ********************************************************************************************
    def input_file_writing_test(self, base_name):
        self.document.recompute()

        # get analysis working directory and save FreeCAD file
        working_dir = testtools.get_fem_test_tmp_dir(self.pre_dir_name + base_name)
        save_fc_file = join(working_dir, base_name + ".FCStd")
        # fcc_print("Save FreeCAD file to {} ...".format(save_fc_file))
        self.document.saveAs(save_fc_file)

        # write input file
        w = writer.Writer(self.document.SolverElmer, working_dir)
        w.write_solver_input()

        # compare input file with the given one
        inpfile_given = join(self.test_file_dir, base_name + self.ending)
        inpfile_totest = join(working_dir, self.infilename + self.ending)
        # fcc_print("Comparing {}  to  {}".format(inpfile_given, inpfile_totest))
        ret = testtools.compare_inp_files(inpfile_given, inpfile_totest)
        self.assertFalse(ret, f"Elmer write_inp_file for {base_name} test failed.\n{ret}")
