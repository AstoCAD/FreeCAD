# SPDX-License-Identifier: LGPL-2.1-or-later

# ***************************************************************************
# *   Copyright (c) 2009 Yorik van Havre <yorik@uncreated.net>              *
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
"""Provides support for importing and exporting SVG files.

It enables importing/exporting objects directly to/from the 3D document
but doesn't handle the SVG output from the TechDraw module.

Currently it only reads the following entities:
* paths, lines, circular arcs, rects, circles, ellipses, polygons, polylines.

Currently unsupported:
* use, image.
"""

## @package importSVG
#  \ingroup DRAFT
#  \brief SVG file importer and exporter

# Check code with
# flake8 --ignore=E226,E266,E401,W503

__title__ = "FreeCAD Draft Workbench - SVG importer/exporter"
__author__ = "Yorik van Havre, Sebastian Hoogen"
__url__ = "https://www.freecad.org"

# TODO:
# ignoring CDATA
# handle image element (external references and inline base64)
# debug Problem with 'Sans' font from Inkscape
# debug Problem with fill color
# implement inheriting fill style from group
# handle relative units

import math
import os
import re
import xml.sax

import FreeCAD
import Part
from DraftVecUtils import equals
from FreeCAD import Vector
from draftfunctions.svg import get_svg
from draftmake import make_dimension
from draftutils import gui_utils
from draftutils import params
from draftutils import utils
from draftutils.utils import svg_precision
from draftutils.translate import translate
from draftutils.messages import _err, _msg, _wrn
from draftutils.utils import pyopen
from SVGPath import SvgPathParser
import xml.etree.ElementTree as ET
from copy import deepcopy

if FreeCAD.GuiUp:
    from PySide import QtWidgets
    import FreeCADGui

    gui = True
    try:
        draftui = FreeCADGui.draftToolBar
    except AttributeError:
        draftui = None
else:
    gui = False
    draftui = None


svgcolors = {
    "Pink": (255, 192, 203),
    "Blue": (0, 0, 255),
    "Honeydew": (240, 255, 240),
    "Purple": (128, 0, 128),
    "Fuchsia": (255, 0, 255),
    "LawnGreen": (124, 252, 0),
    "Amethyst": (153, 102, 204),
    "Crimson": (220, 20, 60),
    "White": (255, 255, 255),
    "NavajoWhite": (255, 222, 173),
    "Cornsilk": (255, 248, 220),
    "Bisque": (255, 228, 196),
    "PaleGreen": (152, 251, 152),
    "Brown": (165, 42, 42),
    "DarkTurquoise": (0, 206, 209),
    "DarkGreen": (0, 100, 0),
    "MediumOrchid": (186, 85, 211),
    "Chocolate": (210, 105, 30),
    "PapayaWhip": (255, 239, 213),
    "Olive": (128, 128, 0),
    "Silver": (192, 192, 192),
    "PeachPuff": (255, 218, 185),
    "Plum": (221, 160, 221),
    "DarkGoldenrod": (184, 134, 11),
    "SlateGrey": (112, 128, 144),
    "MintCream": (245, 255, 250),
    "CornflowerBlue": (100, 149, 237),
    "Gold": (255, 215, 0),
    "HotPink": (255, 105, 180),
    "DarkBlue": (0, 0, 139),
    "LimeGreen": (50, 205, 50),
    "DeepSkyBlue": (0, 191, 255),
    "DarkKhaki": (189, 183, 107),
    "LightGrey": (211, 211, 211),
    "Yellow": (255, 255, 0),
    "Gainsboro": (220, 220, 220),
    "MistyRose": (255, 228, 225),
    "SandyBrown": (244, 164, 96),
    "DeepPink": (255, 20, 147),
    "Magenta": (255, 0, 255),
    "AliceBlue": (240, 248, 255),
    "DarkCyan": (0, 139, 139),
    "DarkSlateGrey": (47, 79, 79),
    "GreenYellow": (173, 255, 47),
    "DarkOrchid": (153, 50, 204),
    "OliveDrab": (107, 142, 35),
    "Chartreuse": (127, 255, 0),
    "Peru": (205, 133, 63),
    "Orange": (255, 165, 0),
    "Red": (255, 0, 0),
    "Wheat": (245, 222, 179),
    "LightCyan": (224, 255, 255),
    "LightSeaGreen": (32, 178, 170),
    "BlueViolet": (138, 43, 226),
    "LightSlateGrey": (119, 136, 153),
    "Cyan": (0, 255, 255),
    "MediumPurple": (147, 112, 219),
    "MidnightBlue": (25, 25, 112),
    "FireBrick": (178, 34, 34),
    "PaleTurquoise": (175, 238, 238),
    "PaleGoldenrod": (238, 232, 170),
    "Gray": (128, 128, 128),
    "MediumSeaGreen": (60, 179, 113),
    "Moccasin": (255, 228, 181),
    "Ivory": (255, 255, 240),
    "DarkSlateBlue": (72, 61, 139),
    "Beige": (245, 245, 220),
    "Green": (0, 128, 0),
    "SlateBlue": (106, 90, 205),
    "Teal": (0, 128, 128),
    "Azure": (240, 255, 255),
    "LightSteelBlue": (176, 196, 222),
    "DimGrey": (105, 105, 105),
    "Tan": (210, 180, 140),
    "AntiqueWhite": (250, 235, 215),
    "SkyBlue": (135, 206, 235),
    "GhostWhite": (248, 248, 255),
    "MediumTurquoise": (72, 209, 204),
    "FloralWhite": (255, 250, 240),
    "LavenderBlush": (255, 240, 245),
    "SeaGreen": (46, 139, 87),
    "Lavender": (230, 230, 250),
    "BlanchedAlmond": (255, 235, 205),
    "DarkOliveGreen": (85, 107, 47),
    "DarkSeaGreen": (143, 188, 143),
    "SpringGreen": (0, 255, 127),
    "Navy": (0, 0, 128),
    "Orchid": (218, 112, 214),
    "SaddleBrown": (139, 69, 19),
    "IndianRed": (205, 92, 92),
    "Snow": (255, 250, 250),
    "SteelBlue": (70, 130, 180),
    "MediumSlateBlue": (123, 104, 238),
    "Black": (0, 0, 0),
    "LightBlue": (173, 216, 230),
    "Turquoise": (64, 224, 208),
    "MediumVioletRed": (199, 21, 133),
    "DarkViolet": (148, 0, 211),
    "DarkGray": (169, 169, 169),
    "Salmon": (250, 128, 114),
    "DarkMagenta": (139, 0, 139),
    "Tomato": (255, 99, 71),
    "WhiteSmoke": (245, 245, 245),
    "Goldenrod": (218, 165, 32),
    "MediumSpringGreen": (0, 250, 154),
    "DodgerBlue": (30, 144, 255),
    "Aqua": (0, 255, 255),
    "ForestGreen": (34, 139, 34),
    "LemonChiffon": (255, 250, 205),
    "LightSlateGray": (119, 136, 153),
    "SlateGray": (112, 128, 144),
    "LightGray": (211, 211, 211),
    "Indigo": (75, 0, 130),
    "CadetBlue": (95, 158, 160),
    "LightYellow": (255, 255, 224),
    "DarkOrange": (255, 140, 0),
    "PowderBlue": (176, 224, 230),
    "RoyalBlue": (65, 105, 225),
    "Sienna": (160, 82, 45),
    "Thistle": (216, 191, 216),
    "Lime": (0, 255, 0),
    "Seashell": (255, 245, 238),
    "DarkRed": (139, 0, 0),
    "LightSkyBlue": (135, 206, 250),
    "YellowGreen": (154, 205, 50),
    "Aquamarine": (127, 255, 212),
    "LightCoral": (240, 128, 128),
    "DarkSlateGray": (47, 79, 79),
    "Khaki": (240, 230, 140),
    "DarkGrey": (169, 169, 169),
    "BurlyWood": (222, 184, 135),
    "LightGoldenrodYellow": (250, 250, 210),
    "MediumBlue": (0, 0, 205),
    "DarkSalmon": (233, 150, 122),
    "RosyBrown": (188, 143, 143),
    "LightSalmon": (255, 160, 122),
    "PaleVioletRed": (219, 112, 147),
    "Coral": (255, 127, 80),
    "Violet": (238, 130, 238),
    "Grey": (128, 128, 128),
    "LightGreen": (144, 238, 144),
    "Linen": (250, 240, 230),
    "OrangeRed": (255, 69, 0),
    "DimGray": (105, 105, 105),
    "Maroon": (128, 0, 0),
    "LightPink": (255, 182, 193),
    "MediumAquamarine": (102, 205, 170),
    "OldLace": (253, 245, 230),
}
svgcolorslower = dict((key.lower(), value) for (key, value) in list(svgcolors.items()))


