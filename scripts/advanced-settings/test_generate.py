"""Tests of the advanced settings generator, stdlib only.

    python3 -m unittest discover -s scripts/advanced-settings -p 'test_*.py'
    python3 scripts/advanced-settings/test_generate.py --update-fixture   # after a change to the output

Tests on pages run on the fixture page and on each real page that carries the generator's header.
"""
import contextlib
import importlib.util
import http.client
import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
FIXTURES = HERE / "fixtures"
FIXTURE_PAGE = FIXTURES / "page-cluster.mdx"
FIXTURE_ALIASES = {
    "cluster": {
        "category:traffic": ["network-gateway-api"],
        "topic:nginx_legacy.nginx_legacy": ["nginx-ingress"],
        "fix.flag": ["fix-flag_old"],
    },
    "service": {"category:build": ["build-settings"]},
}
# Inbound anchors that only a human block brings: remove one once its page holds the block.
INBOUND_FROM_HUMAN_BLOCKS = {"cluster#k8s-api-pod-access-enabled"}

spec = importlib.util.spec_from_file_location("advanced_settings_generate", HERE / "generate.py")
gen = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gen)
sys.path.insert(0, str(HERE.parent / "lib"))
from mdx import mdx_escape  # noqa: E402


def fixture_snapshot(scope):
    return gen.load_snapshot(scope, FIXTURES)


def render_fixture(page_text, scope="cluster", report=None):
    return gen.render_page(scope, fixture_snapshot(scope), gen.read_human_blocks(page_text), report, FIXTURE_ALIASES[scope])


def without_human_blocks_and_fences(page_text):
    return gen.outside_code(gen.HUMAN_RE.sub("", page_text))


def headings(page_text):
    return [(m.group(1), m.group(2)) for m in re.finditer(r"^(#{2,4}) (.+)$", without_human_blocks_and_fences(page_text), re.M)]


def expected_headings(snapshot, blocks):
    out = []
    for c in snapshot["categories"]:
        out.append(("##", c["title"]))
        for t in c["topics"]:
            if t["title"] != c["title"]:
                out.append(("###", t["title"]))
            members = sorted((s for s in snapshot["settings"] if s["category"] == c["id"] and s["topic"] == t["id"]), key=lambda s: s["position"])
            out += [("####", s["key"]) for s in members if s["summary"].strip() or f"entry:{s['key']}" in blocks]
    return out


def headings_text(page_text):
    """The headings Mintlify gives an id: levels 2 to 4, outside code blocks."""
    return re.findall(r"^#{2,4} (.+)$", gen.outside_code(page_text), re.M)


def page_ids(page_text):
    """Every id a browser can land on: explicit ids, and the ids of the headings Mintlify anchors."""
    return re.findall(r'<a id="([^"]+)"></a>', page_text) + [gen.heading_id(h) for h in headings_text(page_text)]


def read_anchor_list(path):
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]


def pages_under_test():
    """(name, scope, page text, snapshot, inbound anchors) for the fixture and each generated real page."""
    fixture_inbound = read_anchor_list(FIXTURES / "inbound-anchors.txt")
    out = [("fixture", "cluster", FIXTURE_PAGE.read_text(), fixture_snapshot("cluster"), fixture_inbound)]
    inbound = read_anchor_list(HERE / "inbound-anchors.txt")
    for scope in gen.SCOPES:
        text = gen.PAGES[scope]["path"].read_text()
        if gen.is_generated(text):
            out.append((scope, scope, text, gen.load_snapshot(scope), inbound))
    return out


def run_quietly(fn, *args, **kwargs):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        result = fn(*args, **kwargs)
    return result, out.getvalue()


