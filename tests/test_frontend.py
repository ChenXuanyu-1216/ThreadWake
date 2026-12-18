"""The browser app's helpers under Node: dates, schedules, paths, inline Markdown, the decision component and imports.

The checks live in frontend.mjs, which brings its own tiny fake DOM. No browser runs.
"""
from pathlib import Path
import shutil
import subprocess
import unittest


@unittest.skipUnless(shutil.which("node"), "Requires Node 24")
class FrontendTests(unittest.TestCase):
    def test_frontend_helpers(self):
        script = Path(__file__).with_name("frontend.mjs")
        result = subprocess.run(["node", str(script)], capture_output=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        self.assertRegex(result.stdout.strip(), r"^frontend ok: \d+ checks$")


if __name__ == "__main__":
    unittest.main()