def getcolor(color):
    """Check if the given string is an RGB value, or if it is a named color.

    Parameters
    ----------
    color : str
        Color in hexadecimal format, long '#12ab9f' or short '#1af'

    Returns
    -------
    tuple
    (r, g, b, a)
        RGBA float tuple, where each value is between 0.0 and 1.0.
    """
    if color == "none":
        FreeCAD.Console.PrintMessage("Color defined as 'none', defaulting to black\n")
        return (0.0, 0.0, 0.0, 0.0)
    if color[0] == "#":
        if len(color) == 7 or len(color) == 9:  # Color string '#RRGGBB' or '#RRGGBBAA'
            r = float(int(color[1:3], 16) / 255.0)
            g = float(int(color[3:5], 16) / 255.0)
            b = float(int(color[5:7], 16) / 255.0)
            a = 1.0
            if len(color) == 9:
                a = float(int(color[7:9], 16) / 255.0)
                FreeCAD.Console.PrintMessage(f"Non standard color format #RRGGBBAA : {color}\n")
            return (r, g, b, 1 - a)
        if len(color) == 4:  # Color string '#RGB'
            # Expand the hex digits
            r = float(int(color[1], 16) * 17 / 255.0)
            g = float(int(color[2], 16) * 17 / 255.0)
            b = float(int(color[3], 16) * 17 / 255.0)
            return (r, g, b, 0.0)
    if color.lower().startswith("rgb(") or color.lower().startswith(
        "rgba("
    ):  # Color string 'rgb[a](0.12,0.23,0.3,0.0)'
        cvalues = color.lstrip("rgba(").rstrip(")").replace("%", "").split(",")
        if len(cvalues) == 3:
            a = 1.0
            if "%" in color:
                r, g, b = [int(float(cv)) / 100.0 for cv in cvalues]
            else:
                r, g, b = [int(float(cv)) / 255.0 for cv in cvalues]
        if len(cvalues) == 4:
            if "%" in color:
                r, g, b, a = [int(float(cv)) / 100.0 for cv in cvalues]
            else:
                r, g, b, a = [int(float(cv)) / 255.0 for cv in cvalues]
        return (r, g, b, 1 - a)
    # Trying named color like 'MediumAquamarine'
    v = svgcolorslower.get(color.lower())
    if v:
        r, g, b = [float(vf) / 255.0 for vf in v]
        return (r, g, b, 0.0)
    FreeCAD.Console.PrintWarning(f"Unknown color format : {color} : defaulting to black\n")
    return (0.0, 0.0, 0.0, 0.0)


def transformCopyShape(shape, m):
    """Apply transformation matrix m on given shape.

    Since OCCT 6.8.0 transformShape can be used to apply certain
    similarity transformations on shapes. This way a conversion
    to BSplines in transformGeometry can be avoided.

    @sa: Part::TopoShape::transformGeometry(), TopoShapePy::transformGeometry()
    @sa: Part::TopoShape::transformShape(), TopoShapePy::transformShape()

    Parameters
    ----------
    shape : Part::TopoShape
        A given shape
    m : Base::Matrix4D
        A transformation matrix

    Returns
    -------
    shape : Part::TopoShape
        The shape transformed by the matrix
    """
    try:
        return shape.transformShape(m, True, True)
        # Older versions of OCCT will refuse to work on
        # non-orthogonal matrices
    except Part.OCCError:
        pass
    return shape.transformGeometry(m)


def get_numbers(text):
    """Return the numbers of an SVG list of numbers as floats.

    Numbers need no separator when the next one starts with a sign or a
    decimal point, so "10-5.5.5" is 10, -5.5 and 0.5.
    """
    return [float(number) for number in _NUMBER_RE.findall(text)]


_NUMBER_RE = re.compile("[-+]?(?:[0-9]+\\.?[0-9]*|\\.[0-9]+)(?:[eE][-+]?[0-9]+)?")


def getsize(length, mode="discard", base=1):
    """Parse the length string containing number and unit.

    Parameters
    ----------
    length : str
        The length is a string, including sign, exponential notation,
        and unit: '+56215.14565E+6mm', '-23.156e-2px'.
    mode : str, optional
        One of 'discard', 'tuple', 'css90.0', 'css96.0', 'mm90.0', 'mm96.0'.
        'discard' (default), it discards the unit suffix, and extracts
            a number from the given string.
        'tuple', return number and unit as a tuple
        'css90.0', convert the unit to pixels assuming 90 dpi
        'css96.0', convert the unit to pixels assuming 96 dpi
        'mm90.0', convert the unit to millimeters assuming 90 dpi
        'mm96.0', convert the unit to millimeters assuming 96 dpi
    base : float, optional
        A base to scale the length.

    Returns
    -------
    float
        The numeric value of the length, as is, or transformed to
        millimeters or pixels.
    float, string
        A tuple with the numeric value, and the unit if `mode='tuple'`.
    """
    # Dictionaries to convert units to millimeters or pixels.
    #
    # The `em` and `ex` units are typographical units used in systems
    # like LaTeX. Here the conversion factors are arbitrarily chosen,
    # as they should depend on a specific font size used.
    #
    # The percentage factor is arbitrarily chosen, as it should depend
    # on the viewport size or for filling patterns on the bounding box.
    if mode == "mm90.0":
        tomm = {
            "": 25.4 / 90,  # default
            "px": 25.4 / 90,
            "pt": 25.4 / 72,
            "pc": 25.4 / 6,
            "mm": 1.0,
            "cm": 10.0,
            "in": 25.4,
            "em": 15 * 25.4 / 90,
            "ex": 10 * 25.4 / 90,
            "%": 100,
        }
    elif mode == "mm96.0":
        tomm = {
            "": 25.4 / 96,  # default
            "px": 25.4 / 96,
            "pt": 25.4 / 72,
            "pc": 25.4 / 6,
            "mm": 1.0,
            "cm": 10.0,
            "in": 25.4,
            "em": 15 * 25.4 / 96,
            "ex": 10 * 25.4 / 96,
            "%": 100,
        }
    elif mode == "css90.0":
        topx = {
            "": 1.0,  # default
            "px": 1.0,
            "pt": 90.0 / 72,
            "pc": 90.0 / 6,
            "mm": 90.0 / 25.4,
            "cm": 90.0 / 2.54,
            "in": 90,
            "em": 15,
            "ex": 10,
            "%": 100,
        }
    elif mode == "css96.0":
        topx = {
            "": 1.0,  # default
            "px": 1.0,
            "pt": 96.0 / 72,
            "pc": 96.0 / 6,
            "mm": 96.0 / 25.4,
            "cm": 96.0 / 2.54,
            "in": 96,
            "em": 15,
            "ex": 10,
            "%": 100,
        }

    # Extract a number from a string like '+56215.14565E+6mm'
    _num = "([-+]?[0-9]*\\.?[0-9]+([eE][-+]?[0-9]+)?)"
    _unit = "(px|pt|pc|mm|cm|in|em|ex|%)?"
    _full_num = _num + _unit
    number, exponent, unit = re.findall(_full_num, length)[0]
    if mode == "discard":
        return float(number)
    elif mode == "tuple":
        return float(number), unit
    elif mode == "isabsolute":
        return unit in ("mm", "cm", "in", "px", "pt")
    elif mode == "mm96.0" or mode == "mm90.0":
        return float(number) * tomm[unit]
    elif mode == "css96.0" or mode == "css90.0":
        if unit != "%":
            return float(number) * topx[unit]
        else:
            return float(number) * base