class PageTests(unittest.TestCase):
    def test_fixture_page_is_generated_output(self):
        page = FIXTURE_PAGE.read_text()
        self.assertEqual(render_fixture(page), page, "run: python3 scripts/advanced-settings/test_generate.py --update-fixture")

    def test_headings_follow_snapshot(self):
        for name, _, page, snapshot, _ in pages_under_test():
            with self.subTest(page=name):
                self.assertEqual(headings(page), expected_headings(snapshot, gen.read_human_blocks(page)))

    def test_every_key_has_console_anchor(self):
        for name, _, page, snapshot, _ in pages_under_test():
            with self.subTest(page=name):
                ids = re.findall(r'<a id="([^"]+)"></a>', page)
                blocks = gen.read_human_blocks(page)
                for s in snapshot["settings"]:
                    on_page = bool(s["summary"].strip()) or f"entry:{s['key']}" in blocks
                    self.assertEqual(ids.count(gen.anchor(s["key"])), 1 if on_page else 0, s["key"])
                self.assertEqual(len(ids), len(set(ids)), "an id is used twice")
                self.assertEqual(gen.anchor("envoy.gateway_api.http_request_timeout_seconds"), "envoy-gateway-api-http-request-timeout-seconds")

    def test_inbound_anchors_exist(self):
        for name, scope, page, _, inbound in pages_under_test():
            with self.subTest(page=name):
                ids = set(page_ids(page))
                wanted = [line.split("#", 1)[1] for line in inbound if line.startswith(f"{scope}#")]
                self.assertTrue(wanted)
                self.assertEqual([a for a in wanted if a not in ids], [])

    def test_production_aliases_and_inbound_anchors_land_without_human_blocks(self):
        """Runs on the real snapshots and ANCHOR_ALIASES even while the real pages are still skipped."""
        inbound = read_anchor_list(HERE / "inbound-anchors.txt")
        for scope in gen.SCOPES:
            with self.subTest(scope=scope):
                snapshot = gen.load_snapshot(scope)
                page = gen.render_page(scope, snapshot, {})
                ids = page_ids(page)
                for aliases in gen.ANCHOR_ALIASES[scope].values():
                    self.assertEqual([a for a in aliases if a not in ids], [])
                missing = {f"{scope}#{a}" for a in (line.split("#", 1)[1] for line in inbound if line.startswith(f"{scope}#")) if a not in ids}
                self.assertEqual(missing, {a for a in INBOUND_FROM_HUMAN_BLOCKS if a.startswith(f"{scope}#")})
                self.assert_no_shared_id(page, {gen.anchor(s["key"]) for s in snapshot["settings"]})

    def assert_no_shared_id(self, page, key_anchors):
        """No two elements share an id; a key's own anchor may equal the id of the heading right below it."""
        explicit = re.findall(r'<a id="([^"]+)"></a>', page)
        self.assertEqual(sorted({i for i in explicit if explicit.count(i) > 1}), [], "an <a id> is written twice")
        headings = [gen.heading_id(h) for h in headings_text(page)]
        self.assertEqual(sorted({i for i in headings if headings.count(i) > 1}), [], "two headings get the same id")
        aliases = set(explicit) - key_anchors
        self.assertEqual(sorted(aliases & set(headings)), [], "an alias equals a heading's id")
        for key_anchor in set(explicit) & set(headings):
            m = re.search(f'<a id="{key_anchor}"></a>\n\n(?:<a id="[^"]+"></a>\n\n)*#### (.+)', page)
            self.assertEqual(gen.heading_id(m.group(1)) if m else None, key_anchor)

    def test_heading_below_level_4_is_no_anchor(self):
        self.assertEqual(page_ids("#### fix.retry_on\n\n##### Sizing the proxies\n"), ["fix-retry_on"])
        self.assertEqual(gen.heading_id("build.skip_git_submodules"), "build-skip_git_submodules")
        self.assertEqual(gen.heading_id("NGINX (legacy)"), "nginx-legacy")
        self.assertEqual(gen.heading_id("Headers, sessions and error pages"), "headers-sessions-and-error-pages")
        self.assertEqual(gen.heading_id("IAM & Security"), "iam-&-security")
        self.assertEqual(gen.heading_id("Linux/macOS"), "linux/macos")
        self.assertEqual(gen.heading_id("fix.retry_on ##"), "fix-retry_on")
        self.assertEqual(gen.heading_id("C#"), "c")
        self.assertEqual(gen.ids_in("## fix.retry_on ##\n"), {"fix-retry_on"})
        page = FIXTURE_PAGE.read_text().replace('<a id="sizing-the-proxies"></a>\n\n', "")
        self.assertNotIn("sizing-the-proxies", page_ids(page))

    def test_alias_equal_to_the_heading_id_is_not_written(self):
        aliases = {**FIXTURE_ALIASES["cluster"], "fix.retry_on": ["fix-retry_on"], "category:security": ["security", "access-control"]}
        page = gen.render_page("cluster", fixture_snapshot("cluster"), gen.read_human_blocks(FIXTURE_PAGE.read_text()), None, aliases)
        self.assertNotIn('<a id="fix-retry_on"></a>', page)
        self.assertNotIn('<a id="security"></a>', page)
        self.assertIn('<a id="access-control"></a>\n\n## Security', page)
        ids = page_ids(page)
        self.assertEqual(ids.count("fix-retry_on"), 1)
        self.assertEqual(ids.count("security"), 1)

    def test_headings_in_code_blocks_are_no_anchors(self):
        cases = {
            "~~~\n## In tilde code\n~~~\n## After": ["after"],
            "```\n## In code\n````\n## After": ["after"],
            "````\n## In code\n```\n## Still code\n````\n## After": ["after"],
            "```\n## In code\n```yaml\n## Still code\n```\n## After": ["after"],
            "```\n~~~\n## Still code\n```\n## After": ["after"],
        }
        for page, want in cases.items():
            self.assertEqual(page_ids(page), want, page)
        self.assertEqual(gen.ids_in("~~~\n<a id=\"x\"></a>\n## Code\n~~~\n## Real"), {"real"})

    def test_no_shared_id_on_generated_pages(self):
        for name, scope, page, snapshot, _ in pages_under_test():
            with self.subTest(page=name):
                self.assert_no_shared_id(page, {gen.anchor(s["key"]) for s in snapshot["settings"]})
        twice = FIXTURE_PAGE.read_text().replace("##### Sizing the proxies", "## Traffic")
        with self.assertRaisesRegex(AssertionError, "two headings get the same id"):
            self.assert_no_shared_id(twice, {gen.anchor(s["key"]) for s in fixture_snapshot("cluster")["settings"]})

    def test_alias_given_by_a_human_block_is_not_written_again(self):
        page = FIXTURE_PAGE.read_text().replace("Set them in the Console, the API or Terraform.",
                                                'Set them in the Console or the API.\n\n<a id="via-terraform"></a>\n\nWith Terraform, too.')
        aliases = {**FIXTURE_ALIASES["cluster"], "intro": ["configuring-cluster-advanced-settings", "via-terraform", "other-intro"]}
        out = gen.render_page("cluster", fixture_snapshot("cluster"), gen.read_human_blocks(page), None, aliases)
        header_end = out.index("{/* human:intro */}")
        self.assertNotIn("via-terraform", out[:header_end])
        self.assertNotIn("configuring-cluster-advanced-settings", out[:header_end])
        self.assertIn('<a id="other-intro"></a>\n\n{/* human:intro */}', out)
        ids = page_ids(out)
        self.assertEqual((ids.count("via-terraform"), ids.count("configuring-cluster-advanced-settings")), (1, 1))

    def test_idempotent(self):
        for name, scope, page, snapshot, _ in pages_under_test():
            with self.subTest(page=name):
                aliases = FIXTURE_ALIASES[scope] if name == "fixture" else None
                once = gen.render_page(scope, snapshot, gen.read_human_blocks(page), None, aliases)
                twice = gen.render_page(scope, snapshot, gen.read_human_blocks(once), None, aliases)
                self.assertEqual(once, twice)
                self.assertTrue(once.endswith("\n") and not once.endswith("\n\n"))
                self.assertNotIn("\r", once)

    def test_check_flags_an_edit_outside_human_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            for scope in gen.SCOPES:
                shutil.copy(FIXTURES / f"definitions-{scope}.json", tmp)
            page = Path(tmp) / "cluster.mdx"
            page.write_text(FIXTURE_PAGE.read_text())
            check = {"check": True, "snapshot_dir": tmp, "pages": {"cluster": page}, "aliases": FIXTURE_ALIASES}
            self.assertEqual(run_quietly(gen.generate, **check)[0], 0)
            page.write_text(page.read_text().replace("How long the gateway waits for your", "How long the gateway waits for you"))
            code, out = run_quietly(gen.generate, **check)
            self.assertEqual(code, 1)
            self.assertIn("differs: cluster.mdx", out)
            edited = page.read_text()
            self.assertEqual(run_quietly(gen.generate, **{**check, "check": False})[0], 0)
            self.assertNotEqual(page.read_text(), edited)
            self.assertEqual(run_quietly(gen.generate, **check)[0], 0)

    def check_fixture_copy(self, edit):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "cluster.mdx"
            page.write_text(edit(FIXTURE_PAGE.read_text()))
            return run_quietly(gen.generate, True, FIXTURES, {"cluster": page}, FIXTURE_ALIASES)

    def test_check_fails_on_a_line_above_the_header(self):
        code, out = self.check_fixture_copy(lambda p: p.replace("---\n\n{/* Generated", "---\n\nHand-written line.\n\n{/* Generated", 1))
        self.assertEqual(code, 1)
        self.assertIn("the generator's header must be the first line after the frontmatter", out)

    def test_check_fails_on_a_changed_header(self):
        code, out = self.check_fixture_copy(lambda p: p.replace("Edit only between human markers", "Edit only between human marker", 1))
        self.assertEqual(code, 1)
        self.assertIn("differs: cluster.mdx, first at line 6", out)

    def test_empty_human_block_is_kept(self):
        page = FIXTURE_PAGE.read_text().replace(
            "{/* human:topic:traffic.timeouts */}\nTimeouts apply at the next deploy.\n{/* /human:topic:traffic.timeouts */}",
            "{/* human:topic:traffic.timeouts */}\n{/* /human:topic:traffic.timeouts */}").replace(
            "{/* human:category:nginx_legacy */}\nThese settings act only on clusters that still route traffic through NGINX.\n",
            "{/* human:category:nginx_legacy */}\n\n")
        blocks = gen.read_human_blocks(page)
        self.assertEqual(blocks["topic:traffic.timeouts"], "")
        self.assertEqual(blocks["category:nginx_legacy"], "\n")
        once = render_fixture(page)
        self.assertEqual(once, page)
        self.assertIn("{/* human:topic:traffic.timeouts */}\n{/* /human:topic:traffic.timeouts */}", once)
        self.assertIn("{/* human:category:nginx_legacy */}\n\n{/* /human:category:nginx_legacy */}", once)
        self.assertEqual(render_fixture(once), once)

    def test_page_without_header_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            page = Path(tmp) / "cluster.mdx"
            page.write_text("---\ntitle: \"x\"\n---\n\n## Hand-written\n")
            code, out = run_quietly(gen.generate, True, FIXTURES, {"cluster": page}, FIXTURE_ALIASES)
            self.assertEqual(code, 0)
            self.assertIn("skipped", out)
            self.assertEqual(run_quietly(gen.generate, False, FIXTURES, {"cluster": page}, FIXTURE_ALIASES)[0], 0)
            self.assertEqual(page.read_text(), "---\ntitle: \"x\"\n---\n\n## Hand-written\n")


