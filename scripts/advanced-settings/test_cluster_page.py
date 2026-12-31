"""Tests of the generated cluster page, stdlib only.

    python3 -m unittest discover -s scripts/advanced-settings -p 'test_*.py'
"""
import re
import unittest

from test_generate import gen, page_ids, run_quietly

PAGE = gen.PAGES["cluster"]["path"]


class ClusterPageTests(unittest.TestCase):
    def test_page_starts_with_the_generator_header(self):
        self.assertTrue(gen.header_in_place(PAGE.read_text(encoding="utf-8"), "cluster"),
                        "the generator's header must be the first line after the frontmatter, unchanged")

    def test_check_passes(self):
        code, out = run_quietly(gen.generate, True, pages={"cluster": PAGE})
        self.assertEqual(code, 0, out)
        self.assertIn("up to date: cluster-advanced-settings.mdx", out)

    def test_in_page_links_resolve(self):
        page = PAGE.read_text(encoding="utf-8")
        ids = set(page_ids(page))
        self.assertEqual(sorted({a for a in re.findall(r"\]\(#([^)\s]+)\)", page) if a not in ids}), [])


if __name__ == "__main__":
    unittest.main()