def getrgb(color):
    """Return an RGB hexadecimal string '#00aaff' from a FreeCAD color.

    Parameters
    ----------
    color : Base::Color::Color
        FreeCAD color.

    Returns
    -------
    str
        The hexadecimal string representation of the color '#00aaff'.
    """
    r = str(hex(int(color[0] * 255)))[2:].zfill(2)
    g = str(hex(int(color[1] * 255)))[2:].zfill(2)
    b = str(hex(int(color[2] * 255)))[2:].zfill(2)
    return "#" + r + g + b


def approximateWire(wire, tolerance=0.01):
    """approximateWire approximates any non-line/arc edges with lines or arcs.
    Edges that are lines or circular arcs are kept as-is.
    tolerance: Deflection tolerance for approximation. Must be positive if wire contains non-line/arc edges.
    Returns the wire with non-line/arc edges replaced by arcs and line segments.
    """
    processed_edges = []
    modified = False
    for edge in wire.Edges:
        curve = edge.Curve
        if isinstance(curve, (Part.Line, Part.LineSegment, Part.Circle, Part.ArcOfCircle)):
            # Keep lines and arcs as-is
            processed_edges.append(edge)
        else:
            # Approximate with lines and arcs
            if tolerance <= 0:
                raise ValueError(
                    "tolerance parameter is required to be a positive value to approximate non-line/arc edges"
                )
            modified = True

            # Convert to BSpline first if appropriate, to enable arc fitting
            if isinstance(curve, (Part.Ellipse, Part.Hyperbola, Part.Parabola)):
                # Convert edge to NURBS (BSpline)
                shape = edge.toNurbs()
                edge = shape.Edges[0]
            elif isinstance(curve, Part.BezierCurve):
                # Convert BezierCurve to BSpline
                curve = edge.Curve.toBSpline()
                edge = curve.toShape()

            if isinstance(edge.Curve, Part.BSplineCurve):
                # Convert BSpline to arcs
                curve = edge.Curve
                trimmed_curve = curve.trim(*edge.ParameterRange)
                curves = trimmed_curve.toBiArcs(tolerance)
                for curve in curves:
                    processed_edges.append(curve.toShape())
            else:
                # For other curve types, fall back to discretization to line segments
                vertices = edge.discretize(Deflection=tolerance)
                line_edges = [
                    Part.makeLine(vertices[i], vertices[i + 1]) for i in range(len(vertices) - 1)
                ]
                processed_edges.extend(line_edges)

    # Reassemble the wire if any edges were replaced
    if modified:
        return Part.Wire(Part.__sortEdges__(processed_edges))
    return wire