class RefreshTests(unittest.TestCase):
    def test_refresh_from_dir(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            for scope in gen.SCOPES:
                data = json.loads((FIXTURES / f"definitions-{scope}.json").read_text())
                (Path(source) / f"{scope}.json").write_text(json.dumps(data, separators=(",", ":")))
                (Path(source) / f"{scope}.etag").write_text(f'"etag-{scope}"\n')
            run_quietly(gen.refresh, source, "q-core test", target)
            for scope in gen.SCOPES:
                written = (Path(target) / f"definitions-{scope}.json").read_text()
                data = json.loads(written)
                self.assertEqual(written, json.dumps(data, indent=2, ensure_ascii=False) + "\n")
                self.assertEqual(list(data), ["categories", "common_needs", "settings"])
                self.assertEqual(data, json.loads((FIXTURES / f"definitions-{scope}.json").read_text()))
            self.assertEqual(json.loads((Path(target) / "definitions-source.json").read_text()), {
                "cluster": {"etag": '"etag-cluster"', "source": "q-core test"},
                "service": {"etag": '"etag-service"', "source": "q-core test"},
            })
            with self.assertRaisesRegex(gen.GeneratorError, "--from .*: No such file or directory"):
                gen.refresh(target, "q-core test", target)

    def test_refresh_with_a_bad_answer_changes_no_file(self):
        for name, json_text, etag in [("invalid service.json", "{not json", '"e"'),
                                      ("service.json of another shape", "[1, 2]", '"e"'),
                                      ("empty service.etag", (FIXTURES / "definitions-service.json").read_text(), "\n")]:
            with self.subTest(name), tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
                shutil.copy(FIXTURES / "definitions-cluster.json", Path(source) / "cluster.json")
                (Path(source) / "cluster.etag").write_text('"etag-cluster"')
                (Path(source) / "service.json").write_text(json_text)
                (Path(source) / "service.etag").write_text(etag)
                (Path(target) / "definitions-cluster.json").write_text("old cluster\n")
                (Path(target) / "definitions-source.json").write_text("old source\n")
                with mock.patch.object(gen, "HERE", Path(target)):
                    code, out = run_quietly(gen.main, ["--refresh", "--from", source, "--source", "test"])
                self.assertEqual(code, 1)
                self.assertIn("the service answer", out)
                self.assertEqual(sorted(os.listdir(target)), ["definitions-cluster.json", "definitions-source.json"])
                self.assertEqual((Path(target) / "definitions-cluster.json").read_text(), "old cluster\n")
                self.assertEqual((Path(target) / "definitions-source.json").read_text(), "old source\n")

    def test_refresh_that_fails_to_write_changes_no_file(self):
        with tempfile.TemporaryDirectory() as source, tempfile.TemporaryDirectory() as target:
            for scope in gen.SCOPES:
                shutil.copy(FIXTURES / f"definitions-{scope}.json", Path(source) / f"{scope}.json")
                (Path(source) / f"{scope}.etag").write_text(f'"etag-{scope}"')
                (Path(target) / f"definitions-{scope}.json").write_text(f"old {scope}\n")
            (Path(target) / "definitions-source.json").write_text("{}\n")
            real_write = Path.write_text

            def disk_full(path, *args, **kwargs):
                if path.name == "definitions-source.json.tmp":
                    raise OSError(28, "No space left on device")
                return real_write(path, *args, **kwargs)
            with mock.patch.object(Path, "write_text", disk_full):
                with self.assertRaisesRegex(gen.GeneratorError, "No space left on device"):
                    gen.refresh(source, "test", target)
            self.assertEqual(sorted(os.listdir(target)), ["definitions-cluster.json", "definitions-service.json", "definitions-source.json"])
            for scope in gen.SCOPES:
                self.assertEqual((Path(target) / f"definitions-{scope}.json").read_text(), f"old {scope}\n")
            self.assertEqual((Path(target) / "definitions-source.json").read_text(), "{}\n")

    def test_refresh_reports_an_incomplete_read(self):
        class Answer:
            headers = {"ETag": '"e"'}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                raise http.client.IncompleteRead(b"{", 100)
        with tempfile.TemporaryDirectory() as target, \
                mock.patch.dict(os.environ, {"QOVERY_API_TOKEN": "secret-token-value"}), \
                mock.patch.object(gen.urllib.request, "urlopen", lambda req, timeout: Answer()):
            with self.assertRaises(gen.GeneratorError) as raised:
                gen.refresh(None, "api.qovery.com", target)
            self.assertEqual(str(raised.exception), f"GET {gen.API.format(scope='cluster')}: IncompleteRead(1 bytes read, 100 more expected)")
            self.assertNotIn("secret-token-value", str(raised.exception))
            self.assertEqual(os.listdir(target), [])

    def test_refresh_reports_a_timeout_while_reading(self):
        class Answer:
            headers = {"ETag": '"e"'}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self):
                raise TimeoutError("timed out")
        with tempfile.TemporaryDirectory() as target, \
                mock.patch.dict(os.environ, {"QOVERY_API_TOKEN": "secret-token-value"}), \
                mock.patch.object(gen.urllib.request, "urlopen", lambda req, timeout: Answer()):
            with self.assertRaises(gen.GeneratorError) as raised:
                gen.refresh(None, "api.qovery.com", target)
            self.assertEqual(str(raised.exception), f"GET {gen.API.format(scope='cluster')}: timed out")
            self.assertEqual(os.listdir(target), [])

    def test_refresh_reports_an_http_error_without_the_token(self):
        def refuse(req, timeout):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)
        with tempfile.TemporaryDirectory() as target, \
                mock.patch.dict(os.environ, {"QOVERY_API_TOKEN": "secret-token-value"}), \
                mock.patch.object(gen.urllib.request, "urlopen", refuse):
            with self.assertRaises(gen.GeneratorError) as raised:
                gen.refresh(None, "api.qovery.com", target)
            self.assertEqual(str(raised.exception), f"GET {gen.API.format(scope='cluster')}: HTTP 401 Unauthorized; check QOVERY_API_TOKEN")
            self.assertEqual(os.listdir(target), [])

    def test_refresh_reports_a_network_error(self):
        def unreachable(req, timeout):
            raise urllib.error.URLError("Name or service not known")
        with tempfile.TemporaryDirectory() as target, \
                mock.patch.dict(os.environ, {"QOVERY_API_TOKEN": "x"}), \
                mock.patch.object(gen.urllib.request, "urlopen", unreachable):
            with self.assertRaises(gen.GeneratorError) as raised:
                gen.refresh(None, "api.qovery.com", target)
            self.assertEqual(str(raised.exception), f"GET {gen.API.format(scope='cluster')}: Name or service not known")

    def test_main_exits_1_on_a_refresh_error(self):
        with mock.patch.dict(os.environ, {"QOVERY_API_TOKEN": ""}):
            code, out = run_quietly(gen.main, ["--refresh"])
        self.assertEqual(code, 1)
        self.assertEqual(out, "set QOVERY_API_TOKEN, or use --from <dir>\n")


