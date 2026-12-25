# SPDX-License-Identifier: LGPL-2.1-or-later

import FreeCAD
import os


def createPageWithSVGTemplate(doc=None):
    """Returns a page with an SVGTemplate added on the ActiveDocument"""
    path = os.path.dirname(os.path.abspath(__file__))
    templateFileSpec = path + "/TestTemplate.svg"

    if not doc:
        doc = FreeCAD.ActiveDocument

    page = doc.addObject("TechDraw::DrawPage", "Page")
    doc.addObject("TechDraw::DrawSVGTemplate", "Template")
    doc.Template.Template = templateFileSpec
    doc.Page.Template = doc.Template
    return page


# GetContents() kinds and the matching Get/Set/Rem method suffixes
PARAM_SUFFIX = {
    "Integer": "Int",
    "Float": "Float",
    "Unsigned Long": "Unsigned",
    "String": "String",
    "Boolean": "Bool",
}


def _readPreferences(path="User parameter:BaseApp/Preferences"):
    """Return {(path, kind, name): value} of a parameter group and all groups below it"""
    group = FreeCAD.ParamGet(path)
    found = {(path, kind, name): value for kind, name, value in group.GetContents() or []}
    for name in group.GetGroups():
        found.update(_readPreferences(path + "/" + name))
    return found


def keepPreferences(test):
    """Bring all preferences back after the test: OK in the dialog saves every page"""
    before = _readPreferences()

    def restore():
        after = _readPreferences()
        for path, kind, name in after:
            if (path, kind, name) not in before:
                getattr(FreeCAD.ParamGet(path), "Rem" + PARAM_SUFFIX[kind])(name)
        for (path, kind, name), value in before.items():
            if after.get((path, kind, name)) != value:
                getattr(FreeCAD.ParamGet(path), "Set" + PARAM_SUFFIX[kind])(name, value)

    test.addCleanup(restore)