class svgHandler(xml.sax.ContentHandler):
    """Parse SVG files and create FreeCAD objects."""

    def __init__(self, headless=False):
        super().__init__()
        self.headless = headless
        if headless:
            # If headless, our instance methods will do nothing.
            self._msg = lambda *args, **kwargs: None
            self._wrn = lambda *args, **kwargs: None
        else:
            self._msg = _msg
            self._wrn = _wrn

        """Retrieve Draft parameters and initialize."""
        self.style = params.get_param("svgstyle")
        self.disableUnitScaling = params.get_param("svgDisableUnitScaling")
        self.make_cuts = params.get_param("svgMakeCuts")
        self.add_wire_for_invalid_face = params.get_param("svgAddWireForInvalidFace")
        self.deviation = params.get_param("svgDeviation")
        self.count = 0
        self.transform = None
        self.grouptransform = []
        self.groupstyles = []
        self.lastdim = None
        self.viewbox = None
        self.svgdpi = 1.0
        self.text_chunks = []

        global Part

        if gui and draftui:
            r = float(draftui.color.red() / 255.0)
            g = float(draftui.color.green() / 255.0)
            b = float(draftui.color.blue() / 255.0)
            rf = float(draftui.facecolor.red() / 255.0)
            gf = float(draftui.facecolor.green() / 255.0)
            bf = float(draftui.facecolor.blue() / 255.0)
            self.width_default = float(draftui.linewidth)
        else:
            self.width_default = float(params.get_param_view("DefaultShapeLineWidth"))
            r, g, b, _ = utils.get_rgba_tuple(params.get_param_view("DefaultShapeLineColor"))
            rf, gf, bf, _ = utils.get_rgba_tuple(params.get_param_view("DefaultShapeColor"))
        self.fill_default = (rf, gf, bf, 0.0)
        self.color_default = (r, g, b, 0.0)

    def format(self, obj):
        """Apply styles to the object if the graphical interface is up."""
        if FreeCAD.GuiUp:
            v = obj.ViewObject
            if self.color:
                v.LineColor = self.color
            if self.width:
                v.LineWidth = self.width
            if self.fill:
                v.ShapeColor = self.fill

    def __addShapeToDoc(self, named_shape):
        """Create a named document object from a name/shape tuple

        Parameters
        ----------
        named_shape : name : str, shape : Part.Face, Part.Shell or Part.Wire
        """
        name, shape = named_shape
        if not shape:
            return

        shape = self.applyTrans(shape)

        if self.deviation:
            aWires = [approximateWire(w, tolerance=self.deviation) for w in shape.Wires]
            if shape.Faces:
                shape = Part.makeFace(aWires, "Part::FaceMakerBullseye")
            else:
                shape = aWires[0]

        obj = self.doc.addObject("Part::Feature", name)
        obj.Shape = shape
        self.format(obj)

    def startElement(self, name, attrs):
        """Re-organize data into a nice clean dictionary.

        Parameters
        ----------
        name : str
            Name of the element: 'path', 'rect', 'line', 'polyline',
            'polygon', 'ellipse', 'circle', 'text', 'tspan', 'symbol'
        attrs : iterable
            Dictionary of content of the elements
        """
        self.makeCollectedText()
        self.count += 1
        precision = svg_precision()

        self._msg("processing element {0}: {1}".format(self.count, name))
        self._msg("existing group transform: {}".format(self.grouptransform))
        self._msg("existing group style: {}".format(self.groupstyles))

        data = {}
        for keyword, content in list(attrs.items()):
            # print(keyword, content)
            if keyword != "style":
                content = content.replace(",", " ")
                content = content.split()
            # print(keyword, content)
            data[keyword] = content

        # If it's the first element, which is <svg>,
        # check if the file is created by Inkscape, and its version,
        # in order to consider some attributes of the SVG file.
        if self.count == 1 and name == "svg":
            if "inkscape:version" in data:
                inks_doc_name = attrs.getValue("sodipodi:docname")
                inks_full_ver = attrs.getValue("inkscape:version")
                inks_ver_pars = re.search("\\d+\\.\\d+", inks_full_ver)
                if inks_ver_pars is not None:
                    inks_ver_f = float(inks_ver_pars.group(0))
                else:
                    inks_ver_f = 99.99
                # Inkscape before 0.92 used 90 dpi as resolution
                # Newer versions use 96 dpi
                if inks_ver_f < 0.92:
                    self.svgdpi = 90.0
                else:
                    self.svgdpi = 96.0
            if "inkscape:version" not in data:
                # exact scaling is calculated later below. Here we just want
                # to skip the DPI dialog if a unit is specified in the viewbox
                if "width" in data and "mm" in attrs.getValue("width"):
                    self.svgdpi = 96.0
                elif "width" in data and "in" in attrs.getValue("width"):
                    self.svgdpi = 96.0
                elif "width" in data and "cm" in attrs.getValue("width"):
                    self.svgdpi = 96.0
                elif self.headless:
                    self.svgdpi = 96.0
                else:
                    _inf = (
                        "This SVG file does not appear to have been produced "
                        "by Inkscape. If it does not contain absolute units "
                        "then a DPI setting will be used."
                    )
                    _qst = (
                        "Do you wish to use 96 dpi? Choosing 'No' "
                        "will use the older standard 90 dpi."
                    )
                    if FreeCAD.GuiUp:
                        msgBox = QtWidgets.QMessageBox()
                        msgBox.setText(translate("ImportSVG", _inf))
                        msgBox.setInformativeText(translate("ImportSVG", _qst))
                        msgBox.setStandardButtons(
                            QtWidgets.QMessageBox.Yes | QtWidgets.QMessageBox.No
                        )
                        msgBox.setDefaultButton(QtWidgets.QMessageBox.No)
                        ret = msgBox.exec_()
                        if ret == QtWidgets.QMessageBox.Yes:
                            self.svgdpi = 96.0
                        else:
                            self.svgdpi = 90.0
                        if ret:
                            self._msg(translate("ImportSVG", _inf))
                            self._msg(translate("ImportSVG", _qst))
                            self._msg("*** User specified {} " "dpi ***".format(self.svgdpi))
                    else:
                        self.svgdpi = 96.0
                        self._msg(_inf)
                        self._msg("*** Assuming {} dpi ***".format(self.svgdpi))
            if self.svgdpi == 1.0:
                self._wrn(
                    "This SVG file (" + inks_doc_name + ") "
                    "has an unrecognised format which means "
                    "the dpi could not be determined; "
                    "assuming 96 dpi"
                )
                self.svgdpi = 96.0

        if "style" in data:
            if not data["style"]:
                # Empty style attribute stops inheriting from parent
                pass
            else:
                content = data["style"].replace(" ", "")
                content = content.split(";")
                for i in content:
                    pair = i.split(":")
                    if len(pair) > 1:
                        data[pair[0]] = pair[1]

        for k in ["x", "y", "x1", "y1", "x2", "y2", "r", "rx", "ry", "cx", "cy", "width", "height"]:
            if k in data:
                data[k] = getsize(data[k][0], "css" + str(self.svgdpi))

        for k in ["fill", "stroke", "stroke-width", "font-size"]:
            if k in data:
                if isinstance(data[k], list):
                    if data[k][0].lower().startswith(("rgb(", "rgba(")):
                        data[k] = ",".join(data[k])
                    else:
                        data[k] = data[k][0]

        # Extract style info
        self.fill = None
        self.color = None
        self.width = None
        self.text = None

        if name == "svg":
            m = FreeCAD.Matrix()
            if not self.disableUnitScaling:
                if "width" in data and "height" in data and "viewBox" in data:
                    if len(self.grouptransform) == 0:
                        unitmode = "mm" + str(self.svgdpi)
                    else:
                        # nested svg element
                        unitmode = "css" + str(self.svgdpi)
                    vbw = round(getsize(data["viewBox"][2], "discard"), precision)
                    vbh = round(getsize(data["viewBox"][3], "discard"), precision)
                    abw = round(getsize(attrs.getValue("width"), unitmode), precision)
                    abh = round(getsize(attrs.getValue("height"), unitmode), precision)
                    self.viewbox = (vbw, vbh)
                    sx = abw / vbw
                    sy = abh / vbh
                    preserve_ar = " ".join(data.get("preserveAspectRatio", [])).lower()
                    if preserve_ar.startswith("none"):
                        m.scale(Vector(sx, sy, 1))
                        if sx != sy:
                            self._wrn(
                                "Non-uniform scaling with probably degenerating "
                                + "effects on Edges. ({} vs. {}).".format(sx, sy)
                            )

                    else:
                        # preserve aspect ratio - svg default is 'x/y-mid meet'
                        if preserve_ar.endswith("slice"):
                            sxy = max(sx, sy)
                        else:
                            sxy = min(sx, sy)
                        m.scale(Vector(sxy, sxy, 1))
                elif len(self.grouptransform) == 0:
                    # fallback to current dpi
                    m.scale(Vector(25.4 / self.svgdpi, 25.4 / self.svgdpi, 1))
            self.grouptransform.append(m)
        if "fill" in data:
            if data["fill"] != "none":
                self.fill = getcolor(data["fill"])
        if "stroke" in data:
            if data["stroke"] != "none":
                self.color = getcolor(data["stroke"])
        if "stroke-width" in data:
            if data["stroke-width"] != "none":
                self.width = getsize(data["stroke-width"], "css" + str(self.svgdpi))
        if "transform" in data:
            m = self.getMatrix(attrs.getValue("transform"))
        else:
            m = FreeCAD.Matrix()
        if name == "g" or name == "a":
            self.grouptransform.append(m)
        elif name == "freecad:used":
            # use tag acts as g tag but has x,y attribute
            x = data.get("x", 0)
            y = data.get("y", 0)
            if x != 0 or y != 0:
                xy = FreeCAD.Matrix()
                xy.move(Vector(x, -y, 0))
                m = m.multiply(xy)
            self.grouptransform.append(m)
        elif "transform" in data:
            self.transform = m

        if self.style == 0:
            if self.fill is not None:
                self.fill = self.fill_default
            self.color = self.color_default
            self.width = self.width_default

        # apply group styles
        if name == "g" or name == "a" or name == "freecad:used":
            self.groupstyles.append([self.fill, self.color, self.width])
        if self.fill is None:
            if "fill" not in data:
                # do not override fill if this item has specifically set a none fill
                for groupstyle in reversed(self.groupstyles):
                    if groupstyle[0] is not None:
                        self.fill = groupstyle[0]
                        break
                if self.fill is None:
                    # svg fill default is Black
                    self.fill = getcolor("Black")
        if self.color is None:
            for groupstyle in reversed(self.groupstyles):
                if groupstyle[1] is not None:
                    self.color = groupstyle[1]
                    break
        if self.width is None:
            for groupstyle in reversed(self.groupstyles):
                if groupstyle[2] is not None:
                    self.width = groupstyle[2]
                    break

        pathname = None
        if "id" in data:
            pathname = data["id"][0]
            self._msg("name: {}".format(pathname))

        # Process paths
        if name == "path":
            if not pathname:
                pathname = "Path"
            self._msg("data: {}".format(data))

            if "freecad:basepoint1" in data:
                # A headless handler only reads shapes, into a document that is not
                # the active one (readShapes), and make_dimension adds the dimension
                # to the active document: a dimension has no shape to read anyway.
                if not self.headless:
                    p1 = data["freecad:basepoint1"]
                    p1 = Vector(float(p1[0]), -float(p1[1]), 0)
                    p2 = data["freecad:basepoint2"]
                    p2 = Vector(float(p2[0]), -float(p2[1]), 0)
                    p3 = data["freecad:dimpoint"]
                    p3 = Vector(float(p3[0]), -float(p3[1]), 0)
                    obj = make_dimension.make_dimension(p1, p2, p3)
                    self.applyTrans(obj)
                    self.format(obj)
                    self.lastdim = obj
                data["d"] = []

            if "d" in data:
                svgPath = SvgPathParser(data, pathname)
                svgPath.parse()
                svgPath.create_faces(self.fill, self.add_wire_for_invalid_face)
                if self.make_cuts:
                    svgPath.doCuts()
                shapes = svgPath.getShapeList()
                for named_shape in shapes:
                    self.__addShapeToDoc(named_shape)

        # Process rects
        if name == "rect":
            if not pathname:
                pathname = "Rectangle"
            edges = []
            if "x" not in data:
                data["x"] = 0
            if "y" not in data:
                data["y"] = 0
            # Negative values are invalid
            _precision = 10 ** (-precision)
            if ("rx" not in data or data["rx"] < _precision) and (
                "ry" not in data or data["ry"] < _precision
            ):
                # if True:
                p1 = Vector(data["x"], -data["y"], 0)
                p2 = Vector(data["x"] + data["width"], -data["y"], 0)
                p3 = Vector(data["x"] + data["width"], -data["y"] - data["height"], 0)
                p4 = Vector(data["x"], -data["y"] - data["height"], 0)
                edges.append(Part.LineSegment(p1, p2).toShape())
                edges.append(Part.LineSegment(p2, p3).toShape())
                edges.append(Part.LineSegment(p3, p4).toShape())
                edges.append(Part.LineSegment(p4, p1).toShape())
            else:
                # rounded edges
                rx = data.get("rx")
                ry = data.get("ry") or rx
                rx = rx or ry
                if rx > data["width"] / 2.0:
                    rx = data["width"] / 2.0
                if ry > data["height"] / 2.0:
                    ry = data["height"] / 2.0

                p1 = Vector(data["x"] + rx, -data["y"] - data["height"] + ry, 0)
                p2 = Vector(data["x"] + data["width"] - rx, -data["y"] - data["height"] + ry, 0)
                p3 = Vector(data["x"] + data["width"] - rx, -data["y"] - ry, 0)
                p4 = Vector(data["x"] + rx, -data["y"] - ry, 0)

                if rx < 0 or ry < 0:
                    self._wrn("Warning: 'rx' or 'ry' is negative, " "check the SVG file")

                if rx >= ry:
                    e = Part.Ellipse(Vector(), rx, ry)
                    e1a = Part.Arc(e, math.radians(180), math.radians(270))
                    e2a = Part.Arc(e, math.radians(270), math.radians(360))
                    e3a = Part.Arc(e, math.radians(0), math.radians(90))
                    e4a = Part.Arc(e, math.radians(90), math.radians(180))
                    m = FreeCAD.Matrix()
                else:
                    e = Part.Ellipse(Vector(), ry, rx)
                    e1a = Part.Arc(e, math.radians(90), math.radians(180))
                    e2a = Part.Arc(e, math.radians(180), math.radians(270))
                    e3a = Part.Arc(e, math.radians(270), math.radians(360))
                    e4a = Part.Arc(e, math.radians(0), math.radians(90))
                    # rotate +90 degrees
                    m = FreeCAD.Matrix(0, -1, 0, 0, 1, 0)
                esh = []
                for arc, point in ((e1a, p1), (e2a, p2), (e3a, p3), (e4a, p4)):
                    m1 = FreeCAD.Matrix(m)
                    m1.move(point)
                    arc.transform(m1)
                    esh.append(arc.toShape())
                for esh1, esh2 in zip(esh[-1:] + esh[:-1], esh):
                    p1 = esh1.Vertexes[-1].Point
                    p2 = esh2.Vertexes[0].Point
                    if not equals(p1, p2, precision):
                        # straight segments
                        _sh = Part.LineSegment(p1, p2).toShape()
                        edges.append(_sh)
                    # elliptical segments
                    edges.append(esh2)
            sh = Part.Wire(edges)
            if self.deviation:
                sh = approximateWire(sh, tolerance=self.deviation)
            if self.fill:
                sh = Part.Face(sh)
            sh = self.applyTrans(sh)
            obj = self.doc.addObject("Part::Feature", pathname)
            obj.Shape = sh
            self.format(obj)

        # Process lines
        if name == "line":
            if not pathname:
                pathname = "Line"
            p1 = Vector(data["x1"], -data["y1"], 0)
            p2 = Vector(data["x2"], -data["y2"], 0)
            sh = Part.LineSegment(p1, p2).toShape()
            sh = self.applyTrans(sh)
            obj = self.doc.addObject("Part::Feature", pathname)
            obj.Shape = sh
            self.format(obj)

        # Process polylines and polygons
        if name == "polyline" or name == "polygon":
            # A simpler implementation would be
            # _p = zip(points[0::2], points[1::2])
            # sh = Part.makePolygon([Vector(svgx,
            #                               -svgy,
            #                               0) for svgx, svgy in _p])
            #
            # but it would be more difficult to search for duplicate
            # points beforehand.
            if not pathname:
                pathname = "Polyline"
            points = get_numbers(" ".join(data["points"]))
            lenpoints = len(points)
            if lenpoints >= 4 and lenpoints % 2 == 0:
                lastvec = Vector(points[0], -points[1], 0)
                path = []
                if name == "polygon":
                    points = points + points[:2]  # emulate closepath
                for svgx, svgy in zip(points[2::2], points[3::2]):
                    currentvec = Vector(svgx, -svgy, 0)
                    if not equals(lastvec, currentvec, precision):
                        seg = Part.LineSegment(lastvec, currentvec).toShape()
                        # print("polyline seg ", lastvec, currentvec)
                        lastvec = currentvec
                        path.append(seg)
                if path:
                    sh = Part.Wire(path)
                    if self.fill and sh.isClosed():
                        sh = Part.Face(sh)
                    sh = self.applyTrans(sh)
                    obj = self.doc.addObject("Part::Feature", pathname)
                    obj.Shape = sh
                    self.format(obj)

        # Ellipses and circles without a positive radius are not drawn
        radii = {"ellipse": ("rx", "ry"), "circle": ("r",)}.get(name, ())
        has_radii = all(data.get(radius, 0) > 0 for radius in radii)
        if not has_radii and "freecad:skip" not in data:
            self._wrn(
                "Warning: {} '{}' skipped, a radius is missing or not positive, "
                "check the SVG file".format(name, pathname or "")
            )

        # Process ellipses
        if name == "ellipse" and has_radii:
            if not pathname:
                pathname = "Ellipse"
            c = Vector(data.get("cx", 0), -data.get("cy", 0), 0)
            rx = data["rx"]
            ry = data["ry"]

            if rx > ry:
                sh = Part.Ellipse(c, rx, ry).toShape()
            else:
                sh = Part.Ellipse(c, ry, rx).toShape()
                sh.rotate(c, Vector(0, 0, 1), 90)
            sh = Part.Wire([sh])
            if self.deviation:
                sh = approximateWire(sh, tolerance=self.deviation)
            if self.fill:
                sh = Part.Face(sh)
            sh = self.applyTrans(sh)
            obj = self.doc.addObject("Part::Feature", pathname)
            obj.Shape = sh
            self.format(obj)

        # Process circles
        if name == "circle" and has_radii and "freecad:skip" not in data:
            if not pathname:
                pathname = "Circle"
            c = Vector(data.get("cx", 0), -data.get("cy", 0), 0)
            r = data["r"]
            sh = Part.makeCircle(r)
            if self.fill:
                sh = Part.Wire([sh])
                sh = Part.Face(sh)
            sh.translate(c)
            sh = self.applyTrans(sh)
            obj = self.doc.addObject("Part::Feature", pathname)
            obj.Shape = sh
            self.format(obj)

        # Process texts
        if name in ["text", "tspan"]:
            if "freecad:skip" not in data:
                self._msg("processing a text")
                if "x" in data:
                    self.x = data["x"]
                else:
                    self.x = 0
                if "y" in data:
                    self.y = data["y"]
                else:
                    self.y = 0
                if "font-size" in data:
                    if data["font-size"] != "none":
                        self.text = getsize(data["font-size"], "css" + str(self.svgdpi))
                else:
                    self.text = 1
            else:
                if self.lastdim:
                    _font_size = int(getsize(data["font-size"]))
                    self.lastdim.ViewObject.FontSize = _font_size

        self._msg("done processing element {}".format(self.count))

    # startElement()

    def characters(self, content):
        """Collect characters of the current text.

        The parser can give the characters of one text in several calls,
        for example around an entity such as &amp;. They are collected
        and the text is made when the next tag starts or ends.
        """
        if self.text:
            self.text_chunks.append(content)

    def makeCollectedText(self):
        """Make a text of the characters collected since the last tag."""
        if self.text_chunks:
            content = "".join(self.text_chunks)
            self.text_chunks = []
            self.makeText(content)

    def makeText(self, content):
        """Make a text object from the given string."""
        if self.text:
            self._msg("reading characters {}".format(content))
            obj = self.doc.addObject("App::Annotation", "Text")
            obj.LabelText = content
            vec = Vector(self.x, -self.y, 0)
            if self.transform:
                vec = self.translateVec(vec, self.transform)
                # print("own transform: ", self.transform, vec)
            for transform in self.grouptransform[::-1]:
                # vec = self.translateVec(vec, transform)
                vec = transform.multiply(vec)
            # print("applying vector: ", vec)
            obj.Position = vec
            if FreeCAD.GuiUp:
                obj.ViewObject.FontSize = int(self.text)
                if self.fill:
                    obj.ViewObject.TextColor = self.fill
                else:
                    obj.ViewObject.TextColor = (0.0, 0.0, 0.0, 0.0)

    def endElement(self, name):
        """Finish processing the element indicated by the name.

        Parameters
        ----------
        name : str
            The name of the element
        """
        self.makeCollectedText()
        if name not in ["tspan"]:
            self.transform = None
            self.text = None
        if name == "g" or name == "a" or name == "svg" or name == "freecad:used":
            self._msg("closing group")
            self.grouptransform.pop()
            if self.groupstyles:
                self.groupstyles.pop()

    def applyTrans(self, sh):
        """Apply transformation to the shape and return the new shape.

        Parameters
        ----------
        sh : Part.Shape or Draft.Dimension
            Object to be transformed
        """
        if isinstance(sh, Part.Shape) or isinstance(sh, Part.Wire):
            if self.transform:
                sh = transformCopyShape(sh, self.transform)
            for transform in self.grouptransform[::-1]:
                sh = transformCopyShape(sh, transform)
            if sh.Faces:
                # transformCopyShape results in a B-spline face, we want a planar face:
                return Part.makeFace(sh.Wires, "Part::FaceMakerBullseye")
            return sh
        elif utils.get_type(sh) in ["Dimension", "LinearDimension"]:
            pts = []
            for p in [sh.Start, sh.End, sh.Dimline]:
                cp = Vector(p)
                if self.transform:
                    cp = self.transform.multiply(cp)
                for transform in self.grouptransform[::-1]:
                    cp = transform.multiply(cp)
                pts.append(cp)
            sh.Start = pts[0]
            sh.End = pts[1]
            sh.Dimline = pts[2]

    def translateVec(self, vec, mat):
        """Translate (move) a point or vector by a matrix.

        Parameters
        ----------
        vec : Base::Vector3
            The original vector
        mat : Base::Matrix4D
            The translation matrix, from which only the elements 14, 24, 34
            are used.
        """
        v = Vector(mat.A14, mat.A24, mat.A34)
        return vec.add(v)

    def getMatrix(self, tr):
        """Return a FreeCAD matrix from an SVG transform attribute.

        Parameters
        ----------
        tr : str
            The type of transform: 'matrix', 'translate', 'scale',
            'rotate', 'skewX', 'skewY' and its value

        Returns
        -------
        Base::Matrix4D
            The translated matrix.
        """
        _op = "(matrix|translate|scale|rotate|skewX|skewY)"
        _val = "\\((.*?)\\)"
        _transf = _op + "\\s*?" + _val
        transformre = re.compile(_transf, re.DOTALL)
        m = FreeCAD.Matrix()
        for transformation, arguments in reversed(transformre.findall(tr)):
            argsplit = get_numbers(arguments)
            # m.multiply(FreeCAD.Matrix(1, 0, 0, 0, 0, -1))
            # print('%s:%s %s %d' % (transformation, arguments,
            #                        argsplit, len(argsplit)))
            if transformation == "translate":
                tx = argsplit[0]
                ty = argsplit[1] if len(argsplit) > 1 else 0.0
                m.move(Vector(tx, -ty, 0))
            elif transformation == "scale":
                sx = argsplit[0]
                sy = argsplit[1] if len(argsplit) > 1 else sx
                m.scale(Vector(sx, sy, 1))
            elif transformation == "rotate":
                cx = 0
                cy = 0
                angle = argsplit[0]
                if len(argsplit) >= 3:
                    # Rotate around a non-origin centerpoint (note: SVG y axis is opposite FreeCAD y axis)
                    cx = argsplit[1]
                    cy = argsplit[2]
                    m.move(Vector(-cx, cy, 0))  # Reposition for rotation
                # Mirroring one axis is equal to changing the direction
                # of rotation
                m.rotateZ(math.radians(-angle))
                if len(argsplit) >= 3:
                    m.move(Vector(cx, -cy, 0))  # Reverse repositioning
            elif transformation == "skewX":
                _m = FreeCAD.Matrix(1, -math.tan(math.radians(argsplit[0])))
                m = _m.multiply(m)
            elif transformation == "skewY":
                _m = FreeCAD.Matrix(1, 0, 0, 0, -math.tan(math.radians(argsplit[0])))
                m = _m.multiply(m)
            elif transformation == "matrix":
                # transformation matrix:
                #    FreeCAD                 SVG
                # (+A -C +0 +E)           (A C 0 E)
                # (-B +D -0 -F)  = (-Y) * (B D 0 F) * (-Y)
                # (+0 -0 +1 +0)           (0 0 1 0)
                # (+0 -0 +0 +1)           (0 0 0 1)
                #
                # Put the first two rows of the matrix
                # fmt: off
                _m = FreeCAD.Matrix(argsplit[0], -argsplit[2],
                                    0, argsplit[4],
                                    -argsplit[1], argsplit[3],
                                    0, -argsplit[5])
                # fmt: on
                m = _m.multiply(m)
            # else:
            #    print('SKIPPED %s' % transformation)
            # print("m = ", m)
        # print("generating transformation: ", m)
        return m

    # getMatrix


