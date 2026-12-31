"""Tests of the generated cluster page, stdlib only.

    python3 -m unittest discover -s scripts/advanced-settings -p 'test_*.py'
"""
import re
import unittest

from test_generate import gen, page_ids, run_quietly

PAGE = gen.PAGES["cluster"]["path"]


def unresolved_in_page_links(page_text):
    """The #anchors that rendered links point to with no id on the page. Code blocks render neither links nor ids."""
    rendered = gen.outside_code(page_text)
    ids = set(page_ids(rendered))
    return sorted({a for a in re.findall(r"\]\(#([^)\s]+)\)", rendered) if a not in ids})


class ClusterPageTests(unittest.TestCase):
    def test_page_starts_with_the_generator_header(self):
        self.assertTrue(gen.header_in_place(PAGE.read_text(encoding="utf-8"), "cluster"),
                        "the generator's header must be the first line after the frontmatter, unchanged")

    def test_check_passes(self):
        code, out = run_quietly(gen.generate, True, pages={"cluster": PAGE})
        self.assertEqual(code, 0, out)
        self.assertIn("up to date: cluster-advanced-settings.mdx", out)

    def test_in_page_links_resolve(self):
        self.assertEqual(unresolved_in_page_links(PAGE.read_text(encoding="utf-8")), [])

    def test_links_and_ids_in_code_blocks_do_not_count(self):
        page = ('<a id="kept"></a>\n\n[kept](#kept) [lost](#lost)\n\n'
                '```markdown\n[example](#only-in-code)\n<a id="lost"></a>\n```\n')
        self.assertEqual(unresolved_in_page_links(page), ["lost"])


if __name__ == "__main__":
    unittest.main()