class EscapeTests(unittest.TestCase):
    def setUp(self):
        self.entry = gen.render_setting(next(s for s in fixture_snapshot("cluster")["settings"] if s["key"] == "fix.template"), "cluster")

    def test_escape_fixture(self):
        self.assertIn("**Template &lt;b&gt;**", self.entry)
        self.assertIn(r"Writes \{\{ .Values.x \}\} and %REQ(X-HEADER)% with &lt;b&gt;, a lone \{ and `code {x}`.", self.entry)
        self.assertIn("```yaml\nkey: {{ .Values.x }}\n```", self.entry)
        self.assertIn("| Default | `` {{ .Values.x }} %REQ(X-HEADER)% <b> { a`b `` |", self.entry)
        self.assertIn("- **Template \\{x\\}** (`` {{ .Values.x }} %REQ(X-HEADER)% <b> { a`b ``): Uses &lt;b&gt; and %REQ(X-HEADER)%.", self.entry)
        self.assertIn("| Empty | Nothing \\| is written. |", self.entry)
        self.assertIn('"fix.template" = "{{ .Values.x }} %REQ(X-HEADER)% <b> { a`b"', self.entry)

    def test_long_default_goes_in_a_block(self):
        entry = gen.render_setting(next(s for s in fixture_snapshot("cluster")["settings"] if s["key"] == "fix.log_format"), "cluster")
        self.assertIn("| Default | Shown below the table |", entry)
        self.assertIn('```text\n{"start_time":"%START_TIME%","method":"%REQ(:METHOD)%"', entry)

    def test_api_emoji_become_words(self):
        self.assertEqual(gen.without_emoji("1. a.local ❌ (fails) 2. a ✅ (succeeds)"), "1. a.local (fails) 2. a (succeeds)")
        self.assertEqual(gen.without_emoji("✅ Works on AWS. ❌ Not on GKE."), "Yes: Works on AWS. No: Not on GKE.")
        self.assertEqual(gen.without_emoji("ok ✅\ufe0f (v)"), "ok (v)")
        self.assertEqual(gen.without_emoji("two  spaces stay → and arrows too"), "two  spaces stay → and arrows too")
        with self.assertRaisesRegex(gen.GeneratorError, "emoji 🚀 .*add it to EMOJI_WORDS"):
            gen.without_emoji("Fast 🚀")

    def test_no_emoji_reaches_a_page(self):
        emoji = re.compile("[\u2600-\u27bf\u2b00-\u2bff\ufe0f\U0001f000-\U0001faff]")
        pages = [render_fixture(FIXTURE_PAGE.read_text())] + [gen.render_page(scope, gen.load_snapshot(scope), {}) for scope in gen.SCOPES]
        pages += [page for _, _, page, _, _ in pages_under_test()]
        for page in pages:
            self.assertEqual(emoji.findall(gen.HUMAN_RE.sub("", page)), [])

    def test_mdx_escape_fences_and_spans(self):
        self.assertEqual(mdx_escape("```\n~~~\n{x} <y>\n```\nafter {z}"), "```\n~~~\n{x} <y>\n```\nafter \\{z\\}")
        self.assertEqual(mdx_escape("````\n```\n{x}\n````\n{z}"), "````\n```\n{x}\n````\n\\{z\\}")
        self.assertEqual(mdx_escape("```\n```yaml\n{x}\n```\n{z}"), "```\n```yaml\n{x}\n```\n\\{z\\}")
        self.assertEqual(mdx_escape("use `` a`{x}`<b> `` then {y}"), "use `` a`{x}`<b> `` then \\{y\\}")
        self.assertEqual(mdx_escape("a lone ` then {y}"), "a lone ` then \\{y\\}")

    def test_mdx_escape_unchanged(self):
        known = {
            "a {b} <c>": r"a \{b\} &lt;c&gt;",
            "> quote <x>": "> quote &lt;x&gt;",
            "see <https://qovery.com/a>": "see [https://qovery.com/a](https://qovery.com/a)",
            "keep `{x} <y>` here {z}": r"keep `{x} <y>` here \{z\}",
            "```\n{raw} <tag>\n```\nafter {x}": "```\n{raw} <tag>\n```\nafter \\{x\\}",
            "  > nested": "  > nested",
            "~~~\n<a>\n~~~": "~~~\n<a>\n~~~",
            "": "",
        }
        for given, want in known.items():
            self.assertEqual(mdx_escape(given), want, given)
        self.assertIs(gen.mdx_escape, mdx_escape)


