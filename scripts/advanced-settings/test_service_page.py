"""The service advanced settings page is generated: a missing or broken header fails CI.

    python3 -m unittest discover -s scripts/advanced-settings -p 'test_*.py'
"""
import contextlib
import importlib.util
import io
import re
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent

spec = importlib.util.spec_from_file_location("advanced_settings_generate_service", HERE / "generate.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)

PAGE = gen.PAGES["service"]["path"]


class ServicePageTests(unittest.TestCase):
    def test_page_holds_the_header_right_after_the_frontmatter(self):
        text = PAGE.read_text(encoding="utf-8")
        self.assertTrue(gen.is_generated(text), f"{PAGE.name} lost the generator's header")
        self.assertTrue(gen.header_in_place(text, "service"), "the header must be the first line after the frontmatter, unchanged")

    def test_check_passes_on_the_page(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = gen.generate(True, pages={"service": PAGE})
        self.assertEqual(code, 0, out.getvalue())
        self.assertIn(f"up to date: {PAGE.name}", out.getvalue())

    def test_inherited_settings_link_the_cluster_page(self):
        text = PAGE.read_text(encoding="utf-8")
        for s in gen.load_snapshot("service")["settings"]:
            if s.get("inherits_from"):
                with self.subTest(key=s["key"]):
                    entry = re.search(rf"^#### {re.escape(s['key'])}\n(.*?)(?=^#{{2,4}} |\Z)", text, re.M | re.S)
                    self.assertIsNotNone(entry, f"no entry for {s['key']}")
                    row = f"| Inherits from | [`{s['inherits_from']}`](/configuration/cluster-advanced-settings#{gen.anchor(s['inherits_from'])}) |"
                    self.assertIn(row, entry.group(1).splitlines())


if __name__ == "__main__":
    unittest.main()
