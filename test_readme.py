"""Keep commands copyable when Open Exchange expands relative GitHub links."""
import re
import unittest
from pathlib import Path


class InstallationGuide(unittest.TestCase):
    def test_local_script_names_survive_link_expansion(self):
        guide = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        # The listing can expand a relative link target everywhere, even inside code.
        targets = re.findall(r"\]\(([^)\s]+)\)", guide)
        paths = {target for target in targets if "://" not in target}
        commands = re.findall(r"\b(?:bash |python3 -B )[^\x60\n]+", guide)
        for script in ("bash install.sh", "python3 -B verify-plan.py", "python3 -B verify-native.py judge"):
            self.assertEqual(commands.count(script), 2 if script == "bash install.sh" else 1, script)
        for command in commands:
            with self.subTest(command=command):
                self.assertNotIn("://", command)
                self.assertFalse([path for path in paths if path in command],
                                 "Use an absolute GitHub URL for links to scripts used in commands.")
