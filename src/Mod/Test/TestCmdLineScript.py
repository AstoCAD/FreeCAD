# SPDX-License-Identifier: LGPL-2.1-or-later
# SPDX-FileNotice: Part of the FreeCAD project.

"""Tests of running a Python script given on the FreeCADCmd command line.

FreeCAD/FreeCAD#31734: the script was imported as a module, so code under
'if __name__ == "__main__":' never ran, and a script raising an exception was
executed a second time.
"""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest

import FreeCAD as App


SCRIPT = """\
import os
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "runs.txt"), "a") as f:
    f.write(__name__ + "\\n")
if __name__ == "__main__":
    with open(os.path.join(here, "main.txt"), "w") as f:
        f.write("ok")
if os.path.exists(os.path.join(here, "raise.flag")):
    raise RuntimeError("script error")
"""


SCRIPTED_OBJECT = """\
import os
import FreeCAD


class Gear:
    def __init__(self, obj):
        obj.Proxy = self
        self.teeth = 12

    def dumps(self):
        return self.teeth

    def loads(self, state):
        self.teeth = state


here = os.path.dirname(os.path.abspath(__file__))
path = os.path.join(here, "gear.FCStd")
doc = FreeCAD.newDocument("Gear")
gear = doc.addObject("App::FeaturePython", "Gear")
Gear(gear)
found = [doc.copyObject(gear).Proxy]
doc.saveAs(path)
FreeCAD.closeDocument(doc.Name)
found.append(FreeCAD.openDocument(path).getObject("Gear").Proxy)
with open(os.path.join(here, "gears.txt"), "w") as f:
    f.write(" ".join(str(getattr(proxy, "teeth", None)) for proxy in found))
"""


FILE_SCRIPT = """\
import os
with open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "files.txt"), "a") as f:
    f.write(os.path.basename(__file__) + "\\n")
"""


EXIT_SCRIPT = """\
import sys
import FreeCAD
FreeCAD.ParamGet("User parameter:BaseApp/Preferences/ExitTest").SetString("Set", "before exit")
sys.exit(3)
"""


def _executable(*names):
    bindir = os.path.join(App.getHomePath(), "bin")
    for name in names:
        path = os.path.join(bindir, name)
        if os.path.isfile(path):
            return path
    return None


class TestCmdLineScript(unittest.TestCase):
    def setUp(self):
        self.exe = _executable("FreeCADCmd.exe", "FreeCADCmd", "freecadcmd")
        if not self.exe:
            self.skipTest("FreeCADCmd executable not found")
        self.tmpdir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmpdir, True)
        self.script = os.path.join(self.tmpdir, "fc_cmdline_script.py")
        with open(self.script, "w") as f:
            f.write(SCRIPT)

    def _run(self):
        cmd = [self.exe, "--user-cfg", os.path.join(self.tmpdir, "user.cfg"), self.script]
        subprocess.run(cmd, cwd=self.tmpdir, capture_output=True, timeout=300)
        runs_file = os.path.join(self.tmpdir, "runs.txt")
        if not os.path.exists(runs_file):
            return []
        with open(runs_file) as f:
            return f.read().split()

    def testScriptRunsAsMain(self):
        """The script runs once, as __main__, like with the Python executable."""
        self.assertEqual(self._run(), ["__main__"])
        self.assertTrue(os.path.exists(os.path.join(self.tmpdir, "main.txt")))

    def testFailingScriptRunsOnce(self):
        """A script raising an exception is not executed a second time."""
        open(os.path.join(self.tmpdir, "raise.flag"), "w").close()
        self.assertEqual(self._run(), ["__main__"])

    def testCopyAndReopenAnObjectOfAClassOfTheScript(self):
        """The class of a scripted object was not found: its Proxy was None after a copy."""
        with open(self.script, "w") as f:
            f.write(SCRIPTED_OBJECT)
        self._run()
        with open(os.path.join(self.tmpdir, "gears.txt")) as f:
            self.assertEqual(f.read(), "12 12")

    def testAScriptLeavesNothingInTheProgram(self):
        """Its files are closed at the end, also by exit(), and its names are gone."""
        first = os.path.join(self.tmpdir, "first.py")
        with open(first, "w") as f:
            f.write("import datetime\nleft = 1\nApp = None\n")
        with open(self.script, "w") as f:
            f.write(
                "import sys\n"
                "import FreeCAD\n"
                "FreeCAD.Logger('Test')\n"
                "out = open('out.txt', 'w')\n"
                "out.write(str('left' in globals()) + str(App is FreeCAD))\n"
                "sys.exit(3)\n"
            )
        cmd = [self.exe, "--user-cfg", os.path.join(self.tmpdir, "user.cfg"), first, self.script]
        done = subprocess.run(cmd, cwd=self.tmpdir, capture_output=True, timeout=300)
        self.assertEqual(done.returncode, 3)
        with open(os.path.join(self.tmpdir, "out.txt")) as f:
            self.assertEqual(f.read(), "FalseTrue")

    def testEachScriptSeesItsOwnFileName(self):
        """__file__ is the path of the running file, also after another script."""
        names = ["first.py", "second.py", "third.FCMacro"]
        paths = [os.path.join(self.tmpdir, name) for name in names]
        for path in paths:
            with open(path, "w") as f:
                f.write(FILE_SCRIPT)
        subprocess.run(
            [self.exe, "--user-cfg", os.path.join(self.tmpdir, "user.cfg"), *paths],
            cwd=self.tmpdir,
            capture_output=True,
            timeout=300,
        )
        with open(os.path.join(self.tmpdir, "files.txt")) as f:
            self.assertEqual(f.read().split(), names)

    def testExitOfTheWindowProgramSavesThePreferences(self):
        """exit() ends the program with the exit code. The preferences set before were lost."""
        exe = _executable("FreeCAD.exe", "FreeCAD", "freecad")
        if not exe or sys.platform == "darwin":  # its bundle may have no offscreen platform
            self.skipTest("FreeCAD executable not found")
        with open(self.script, "w") as f:
            f.write(EXIT_SCRIPT)
        config = os.path.join(self.tmpdir, "user.cfg")
        result = subprocess.run(
            [exe, "--user-cfg", config, self.script],
            cwd=self.tmpdir,
            capture_output=True,
            timeout=300,
            env=dict(os.environ, QT_QPA_PLATFORM="offscreen"),
        )
        self.assertEqual(result.returncode, 3)
        with open(config, encoding="utf-8") as f:
            self.assertIn("before exit", f.read())