# class svgHandler


def getContents(filename, tag, stringmode=False):
    """Get the contents of all occurrences of the given tag in the file.

    Parameters
    ----------
    filename : str
        A filename to scan for tags.
    tag : str
        An SVG tag to find inside a file, for example, `some`
        in <some id="12">information</some>
    stringmode : bool, optional
        The default is False.
        If False, `filename` is a path to a file.
        If True, `filename` is already a pointer to an open file.

    Returns
    -------
    dict
        A dictionary with tagids and the information associated with that id
        results[tagid] = information
    """
    result = {}
    if stringmode:
        contents = filename
    else:
        f = pyopen(filename)
        contents = f.read()
        f.close()

    # Replace the newline character with a string
    # so that it's easiert to parse; later on the newline character
    # will be restored
    contents = contents.replace("\n", "_linebreak")
    searchpat = "<" + tag + ".*?</" + tag + ">"
    tags = re.findall(searchpat, contents)
    for t in tags:
        tagid = re.findall(r'id="(.*?)"', t)
        if tagid:
            tagid = tagid[0]
        else:
            tagid = "none"
        res = t.replace("_linebreak", "\n")
        result[tagid] = res
    return result


def open(filename):
    """Open filename and parse using the svgHandler().

    Parameters
    ----------
    filename : str
        The path to the filename to be opened.

    Returns
    -------
    App::Document
        The new FreeCAD document object created, with the parsed information.
    """
    docname = os.path.split(filename)[1]
    doc = FreeCAD.newDocument(docname)
    doc.Label = docname[:-4]

    # Set up the parser
    parser = xml.sax.make_parser()
    parser.setFeature(xml.sax.handler.feature_external_ges, False)
    handler = svgHandler()
    parser.setContentHandler(handler)
    parser._cont_handler.doc = doc

    # preprocess file to replace use tag to it's referenced object
    new_svg_content = replace_use_with_reference(filename)
    xml.sax.parseString(new_svg_content, handler)
    doc.recompute()
    return doc