class ValueTests(unittest.TestCase):
    def test_hcl_value(self):
        self.assertEqual(gen.hcl_value("${var} %{if} \"q\" back\\slash\nline"), r'"$${var} %%{if} \"q\" back\\slash\nline"')
        self.assertEqual(gen.hcl_value(["a", 1, True]), '["a", 1, true]')
        self.assertEqual(gen.hcl_value({"k": "v", "n": {"x": False}}), '{ "k" = "v", "n" = { "x" = false } }')
        self.assertEqual(gen.hcl_value({}), "{}")
        self.assertEqual(gen.hcl_value(60.0), "60")
        self.assertEqual(gen.hcl_value(0.8), "0.8")
        self.assertEqual(gen.hcl_value(None), "null")
        self.assertEqual(gen.hcl_value(gen.Hcl('file("tls.key")')), 'file("tls.key")')

    def test_format_value(self):
        self.assertEqual(gen.format_value(60.0), "60")
        self.assertEqual(gen.format_value("single_binary"), "single_binary")
        self.assertEqual(gen.format_value(""), '""')
        self.assertEqual(gen.format_value(["0.0.0.0/0"]), '["0.0.0.0/0"]')
        self.assertEqual(gen.code("a`b"), "`` a`b ``")

    def test_type_text(self):
        settings = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}
        self.assertEqual(gen.type_text(settings["fix.timeout_seconds"]), "Duration in seconds (number)")
        self.assertEqual(gen.type_text(settings["fix.flag"]), 'On or off, written `"true"` or `"false"`')
        self.assertEqual(gen.type_text({"kind": "TEXT_LIST", "stored_as": "COMMA_TEXT"}), "List of texts, written as comma-separated text")
        self.assertEqual(gen.type_text({"kind": "KEY_VALUE", "stored_as": "MAP"}), "Key-value pairs (object)")

    def test_a_list_in_an_api_text_stays_a_list(self):
        nginx = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}["fix.nginx.replicas"]
        rendered = gen.render_setting({**nginx, "impact": [{"type": "DOWNTIME", "text": "- First <a>.\n- Second {b}."}],
                                       "details": "Before.\n\n- one\n- two"}, "cluster")
        self.assertIn("<Warning>\n- First &lt;a&gt;.\n- Second \\{b\\}.\n</Warning>", rendered)
        self.assertIn("Before.\n\n- one\n- two", rendered)

    def test_details_equal_to_the_summary_are_written_once(self):
        nginx = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}["fix.nginx.replicas"]
        rendered = gen.render_setting({**nginx, "details": "  How many NGINX copies run.\n"}, "cluster")
        self.assertEqual(rendered.count("How many NGINX copies run."), 1)
        rendered = gen.render_setting({**nginx, "details": "How many NGINX copies run. At least one."}, "cluster")
        self.assertIn("How many NGINX copies run.\n\nHow many NGINX copies run. At least one.", rendered)

    def test_cluster_default_rows(self):
        settings = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}
        nginx = gen.render_setting(settings["fix.nginx.replicas"], "cluster")
        self.assertIn("| Default | 2 on a production cluster, 1 otherwise. |", nginx)
        self.assertNotIn("| Not set |", nginx)
        self.assertIn("| Special values | `-1`: No limit |", nginx)
        retry = gen.render_setting(settings["fix.retry_on"], "cluster")
        self.assertIn("| Default | `connect-failure` |", retry)
        self.assertIn("| Not set | Envoy's default applies. |", retry)
        self.assertIn("| Limits | Pattern `^[a-z0-9-]+$` |", retry)
        self.assertIn('<span class="badge-aws">AWS</span> <span class="badge-gcp">GCP</span>', retry)
        self.assertIn("| Cluster kinds | `EKS`, `GKE` |", retry)
        self.assertIn("| Requires | [`fix.flag`](#fix-flag) set to `true` |", retry)
        self.assertIn("| Conflicts with | [`fix.timeout_seconds`](#fix-timeout-seconds) |", retry)
        self.assertIn("<Warning>\nOpen connections are closed.\n</Warning>", retry)
        self.assertIn("- **Connection failures** (`connect-failure`): Retries when the service can't be reached. When to use: Most services.", retry)
        self.assertIn("- **Server errors** (`5xx`): Retries on any 5xx answer. Caution: A request can run twice.", retry)
        self.assertIn("Other values are accepted.", retry)
        timeout = gen.render_setting(settings["fix.timeout_seconds"], "cluster")
        self.assertIn("| Limits | Minimum `0` · Maximum `99999` |", timeout)
        self.assertIn("<Info>\nRedeploy your services.\n</Info>", timeout)
        self.assertIn("First paragraph.\n\nSecond paragraph.", timeout)
        self.assertIn("**When to use it:** Raise it for long exports.", timeout)
        self.assertIn("| Locked | Fixed once the cluster exists. |", gen.render_setting(settings["fix.template"], "cluster"))