def insert(filename, docname):
    """Get an active document and parse using the svgHandler().

    If no document exist, it is created.

    Parameters
    ----------
    filename : str
        The path to the filename to be opened.
    docname : str
        The name of the active App::Document if one exists, or
        of the new one created.

    Returns
    -------
    App::Document
        The active FreeCAD document, or the document created if none exists,
        with the parsed information.
    """
    try:
        doc = FreeCAD.getDocument(docname)
    except NameError:
        doc = FreeCAD.newDocument(docname)
    FreeCAD.ActiveDocument = doc

    if FreeCAD.GuiUp:
        import FreeCADGui
        gui_doc = FreeCADGui.getDocument(doc.Name)
        editing = gui_doc.getInEdit() if gui_doc else None
        if editing and editing.Object.isDerivedFrom("Sketcher::SketchObject"):
            import SketcherBlock
            sketch = editing.Object
            geometry = readSketchGeometry(filename)
            offerEndpointWeld(geometry)
            SketcherBlock.insert_geometry(sketch, geometry, filename)
            if sketch.solve() != 0:
                raise ValueError("The imported SVG group could not be solved")
            doc.recompute()
            return doc

    # Set up the parser
    parser = xml.sax.make_parser()
    parser.setFeature(xml.sax.handler.feature_external_ges, False)
    handler = svgHandler()
    parser.setContentHandler(handler)
    parser._cont_handler.doc = doc

    # preprocess file to replace use tag to it's referenced object
    new_svg_content = replace_use_with_reference(filename)
    xml.sax.parseString(new_svg_content, handler)
    doc.recompute()


def export(exportList, filename):
    """Export the SVG file with a given list of objects.

    The objects must be derived from Part::Feature, in order to be processed
    and exported.

    Parameters
    ----------
    exportList : list
        List of document objects to export.
    filename : str
        Path to the new file.

    Returns
    -------
    None
        If `exportList` doesn't have shapes to export.
    """
    svg_export_style = params.get_param("svg_export_style")
    if svg_export_style != 0 and svg_export_style != 1:
        _msg(translate("ImportSVG", "Unknown SVG export style, switching to Translated"))
        svg_export_style = 0

    tmp = []
    hidden_doc = None
    base_sketch_pla = None  # Placement of the 1st sketch.
    for obj in exportList:
        if obj.isDerivedFrom("Sketcher::SketchObject"):
            if hidden_doc is None:
                hidden_doc = FreeCAD.newDocument(name="hidden", hidden=True, temp=True)
                base_sketch_pla = obj.Placement
            sh = Part.Compound()
            sh.Placement = base_sketch_pla
            sh.add(obj.Shape.copy())
            sh.transformShape(base_sketch_pla.inverse().Matrix)
            new = hidden_doc.addObject("Part::Part2DObjectPython")
            new.Shape = sh
            if FreeCAD.GuiUp:
                for attr in ("DrawStyle", "LineColor", "LineWidth"):
                    setattr(new.ViewObject, attr, getattr(obj.ViewObject, attr))
            tmp.append(new)
        else:
            tmp.append(obj)
    exportList = tmp

    # Determine the size of the page by adding the bounding boxes
    # of all shapes
    bb = FreeCAD.BoundBox()
    for obj in exportList:
        if hasattr(obj, "Shape") and obj.Shape and obj.Shape.BoundBox.isValid():
            bb.add(obj.Shape.BoundBox)
        elif FreeCAD.GuiUp:
            # if utils.get_type(obj) in ("Text", "LinearDimension", ...)
            _wrn("'{}': no Shape, " "calculate manual bounding box".format(obj.Label))
            obj_bb = gui_utils.get_bbox(obj)
            if obj_bb is not None:
                bb.add(obj_bb)
        # Without the GUI there is no view provider to take a bounding box from
        # (get_svg does not draw texts and dimensions then either).

    if not bb.isValid():
        _err(
            translate(
                "ImportSVG", "The export list contains no object " "with a valid bounding box"
            )
        )
        return

    minx = bb.XMin
    maxx = bb.XMax
    miny = bb.YMin
    maxy = bb.YMax

    if svg_export_style == 0:
        # translated-style exports get a bit of a margin
        margin = (maxx - minx) * 0.01
    else:
        # raw-style exports get no margin
        margin = 0

    minx -= margin
    maxx += margin
    miny -= margin
    maxy += margin
    sizex = maxx - minx
    sizey = maxy - miny
    miny += margin

    svg = pyopen(filename, "w", encoding="utf-8")

    # Write header.
    # We specify the SVG width and height in FreeCAD's physical units (mm),
    # and specify the viewBox so that user units maps one-to-one to mm.
    svg.write('<?xml version="1.0"?>\n')
    svg.write('<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN"')
    svg.write(' "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n')
    svg.write("<svg")
    svg.write(' width="' + str(sizex) + 'mm" height="' + str(sizey) + 'mm"')
    if svg_export_style == 0:
        # translated-style exports have the viewbox starting at X=0, Y=0
        svg.write(' viewBox="0 0 ' + str(sizex) + " " + str(sizey) + '"')
    else:
        # Raw-style exports have the viewbox starting at X=xmin, Y=-ymax
        # We need the negative Y here because SVG is upside down, and we
        # flip the sketch right-way up with a scale later
        svg.write(' viewBox="%f %f %f %f"' % (minx, -maxy, sizex, sizey))

    svg.write(' xmlns="http://www.w3.org/2000/svg" version="1.1"')
    # get_svg writes freecad:skip, freecad:basepoint1, ... attributes
    svg.write(' xmlns:freecad="https://www.freecad.org/wiki/index.php?title=Svg_Namespace"')
    svg.write(">\n")

    # Write paths
    for ob in exportList:
        if svg_export_style == 0:
            # translated-style exports have the entire sketch translated
            # to fit in the X>0, Y>0 quadrant
            # svg.write('<g transform="translate('
            #           + str(-minx) + ',' + str(-miny + 2*margin)
            #           + ') scale(1,-1)">\n')
            svg.write(
                '<g id="%s" transform="translate(%f,%f) ' 'scale(1,-1)">\n' % (ob.Name, -minx, maxy)
            )
        else:
            # raw-style exports do not translate the sketch
            svg.write('<g id="%s" transform="scale(1,-1)">\n' % ob.Name)

        svg.write(get_svg(ob, override=False))
        _label = ob.Label.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        # replace('"', "&quot;")
        svg.write("<title>%s</title>\n" % _label)
        svg.write("</g>\n")

    # Close the file
    svg.write("</svg>")
    svg.close()
    if hidden_doc is not None:
        try:
            FreeCAD.closeDocument(hidden_doc.Name)
        except Exception:
            pass