class LeaveOutTests(unittest.TestCase):
    def test_leave_out(self):
        page = FIXTURE_PAGE.read_text()
        report = gen.Report()
        out = render_fixture(page, report=report)
        self.assertNotIn("fix.no_text", out)
        self.assertIn("left out (no API text): cluster fix.no_text", report.lines)
        self.assertIn("left out (no API text): cluster fix.pod_access (kept as human entry)", report.lines)
        position = [line for line in out.splitlines() if line.startswith("#### ")]
        self.assertEqual(position.index("#### fix.pod_access"), position.index("#### fix.cert") + 1)
        self.assertIn('<a id="fix-pod-access"></a>\n\n#### fix.pod_access\n\n{/* human:entry:fix.pod_access */}', out)
        stale = page.replace("human:entry:fix.pod_access", "human:entry:fix.cert")
        with self.assertRaisesRegex(gen.GeneratorError, "the API now has a text for fix.cert: remove entry:fix.cert"):
            render_fixture(stale)

    def test_orphan_human_block_fails(self):
        page = FIXTURE_PAGE.read_text() + "\n{/* human:fix.gone */}\nOld text.\n{/* /human:fix.gone */}\n"
        for orphan, page_text in [("fix.gone", page),
                                  ("topic:traffic.gone", page.replace("fix.gone", "topic:traffic.gone")),
                                  ("fix.no_text", page.replace("fix.gone", "fix.no_text"))]:
            with self.assertRaisesRegex(gen.GeneratorError, f"human block {re.escape(orphan)} has no home"):
                render_fixture(page_text)
        with self.assertRaisesRegex(gen.GeneratorError, "a human marker has no match"):
            gen.read_human_blocks("{/* human:intro */}\nno end\n")
        with self.assertRaisesRegex(gen.GeneratorError, "anchor alias target topic:traffic.gone"):
            gen.render_page("cluster", fixture_snapshot("cluster"), {}, None, {"topic:traffic.gone": ["x"]})


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.settings = {s["key"]: s for s in fixture_snapshot("service")["settings"]}

    def render(self, key):
        return gen.render_setting(self.settings[key], "service")

    def test_service_default_by_type(self):
        self.assertIn("| Default | Application: `60` · Container: `60` · Cronjob: `30` · Job: `30` |", self.render("fix.svc.timeout"))
        self.assertIn("| Default | `1800` |", self.render("build.timeout_max_sec"))
        self.assertIn("| Default | Qovery picks it for each cluster. |", self.render("fix.svc.helm_only"))
        self.assertIn("| Default | `[]` |", self.render("fix.svc.terraform"))
        self.assertIn("| Inherits from | [`fix.timeout_seconds`](/configuration/cluster-advanced-settings#fix-timeout-seconds) |", self.render("fix.svc.timeout"))
        self.assertIn("| Requires | [`fix.flag`](/configuration/cluster-advanced-settings#fix-flag) set to `true` |", self.render("fix.svc.container_first"))
        self.assertIn("| In the Console | Set on the service's **Build settings** page |", self.render("build.timeout_max_sec"))
        self.assertIn('<span class="badge-terraform">Terraform</span>', self.render("fix.svc.terraform"))

    def test_terraform_resource(self):
        self.assertIn('resource "qovery_application" "my_application" {', self.render("fix.svc.timeout"))
        self.assertIn('"fix.svc.timeout" = 60', self.render("fix.svc.timeout"))
        self.assertIn('resource "qovery_container" "my_container" {', self.render("fix.svc.container_first"))
        self.assertIn('resource "qovery_helm" "my_helm" {', self.render("fix.svc.helm_only"))
        self.assertIn('resource "qovery_terraform_service" "my_terraform_service" {', self.render("fix.svc.terraform"))
        self.assertIn('resource "qovery_job" "my_job" {', gen.render_setting({**self.settings["fix.svc.timeout"], "service_types": ["CRON_JOB"]}, "service"))
        build = self.render("build.timeout_max_sec")
        self.assertIn("  build_settings = {\n    timeout_max_sec = 1800\n  }", build)
        self.assertNotIn("advanced_settings_json", build)
        cluster = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}
        cert = gen.render_setting(cluster["fix.cert"], "cluster")
        self.assertIn('resource "qovery_cluster" "my_cluster" {', cert)

    def test_example_value_order(self):
        cluster = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}
        timeout = cluster["fix.timeout_seconds"]
        self.assertIn('"fix.timeout_seconds" = 90', gen.render_setting({**timeout, "most_chosen": 90}, "cluster"))
        self.assertIn('"fix.timeout_seconds" = 120', gen.render_setting(timeout, "cluster"))
        null_first = {**timeout, "common_values": [{"value": None, "explanation": ""}, {"value": 300, "explanation": ""}]}
        self.assertIn('"fix.timeout_seconds" = 300', gen.render_setting(null_first, "cluster"))
        retry = {**cluster["fix.retry_on"], "default": "5xx"}
        self.assertIn('"fix.retry_on" = "connect-failure"', gen.render_setting(retry, "cluster"))
        self.assertIn('"fix.timeout_seconds" = 60', gen.render_setting({**timeout, "common_values": []}, "cluster"))
        report = gen.Report()
        lowest = gen.render_setting({**timeout, "common_values": [], "default": None, "min": 5}, "cluster", report)
        self.assertIn('    # "fix.timeout_seconds" = <number>  (no example in the API)', lowest)
        self.assertIn("example commented out (no value in the API): cluster fix.timeout_seconds", report.lines)
        report = gen.Report()
        helm = gen.render_setting(self.settings["fix.svc.helm_only"], "service", report)
        self.assertIn('  advanced_settings_json = jsonencode({\n    # "fix.svc.helm_only" = <number>  (no example in the API)\n  })', helm)
        self.assertIn("example commented out (no value in the API): service fix.svc.helm_only", report.lines)
        build = {**self.settings["build.timeout_max_sec"], "default": None, "default_by_type": {}, "min": None}
        self.assertIn("    # timeout_max_sec = <number>  (no example in the API)", gen.render_setting(build, "service"))

    def test_example_skips_a_choice_with_a_caution(self):
        zones = {**self.settings["fix.svc.timeout"], "default_by_type": {"APPLICATION": 3}, "common_values": [], "choices": [
            {"value": 1, "title": "1", "explanation": "", "when_to_use": "", "caution": "Refused on a production cluster."},
            {"value": 2, "title": "2", "explanation": "", "when_to_use": "", "caution": "Only on some clusters."},
            {"value": 3, "title": "3", "explanation": "", "when_to_use": "", "caution": ""}]}
        self.assertIn('"fix.svc.timeout" = 3', gen.render_setting(zones, "service"))
        no_safe_choice = {**zones, "choices": zones["choices"][:2], "default_by_type": {"APPLICATION": None}}
        self.assertIn('# "fix.svc.timeout" = <number>  (no example in the API)', gen.render_setting(no_safe_choice, "service"))
        for source in ({"most_chosen": 1}, {"common_values": [{"value": 1, "explanation": ""}]}, {"default_by_type": {"APPLICATION": 1}}):
            with self.subTest(source=source):
                rendered = gen.render_setting({**zones, "default_by_type": {"APPLICATION": None}, **source}, "service")
                self.assertNotIn('"fix.svc.timeout" = 1', rendered)
                self.assertIn('"fix.svc.timeout" = 3', rendered)
        cluster = {s["key"]: s for s in gen.load_snapshot("cluster")["settings"]}
        self.assertEqual(gen.example_value(cluster["cluster.zones_count"], "cluster", gen.Report()), 3)
        service = {s["key"]: s for s in gen.load_snapshot("service")["settings"]}
        strategy = service["deployment.update_strategy.type"]
        self.assertEqual(gen.example_value({**strategy, "most_chosen": "Recreate"}, "service", gen.Report()), "RollingUpdate")

    def test_example_is_never_the_minimum(self):
        hops = {**self.settings["fix.svc.timeout"], "default_by_type": {"APPLICATION": None}, "min": 0,
                "common_values": [{"value": None, "explanation": "No proxy"}, {"value": 1, "explanation": "One CDN"}]}
        self.assertIn('"fix.svc.timeout" = 1', gen.render_setting(hops, "service"))
        cases = {
            "NUMBER": ({"min": 100}, "<number>"),
            "NUMBER_LIST": ({"min": 100, "kind": "STATUS_CODES"}, "[<number>]"),
            "COMMA_TEXT": ({"min": 100, "kind": "STATUS_CODES"}, '"<value>"'),
            "TEXT_LIST": ({"min": 1}, '["<value>"]'),
        }
        for stored, (extra, shown) in cases.items():
            with self.subTest(stored=stored):
                bare = {**hops, **extra, "stored_as": stored, "common_values": []}
                rendered = gen.render_setting(bare, "service")
                self.assertIn(f'    # "fix.svc.timeout" = {shown}  (no example in the API)', rendered)
                self.assertNotIn("= 100", rendered)
                self.assertNotIn('"100"', rendered)
        for scope in gen.SCOPES:
            for s in gen.load_snapshot(scope)["settings"]:
                value = gen.example_value(s, scope, gen.Report())
                api_values = [s.get("most_chosen"), s.get("default")] + [c.get("value") for c in s["common_values"] + s["choices"]]
                api_values += list((s.get("default_by_type") or {}).values())
                if value is not None and not s.get("secret_fields"):
                    self.assertIn(value, [gen.plain(v) for v in api_values], f"{scope} {s['key']}")

    def test_example_has_the_setting_shape(self):
        codes = {**self.settings["fix.svc.timeout"], "kind": "STATUS_CODES", "stored_as": "COMMA_TEXT", "min": 100, "max": 599,
                 "default_by_type": {"APPLICATION": None}, "common_values": [], "most_chosen": None}
        wrong = {**codes, "most_chosen": 503, "common_values": [{"value": 502, "explanation": ""}, {"value": "502,503", "explanation": ""}]}
        self.assertIn('"fix.svc.timeout" = "502,503"', gen.render_setting(wrong, "service"))
        listed = {**wrong, "stored_as": "NUMBER_LIST", "most_chosen": "503", "common_values": [{"value": 502, "explanation": ""}, {"value": [502, 503], "explanation": ""}]}
        self.assertIn('"fix.svc.timeout" = [502, 503]', gen.render_setting(listed, "service"))
        only_wrong = {**codes, "most_chosen": 503}
        self.assertIn('# "fix.svc.timeout" = "<value>"  (no example in the API)', gen.render_setting(only_wrong, "service"))
        toggle = {**self.settings["fix.svc.container_first"], "default": None, "default_by_type": {}, "most_chosen": "yes"}
        self.assertIn('# "fix.svc.container_first" = <true or false>  (no example in the API)', gen.render_setting(toggle, "service"))
        for scope in gen.SCOPES:
            for s in gen.load_snapshot(scope)["settings"]:
                value = gen.example_value(s, scope, gen.Report())
                if value is not None and not s.get("secret_fields"):
                    self.assertTrue(gen.fits(s, value), f"{scope} {s['key']} = {value!r}")

    def test_example_skips_a_value_with_its_own_meaning(self):
        ttl = {**self.settings["fix.svc.timeout"], "default_by_type": {"APPLICATION": None}, "min": 0, "when_zero": "Deleted at once",
               "common_values": [{"value": 0, "explanation": "At once"}, {"value": 3600, "explanation": "An hour"}]}
        self.assertIn('"fix.svc.timeout" = 3600', gen.render_setting(ttl, "service"))
        report = gen.Report()
        only_zero = {**ttl, "common_values": [{"value": 0, "explanation": "At once"}]}
        self.assertIn('# "fix.svc.timeout" = <number>  (no example in the API)', gen.render_setting(only_zero, "service", report))
        self.assertIn("example skips a value with its own meaning: service fix.svc.timeout = 0", report.lines)
        special = {**ttl, "when_zero": "", "special_values": [{"value": -1, "meaning": "No limit"}],
                   "common_values": [{"value": -1, "explanation": "No limit"}, {"value": 3600, "explanation": "An hour"}]}
        self.assertIn('"fix.svc.timeout" = 3600', gen.render_setting(special, "service"))
        empty = {**self.settings["fix.svc.terraform"], "when_empty": "Nothing is added.", "common_values": [{"value": ["a"], "explanation": ""}]}
        self.assertIn('"fix.svc.terraform" = ["a"]', gen.render_setting(empty, "service"))
        self.assertIn('# "fix.svc.terraform" = ["<value>"]  (no example in the API)', gen.render_setting({**empty, "common_values": []}, "service"))
        kept = {**only_zero, "when_zero": ""}
        self.assertIn('"fix.svc.timeout" = 0', gen.render_setting(kept, "service"))

    def test_examples_hold_no_bare_placeholder(self):
        snapshots = [(scope, fixture_snapshot(scope)) for scope in gen.SCOPES] + [(scope, gen.load_snapshot(scope)) for scope in gen.SCOPES]
        bare = []
        for scope, snapshot in snapshots:
            for s in snapshot["settings"]:
                for variant in (s, {**s, "most_chosen": None, "default": None, "default_by_type": {}, "min": None, "common_values": [], "choices": []}):
                    example = gen.terraform_example(variant, scope, gen.Report())
                    hcl = example.split("```hcl\n", 1)[1].rsplit("\n```", 1)[0]
                    code_lines = [line for line in hcl.splitlines() if not line.strip().startswith("#")]
                    unquoted = re.sub(r'"(?:[^"\\]|\\.)*"', '""', "\n".join(code_lines))
                    if re.search(r"<[^>]*>", unquoted):
                        bare.append(f"{scope} {s['key']}")
        self.assertEqual(bare, [])

    def test_secret_fields_use_file(self):
        cluster = {s["key"]: s for s in fixture_snapshot("cluster")["settings"]}
        cert = gen.render_setting(cluster["fix.cert"], "cluster")
        self.assertIn('"fix.cert" = { "<key>" = "<value>", "tls_key" = file("tls.key") }', cert)
        self.assertNotIn("tls_crt", cert)
        marked = {**cluster["fix.cert"], "secret_fields": ["tls_crt", "tls_key"]}
        self.assertIn('{ "<key>" = "<value>", "tls_crt" = file("tls.crt"), "tls_key" = file("tls.key") }', gen.render_setting(marked, "cluster"))
        secret = {**self.settings["fix.svc.container_first"], "kind": "KEY_VALUE", "stored_as": "MAP", "most_chosen": {"user": "me", "password": "x"}, "secret_fields": ["password"]}
        self.assertIn('{ "user" = "me", "password" = file("password") }', gen.render_setting(secret, "service"))
        listed = {**cluster["fix.cert"], "kind": "CERTIFICATE_LIST", "stored_as": "OBJECT_LIST", "secret_fields": ["ca_crt"],
                  "most_chosen": [{"name": "a", "ca_crt": "-----BEGIN-----"}, {"name": "b", "ca_crt": "-----BEGIN-----"}]}
        rendered = gen.render_setting(listed, "cluster")
        self.assertIn('[{ "name" = "a", "ca_crt" = file("ca.crt") }, { "name" = "b", "ca_crt" = file("ca.crt") }]', rendered)
        self.assertNotIn("BEGIN", rendered.split("**Terraform**")[1])
        placeholder = {**listed, "most_chosen": None}
        self.assertIn('[{ "<key>" = "<value>", "ca_crt" = file("ca.crt") }]', gen.render_setting(placeholder, "cluster"))
        unmarked = {**placeholder, "secret_fields": []}
        self.assertIn('"fix.cert" = [{ "<key>" = "<value>" }]', gen.render_setting(unmarked, "cluster"))

    def test_null_value_reads_not_set(self):
        s = {**self.settings["fix.svc.timeout"],
             "default_by_type": {"APPLICATION": None, "CONTAINER": 60, "CRON_JOB": 30, "LIFECYCLE_JOB": 30},
             "common_values": [{"value": None, "explanation": "Scale on CPU only"}, {"value": 60, "explanation": "One minute"}],
             "choices": [{"value": None, "title": "Off", "explanation": "", "when_to_use": "", "caution": ""}],
             "special_values": [{"value": None, "meaning": "Uses the cluster value"}],
             "requires": [{"key": "fix.flag", "value": None, "scope": "CLUSTER"}]}
        rendered = gen.render_setting(s, "service")
        self.assertNotIn("`null`", rendered)
        self.assertIn("- Not set: Scale on CPU only", rendered)
        self.assertIn("- `60`: One minute", rendered)
        self.assertIn("- **Off** (Not set)", rendered)
        self.assertIn("| Special values | Not set: Uses the cluster value |", rendered)
        self.assertIn("set to Not set |", rendered)
        self.assertIn("| Default | Application: Not set · Container: `60` · Cronjob: `30` · Job: `30` |", rendered)
        self.assertIn('"fix.svc.timeout" = 60', rendered)


def update_fixture():
    FIXTURE_PAGE.write_text(render_fixture(FIXTURE_PAGE.read_text()))
    print(f"wrote {FIXTURE_PAGE}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--update-fixture"]:
        update_fixture()
    else:
        unittest.main()