# function to replace use tag to it's referenced object
def replace_use_with_reference(file_path):
    from io import StringIO

    # function that replace use tag to freecad:used
    def parse_svg(source):
        # parse as xml and register the namespaces declared in the file
        svg_uri = "http://www.w3.org/2000/svg"
        uris = set()
        parser = ET.iterparse(source, events=("start-ns",))
        for _event, (prefix, uri) in parser:
            if uri:  # empty for xmlns=""
                ns_prefix = "" if prefix == "svg" else prefix
                try:
                    ET.register_namespace(ns_prefix, uri)
                except ValueError:
                    # ElementTree keeps "ns0", "ns1"... for itself and picks a
                    # prefix when it writes the tree. It also writes such files.
                    pass
                uris.add(uri)
        if svg_uri in uris:
            # The tags are recognized without prefix, also if a nested element
            # declares another default namespace.
            ET.register_namespace("", svg_uri)
        return ET.ElementTree(parser.root)

    def used_ids(use, parent_map, expanded):
        # ids of the use tag, of its ancestors and of the elements already
        # expanded around it: referencing one of them would never end.
        ids = set()
        node = use
        while node is not None:
            if node in expanded:
                ids |= expanded[node]
                break
            if "id" in node.attrib:
                ids.add(node.attrib["id"])
            node = parent_map.get(node)
        return ids

    def replace_use(element, tree):
        expanded = {}
        while True:
            uses = element.findall(".//{http://www.w3.org/2000/svg}use")
            if uses == []:
                break
            # create parent map
            parent_map = {child: parent for parent in tree.iter() for child in parent}
            for use in uses:
                parent = parent_map[use]
                href = use.attrib.get("href", "")
                # if href is empty, try to get xlink:href.
                if not href:
                    href = use.attrib.get("{http://www.w3.org/1999/xlink}href", "")
                if href.startswith("#"):
                    ref_id = href[1:]
                    ref_element = id_map.get(ref_id)
                    if ref_element is not None:
                        # defs tag could not be referenced by use tag.
                        if ref_element.tag.endswith("defs"):
                            parent.remove(use)
                            continue
                        ids = used_ids(use, parent_map, expanded)
                        if ref_id in ids:
                            _wrn(
                                translate("ImportSVG", "Ignoring recursive use of '{}'").format(
                                    ref_id
                                )
                            )
                            parent.remove(use)
                            continue
                        # make new element named freecad:used because use tag may have it own transform.
                        new_element = ET.Element("freecad:used")
                        for attr in use.attrib:
                            # copy attribute to new one except href attribute
                            if (
                                attr not in {"href", "{http://www.w3.org/1999/xlink}href"}
                                and attr not in new_element.attrib
                            ):
                                new_element.set(attr, use.attrib[attr])
                        ref_element = deepcopy(ref_element)
                        # change referenced symbol tag to g tag, because symbol tag will be ignored when importing.
                        if ref_element.tag.endswith("symbol"):
                            ref_element.tag = "g"
                        # remove id from referenced element.(without this multiple same id problem)
                        if "id" in ref_element.attrib:
                            del ref_element.attrib["id"]
                        for child in list(ref_element):
                            # remove id from child of referenced element.(without this multiple same id problem)
                            if "id" in child.attrib:
                                del child.attrib["id"]
                        new_element.append(ref_element)
                        expanded[new_element] = ids | {ref_id}
                        # replace use tag by freecad:used tag.
                        parent.append(new_element)
                # remove use when referenced element is not found.
                parent.remove(use)
        # now all use tag processd
        # remove symbol and defs tag from tree.
        parent_map = {child: parent for parent in tree.iter() for child in parent}
        symbols = element.findall(".//{http://www.w3.org/2000/svg}symbol")
        for symbol in symbols:
            parent = parent_map[symbol]
            parent.remove(symbol)
        deftags = element.findall(".//{http://www.w3.org/2000/svg}defs")
        for deftag in deftags:
            parent = parent_map[deftag]
            parent.remove(deftag)

    # The XML parser reads the file itself: it decodes it as its byte order
    # mark or encoding declaration says (UTF-8, UTF-16, ISO-8859-1...).
    try:
        tree = parse_svg(file_path)
    except (ET.ParseError, LookupError, ValueError):
        # The declaration can be wrong, or name an encoding that the parser does
        # not know: it is ignored when the text comes already decoded.
        with pyopen(file_path, encoding="UTF-8") as svg_file:
            tree = parse_svg(StringIO(svg_file.read()))
    root = tree.getroot()

    # create id dictionary.
    id_map = {}
    for elem in root.findall(".//*[@id]"):
        id_map[elem.attrib["id"]] = elem

    replace_use(root, tree)

    # return tree as xml string with namespace declaration.
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def readShapes(filename):
    """Read SVG shapes in a private document without changing the active document."""
    from io import StringIO
    from uuid import uuid4

    active = FreeCAD.ActiveDocument
    doc = FreeCAD.newDocument("SvgImport_" + uuid4().hex, hidden=True, temp=True)
    try:
        handler = svgHandler(headless=True)
        handler.doc = doc
        parser = xml.sax.make_parser()
        parser.setFeature(xml.sax.handler.feature_external_ges, False)
        parser.setContentHandler(handler)
        parser.parse(StringIO(replace_use_with_reference(filename)))
        doc.recompute()
        return [obj.Shape.copy() for obj in doc.Objects if hasattr(obj, "Shape")]
    finally:
        FreeCAD.closeDocument(doc.Name)
        FreeCAD.setActiveDocument(active.Name if active else "")


def readSketchGeometry(filename):
    """Convert SVG edges to geometry in the sketch's local XY plane."""
    import Part
    from draftgeoutils.edges import orientEdge

    geometry = []
    for shape in readShapes(filename):
        for edge in shape.Edges:
            if isinstance(edge.Curve, Part.BezierCurve):
                edge = edge.Curve.toBSpline(edge.FirstParameter, edge.LastParameter).toShape()
            geometry.append(orientEdge(edge, FreeCAD.Vector(0, 0, 1), make_arc=True))
    if not geometry:
        raise ValueError("The SVG file contains no sketch geometry")
    return geometry


def offerEndpointWeld(geometry):
    """Ask whether the end points of `geometry` that nearly meet are made coincident.

    An SVG outline often has small gaps where its segments should meet, and a sketch joins
    edges only when their ends are equal. The geometry is changed in place when the user
    agrees, with the tolerance chosen in the dialog. Nothing is asked without the GUI, or
    when no end points nearly meet at the precision of the SVG import.

    Returns the number of places that were welded.
    """
    if not FreeCAD.GuiUp:
        return 0
    import FreeCADGui
    import SketcherBlock

    tolerance = 10 ** -svg_precision()
    if not SketcherBlock.count_near_coincident(geometry, tolerance):
        return 0

    dialog = QtWidgets.QDialog(FreeCADGui.getMainWindow())
    dialog.setWindowTitle(translate("ImportSVG", "Nearly Coincident Points"))
    label = QtWidgets.QLabel(dialog)
    label.setWordWrap(True)
    spinBox = QtWidgets.QDoubleSpinBox(dialog)
    spinBox.setDecimals(6)
    spinBox.setRange(1e-6, 1000.0)
    spinBox.setSingleStep(tolerance)
    spinBox.setSuffix(" mm")
    spinBox.setValue(tolerance)
    buttons = QtWidgets.QDialogButtonBox(
        QtWidgets.QDialogButtonBox.Yes | QtWidgets.QDialogButtonBox.No, dialog
    )
    buttons.accepted.connect(dialog.accept)
    buttons.rejected.connect(dialog.reject)
    form = QtWidgets.QFormLayout()
    form.addRow(translate("ImportSVG", "Tolerance"), spinBox)
    layout = QtWidgets.QVBoxLayout(dialog)
    layout.addWidget(label)
    layout.addLayout(form)
    layout.addWidget(buttons)

    def update(value):
        count = SketcherBlock.count_near_coincident(geometry, value)
        label.setText(
            translate(
                "ImportSVG",
                "Some points of the imported SVG are nearly coincident ({} places). "
                "Do you want to make them coincident?",
            ).format(count)
        )
        buttons.button(QtWidgets.QDialogButtonBox.Yes).setEnabled(count > 0)

    spinBox.valueChanged.connect(update)
    update(tolerance)

    if dialog.exec_() != QtWidgets.QDialog.Accepted:
        return 0
    return SketcherBlock.weld_endpoints(geometry, spinBox.value())


def reloadSketchGroup(sketch, constraint_index):
    """Reload an SVG Group; the caller owns the undo transaction."""
    group = sketch.Constraints[constraint_index]
    if group.Type != "Group" or not group.File:
        raise ValueError("The selected group has no source file")
    geometry = readSketchGeometry(group.File)
    offerEndpointWeld(geometry)
    return sketch.replaceGroupGeometry(constraint_index, geometry)
