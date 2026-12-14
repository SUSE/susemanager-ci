import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

current_dir = os.path.dirname(os.path.abspath(__file__))
target_module_path = os.path.abspath(os.path.join(current_dir, '..', 'json_generator'))
if target_module_path not in sys.path:
    sys.path.insert(0, target_module_path)

import hub_release_repositories as h

TESTDATA = os.path.join(current_dir, "testdata")


def load_fixture(name):
    with open(os.path.join(TESTDATA, name), encoding="utf-8") as f:
        return json.load(f)


def exit_message(case, func, *args, **kwargs):
    with case.assertRaises(SystemExit) as ctx:
        func(*args, **kwargs)
    return str(ctx.exception.code)


def issue(key, summary, description, status="Open"):
    return {"key": key, "fields": {"summary": summary, "description": description, "status": {"name": status}}}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestConstants(unittest.TestCase):

    def test_constants(self):
        self.assertEqual(h.RELEASES, ("5.1", "5.2"))
        self.assertEqual(h.DEFAULT_JIRA_URL, "https://jira.suse.com")
        self.assertEqual(h.GENERATOR.name, "maintenance_json_generator.py")
        self.assertEqual(h.GENERATOR.parent, Path(h.__file__).resolve().parent)
        self.assertEqual(set(h.REGISTRY_HINT), {"5.1"})
        self.assertIn("multilinuxmanager51", h.REGISTRY_HINT["5.1"])

    def test_regexes(self):
        self.assertEqual(h.MI_RE.findall("SUSE:Maintenance:1 SUSE:/Maintenance:/2 SUSE:Maintenance:x"), ["1", "2"])
        self.assertEqual(h.RELEASE_RE.search("Multi-Linux Manager   5.2 foo").group(1), "5.2")
        self.assertIsNone(h.RELEASE_RE.search("Manager 5.2"))
        self.assertEqual(h.KEY_RE.search("see ABC1-22 and X-1").group(1), "ABC1-22")
        self.assertIsNone(h.KEY_RE.search("a-1"))
        self.assertIsNone(h.KEY_RE.search("A-1"))


class TestTicketKey(unittest.TestCase):

    def test_plain_key_has_no_override(self):
        self.assertEqual(h.ticket_key("MSQA-1062"), ("MSQA-1062", None))

    def test_override_51(self):
        self.assertEqual(h.ticket_key("MSQA-1=5.1"), ("MSQA-1", "5.1"))

    def test_url_with_override(self):
        self.assertEqual(h.ticket_key("https://jira.suse.com/browse/MSQA-9=5.2"), ("MSQA-9", "5.2"))

    def test_not_a_key_message(self):
        msg = exit_message(self, h.ticket_key, "nonsense")
        self.assertIn("'nonsense' is not a Jira key", msg)

    def test_bad_override_message(self):
        msg = exit_message(self, h.ticket_key, "MSQA-1=6.0")
        self.assertIn("release override '6.0' must be one of 5.1, 5.2", msg)

    def test_key_check_comes_before_override_check(self):
        msg = exit_message(self, h.ticket_key, "junk=6.0")
        self.assertIn("is not a Jira key", msg)


class TestFetchIssue(unittest.TestCase):

    def fetch(self, side_effect=None, payload=None, base="https://j.example/"):
        with mock.patch.object(h.urllib.request, "urlopen", side_effect=side_effect,
                               return_value=FakeResponse(json.dumps(payload).encode())) as op:
            result = h.fetch_issue("MSQA-1", base, "tok")
        return result, op

    def test_request_is_built_and_json_returned(self):
        payload = {"key": "MSQA-1"}
        result, op = self.fetch(payload=payload)
        self.assertEqual(result, payload)
        request = op.call_args.args[0]
        self.assertEqual(request.full_url,
                         "https://j.example/rest/api/2/issue/MSQA-1?fields=summary,status,description,duedate")
        self.assertEqual(request.get_header("Authorization"), "Bearer tok")
        self.assertEqual(request.get_header("Accept"), "application/json")
        self.assertEqual(op.call_args.kwargs, {"timeout": 30})

    def test_trailing_slashes_all_stripped(self):
        _, op = self.fetch(payload={}, base="https://j.example///")
        self.assertTrue(op.call_args.args[0].full_url.startswith("https://j.example/rest/api/2/"))

    def test_only_slashes_are_stripped_from_base_url(self):
        _, op = self.fetch(payload={}, base="https://jiraX/")
        self.assertTrue(op.call_args.args[0].full_url.startswith("https://jiraX/rest/api/2/"))

    def http_error(self, code):
        err = urllib.error.HTTPError("u", code, "msg", {}, io.BytesIO(b""))
        self.addCleanup(err.close)
        return err

    def test_http_errors_have_hints(self):
        for code, hint in ((401, "token invalid or expired"), (403, "no permission"), (404, "ticket not found")):
            with self.subTest(code=code):
                with mock.patch.object(h.urllib.request, "urlopen", side_effect=self.http_error(code)):
                    msg = exit_message(self, h.fetch_issue, "MSQA-1", "https://j", "t")
                self.assertEqual(msg, f"Jira answered HTTP {code} for MSQA-1 {hint}")

    def test_unknown_http_error_has_no_trailing_blank(self):
        with mock.patch.object(h.urllib.request, "urlopen", side_effect=self.http_error(500)):
            msg = exit_message(self, h.fetch_issue, "MSQA-1", "https://j", "t")
        self.assertEqual(msg, "Jira answered HTTP 500 for MSQA-1")

    def test_unreachable(self):
        err = urllib.error.URLError("no route")
        with mock.patch.object(h.urllib.request, "urlopen", side_effect=err):
            msg = exit_message(self, h.fetch_issue, "MSQA-1", "https://j", "t")
        self.assertEqual(msg, "Cannot reach Jira at https://j: no route")


class TestParseTicketMore(unittest.TestCase):

    def test_full_result(self):
        t = h.parse_ticket(issue("MSQA-5", "Linux Manager 5.2 MU", "SUSE:Maintenance:7 NOT READY", "In QA"))
        # no heading in the description: nothing is a server/proxy row, so the MI is shared with the other release
        self.assertEqual(t, {"key": "MSQA-5", "summary": "Linux Manager 5.2 MU", "status": "In QA",
                             "release": "5.2", "mi_ids": ["7"], "not_ready": 1, "slfo_prs": [], "packages_prs": [],
                             "due_date": None, "not_ready_rows": ["SUSE:Maintenance:7 NOT READY"],
                             "not_ready_server_rows": [], "shared_mi_ids": ["7"], "container_mi": None})

    def test_override_wins_over_summary(self):
        t = h.parse_ticket(issue("MSQA-5", "Linux Manager 5.2 MU", ""), "5.1")
        self.assertEqual(t["release"], "5.1")

    def test_missing_fields_use_defaults(self):
        t = h.parse_ticket({"key": "K-1", "fields": {"summary": None, "description": None, "status": None}}, "5.1")
        self.assertEqual(t["summary"], "")
        self.assertEqual(t["status"], "?")
        self.assertEqual(t["mi_ids"], [])
        self.assertEqual(t["not_ready"], 0)

    def test_status_without_name(self):
        t = h.parse_ticket({"key": "K-1", "fields": {"status": {}}}, "5.2")
        self.assertEqual(t["status"], "?")

    def test_unknown_release_message(self):
        msg = exit_message(self, h.parse_ticket, issue("MSQA-1", "nothing", ""))
        self.assertEqual(msg, "MSQA-1: cannot tell the release from the summary 'nothing'. "
                              "Pass it as MSQA-1=5.1 or MSQA-1=5.2")

    def test_release_in_summary_but_unsupported(self):
        with self.assertRaises(SystemExit):
            h.parse_ticket(issue("MSQA-1", "Linux Manager 4.3", ""))

    def test_not_ready_counted_each(self):
        t = h.parse_ticket(issue("K-1", "Linux Manager 5.1", "NOT READY a NOT READY b NOT READY"))
        self.assertEqual(t["not_ready"], 3)


class TestRunGenerator(unittest.TestCase):

    def completed(self, rc=0, out="", err=""):
        return subprocess.CompletedProcess([], rc, out, err)

    def run_gen(self, workdir, result, slfo=()):
        (workdir / "custom_repositories.json").write_text('{"server": {"1": "u"}}', encoding="utf-8")
        with mock.patch.object(h.subprocess, "run", return_value=result) as run:
            out = h.run_generator("51-sles", ["1", "2"], list(slfo), workdir)
        return out, run

    def test_command_and_result(self):
        with tempfile.TemporaryDirectory() as d:
            out, run = self.run_gen(Path(d), self.completed())
        self.assertEqual(out, ({"server": {"1": "u"}}, []))
        self.assertEqual(run.call_args.args[0],
                         [sys.executable, str(h.GENERATOR), "--version", "51-sles", "--mi_ids", "1,2"])
        self.assertEqual(run.call_args.kwargs,
                         {"cwd": Path(d), "capture_output": True, "text": True, "timeout": 900})

    def test_slfo_prs_are_appended(self):
        with tempfile.TemporaryDirectory() as d:
            _, run = self.run_gen(Path(d), self.completed(), slfo=["372", "9672"])
        self.assertEqual(run.call_args.args[0],
                         [sys.executable, str(h.GENERATOR), "--version", "51-sles", "--mi_ids", "1,2",
                          "--slfo-pull-request", "372", "9672"])

    def test_warnings_from_stdout_and_stderr(self):
        out = "t - INFO - fine\n2024 - WARNING - first warn - with dash\nplain WARNING text\n"
        err = "t - WARNING - second\n"
        with tempfile.TemporaryDirectory() as d:
            (_, warnings), _ = self.run_gen(Path(d), self.completed(out=out, err=err))
        self.assertEqual(warnings, ["first warn - with dash", "second"])

    def test_failure_shows_exit_code_and_last_eight_lines(self):
        lines = [f"line{i}" for i in range(12)]
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(h.subprocess, "run", return_value=self.completed(3, "\n".join(lines), "")):
                msg = exit_message(self, h.run_generator, "52-micro", ["1"], [], Path(d))
        self.assertEqual(msg, "generator failed for 52-micro (exit 3):\n" + "\n".join(lines[-8:]))

    def test_failure_output_joins_stdout_and_stderr(self):
        with tempfile.TemporaryDirectory() as d:
            with mock.patch.object(h.subprocess, "run", return_value=self.completed(1, "out\n", "err\n")):
                msg = exit_message(self, h.run_generator, "52-micro", ["1"], [], Path(d))
        self.assertTrue(msg.endswith("out\nerr"))


class TestPlanMore(unittest.TestCase):

    def test_two_52_tickets_are_accumulated(self):
        # client tools (shared MIs) of 5.2 tickets are tested on the 5.1 hub too
        a = {"release": "5.2", "mi_ids": ["1", "2"], "shared_mi_ids": ["1", "2"]}
        b = {"release": "5.2", "mi_ids": ["2", "3"], "shared_mi_ids": ["2", "3"]}
        self.assertEqual(h.plan_releases([a, b]), {"5.1": ["1", "2", "3"], "5.2": ["1", "2", "3"]})

    def test_the_server_mu_of_two_52_tickets_stays_in_52(self):
        a = {"release": "5.2", "mi_ids": ["1", "2"], "shared_mi_ids": []}
        b = {"release": "5.2", "mi_ids": ["2", "3"], "shared_mi_ids": []}
        self.assertEqual(h.plan_releases([a, b]), {"5.2": ["1", "2", "3"]})

    def test_ticket_without_mis_gives_empty_lists(self):
        self.assertEqual(h.plan_releases([{"release": "5.1", "mi_ids": []}]), {"5.1": []})


class TestApplyProxyPrMore(unittest.TestCase):

    def test_no_proxy_transactional_key_still_true(self):
        merged = {"m": {"slfo_pr_1": "u"}}
        self.assertTrue(h.apply_proxy_pr(merged, "m"))
        self.assertNotIn("proxy_transactional", merged)

    def test_missing_minion_key(self):
        merged = {"proxy_transactional": {"a": "1"}}
        self.assertFalse(h.apply_proxy_pr(merged, "nope"))
        self.assertEqual(merged["proxy_transactional"], {"a": "1"})

    def test_only_prefix_matches(self):
        merged = {"m": {"x_slfo_pr_1": "u", "slfo_pr_2": "v"}, "proxy_transactional": {}}
        h.apply_proxy_pr(merged, "m")
        self.assertEqual(merged["proxy_transactional"], {"slfo_pr_2": "v"})


class TestPerReleaseMore(unittest.TestCase):

    def test_none_and_empty(self):
        self.assertEqual(h.per_release(None, "x"), {})
        self.assertEqual(h.per_release([], "x"), {})

    def test_empty_items_dropped_but_release_present(self):
        self.assertEqual(h.per_release(["5.1=1,,2,"], "x"), {"5.1": ["1", "2"]})
        self.assertEqual(h.per_release(["5.2="], "x"), {"5.2": []})

    def test_missing_separator_message(self):
        msg = exit_message(self, h.per_release, ["5.1"], "--slfo-pr")
        self.assertEqual(msg, "--slfo-pr: expected 5.1=<values> or 5.2=<values>, got '5.1'")

    def test_unknown_release(self):
        with self.assertRaises(SystemExit):
            h.per_release(["5.3=1"], "x")

    def test_split_on_first_equals_sign(self):
        self.assertEqual(h.per_release(["5.1=a=b"], "x"), {"5.1": ["a=b"]})


class TestParseArgs(unittest.TestCase):

    def test_defaults(self):
        a = h.parse_args(["--mi-ids", "1"])
        self.assertEqual((a.releases, a.outdir, a.dry_run, a.jira, a.slfo_pr, a.proxy_pr_from),
                         ("5.1,5.2", "hub-custom-repositories", False, None, None, None))

    def test_all_options(self):
        a = h.parse_args(["--jira", "A-1", "B-2", "--slfo-pr", "5.1=1", "--slfo-pr", "5.2=2",
                          "--proxy-pr-from", "5.1=m", "--outdir", "o", "--dry-run"])
        self.assertEqual(a.jira, ["A-1", "B-2"])
        self.assertEqual(a.slfo_pr, ["5.1=1", "5.2=2"])
        self.assertEqual(a.proxy_pr_from, ["5.1=m"])
        self.assertEqual(a.outdir, "o")
        self.assertTrue(a.dry_run)

    def test_mi_ids_with_releases(self):
        a = h.parse_args(["--mi-ids", "1", "2,3", "--releases", "5.1"])
        self.assertEqual(a.mi_ids, ["1", "2,3"])
        self.assertEqual(a.releases, "5.1")

    def test_three_tickets_rejected(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as ctx:
            h.parse_args(["--jira", "A-1", "B-2", "C-3"])
        self.assertEqual(ctx.exception.code, 2)
        self.assertTrue(err.getvalue().endswith("error: at most two tickets (a 5.1 and a 5.2 one)\n"))

    def test_both_sources_rejected_with_message(self):
        with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as ctx:
            h.parse_args([])
        self.assertEqual(ctx.exception.code, 2)
        self.assertTrue(err.getvalue().endswith("error: give either --jira or --mi-ids\n"))

    def test_help_mentions_usage(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as ctx:
            h.parse_args(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("--dry-run", out.getvalue())
        self.assertIn("Build the hub custom_repositories.json", out.getvalue())

    def test_help_lists_metavars_and_help_texts(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "400"}), \
                contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            h.parse_args(["--help"])
        text = out.getvalue()
        for expected in (
                "--jira KEY[=REL] [KEY[=REL] ...] one or two MSQA release tickets",
                "--mi-ids ID [ID ...] MI ids instead of Jira (space or comma separated)",
                "--releases RELEASES with --mi-ids: releases to build (default 5.1,5.2)",
                "--slfo-pr REL=ID,ID SLFO PullRequest ids for a release",
                "--proxy-pr-from REL=MINION_KEY also put the slfo_pr_* entries of this minion key "
                "(e.g. slmicro61_minion) on the micro proxy",
                "--outdir OUTDIR output directory (default hub-custom-repositories)",
                "--dry-run read Jira and print the plan; no IBS access, no files"):
            self.assertIn(expected, " ".join(text.split()))

    def test_help_keeps_the_docstring_layout(self):
        with mock.patch.dict(os.environ, {"COLUMNS": "400"}), \
                contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit):
            h.parse_args(["--help"])
        self.assertIn("\nExamples:\n  hub_release_repositories.py --jira MSQA-1061 MSQA-1062", out.getvalue())

    def test_uses_sys_argv_by_default(self):
        with mock.patch.object(sys, "argv", ["prog", "--mi-ids", "9"]):
            self.assertEqual(h.parse_args().mi_ids, ["9"])


class TestLoadPlan(unittest.TestCase):

    def args(self, *argv):
        return h.parse_args(list(argv))

    def test_mi_ids_split_on_commas_and_spaces(self):
        plan, tickets = h.load_plan(self.args("--mi-ids", "1,2", "3", ",4"))
        self.assertEqual(plan, {"5.1": ["1", "2", "3", "4"], "5.2": ["1", "2", "3", "4"]})
        self.assertEqual(tickets, [])

    def test_releases_are_stripped_and_limited(self):
        plan, _ = h.load_plan(self.args("--mi-ids", "1", "--releases", "5.2, 5.1"))
        self.assertEqual(list(plan), ["5.2", "5.1"])

    def test_bad_release(self):
        msg = exit_message(self, h.load_plan, self.args("--mi-ids", "1", "--releases", "5.1,6.0"))
        self.assertEqual(msg, "--releases must be a list of 5.1, 5.2")

    def jira_env(self, **env):
        base = {k: v for k, v in os.environ.items() if k not in ("JIRA_API_TOKEN", "JIRA_TOKEN", "JIRA_URL")}
        base.update(env)
        return mock.patch.dict(os.environ, base, clear=True)

    def test_no_token(self):
        with self.jira_env():
            msg = exit_message(self, h.load_plan, self.args("--jira", "MSQA-1"))
        self.assertIn("JIRA_API_TOKEN is not set", msg)

    def test_empty_token_counts_as_missing(self):
        with self.jira_env(JIRA_API_TOKEN="", JIRA_TOKEN=""):
            with self.assertRaises(SystemExit):
                h.load_plan(self.args("--jira", "MSQA-1"))

    def test_jira_flow_default_url_and_token(self):
        with self.jira_env(JIRA_API_TOKEN="abc"):
            with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-1", "Linux Manager 5.2", "SUSE:Maintenance:5")) as f:
                plan, tickets = h.load_plan(self.args("--jira", "MSQA-1"))
        f.assert_called_once_with("MSQA-1", "https://jira.suse.com", "abc")
        self.assertEqual(plan, {"5.1": ["5"], "5.2": ["5"]})
        self.assertEqual(tickets[0]["key"], "MSQA-1")

    def test_jira_alt_token_url_and_override(self):
        with self.jira_env(JIRA_TOKEN="alt", JIRA_URL="https://other"):
            with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-2", "weird", "SUSE:Maintenance:6")) as f:
                plan, tickets = h.load_plan(self.args("--jira", "MSQA-2=5.1"))
        f.assert_called_once_with("MSQA-2", "https://other", "alt")
        # a description without headings has only shared MIs (client tools): 5.2 gets them too
        self.assertEqual(plan, {"5.1": ["6"], "5.2": ["6"]})
        self.assertEqual(tickets[0]["release"], "5.1")

    def test_primary_token_preferred(self):
        with self.jira_env(JIRA_API_TOKEN="first", JIRA_TOKEN="second"):
            with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-1", "Linux Manager 5.1", "")) as f:
                h.load_plan(self.args("--jira", "MSQA-1"))
        self.assertEqual(f.call_args.args[2], "first")

    def test_empty_url_falls_back_to_default(self):
        with self.jira_env(JIRA_API_TOKEN="t", JIRA_URL=""):
            with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-1", "Linux Manager 5.1", "")) as f:
                h.load_plan(self.args("--jira", "MSQA-1"))
        self.assertEqual(f.call_args.args[1], "https://jira.suse.com")


class TestMain(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        self.sles = load_fixture("hub_generator_sles.json")
        self.micro = load_fixture("hub_generator_micro.json")
        self.calls = []

    def fake_generator(self, version, mis, slfo, workdir):
        self.calls.append((version, list(mis), list(slfo), workdir))
        self.assertTrue(Path(workdir).is_dir())
        data = self.sles if version.endswith("sles") else self.micro
        return json.loads(json.dumps(data)), [f"warn for {version}"]

    def run_main(self, *argv, generator=None):
        buf = io.StringIO()
        with mock.patch.object(h, "run_generator", side_effect=generator or self.fake_generator):
            with contextlib.redirect_stdout(buf):
                rc = h.main(list(argv))
        return rc, buf.getvalue()

    def test_mi_ids_run_writes_both_files(self):
        rc, out = self.run_main("--mi-ids", "1,2", "--outdir", str(self.out), "--slfo-pr", "5.1=9,8")
        self.assertEqual(rc, 0)
        self.assertEqual([c[:3] for c in self.calls],
                         [("51-sles", ["1", "2"], ["9", "8"]), ("51-micro", ["1", "2"], ["9", "8"]),
                          ("52-sles", ["1", "2"], []), ("52-micro", ["1", "2"], [])])
        for release in ("5.1", "5.2"):
            path = self.out / f"hub-{release}-custom_repositories.json"
            text = path.read_text(encoding="utf-8")
            self.assertEqual(json.loads(text), h.merge(self.sles, self.micro))
            self.assertIn('\n  "', text)  # indent=2
            self.assertEqual(text, json.dumps(h.merge(self.sles, self.micro), indent=2, sort_keys=True))
        self.assertIn("5.1: 2 MIs, SLFO PRs 9,8\n", out)
        self.assertIn("5.2: 2 MIs, SLFO PRs -\n", out)
        self.assertIn("  5.1-sles: warn for 51-sles\n", out)
        self.assertIn("  5.2-micro: warn for 52-micro\n", out)
        n = len(h.merge(self.sles, self.micro))
        self.assertIn(f"5.1: {n} keys -> {self.out / 'hub-5.1-custom_repositories.json'}\n", out)
        self.assertIn("  paste into custom_repositories of manager-5.2-qe-hub-testing, mi_ids empty\n", out)
        self.assertNotIn("containers:", out)

    def test_temp_dir_is_removed_and_distinct(self):
        self.run_main("--mi-ids", "1", "--outdir", str(self.out))
        dirs = {str(c[3]) for c in self.calls}
        self.assertEqual(len(dirs), 2)  # one workdir per release, shared by sles and micro
        self.assertEqual(self.calls[0][3], self.calls[1][3])
        for d in dirs:
            self.assertTrue(os.path.basename(d).startswith("hub-repos-"))
            self.assertFalse(os.path.exists(d))

    def test_outdir_is_created_recursively(self):
        deep = self.out / "a" / "b"
        self.run_main("--mi-ids", "1", "--releases", "5.1", "--outdir", str(deep))
        self.assertTrue((deep / "hub-5.1-custom_repositories.json").is_file())
        self.run_main("--mi-ids", "1", "--releases", "5.1", "--outdir", str(deep))  # exists already: no error

    def test_single_release(self):
        self.run_main("--mi-ids", "1", "--releases", "5.2", "--outdir", str(self.out))
        self.assertEqual(sorted(os.listdir(self.out)), ["hub-5.2-custom_repositories.json"])

    def test_dry_run_prints_plan_only(self):
        with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-9", "Linux Manager 5.2 MU", "SUSE:Maintenance:5\nNOT READY\nNOT READY", "Open")), \
                mock.patch.dict(os.environ, {"JIRA_API_TOKEN": "t"}):
            rc, out = self.run_main("--jira", "MSQA-9", "--dry-run", "--outdir", str(self.out),
                                    "--slfo-pr", "5.2=7")
        self.assertEqual(rc, 0)
        self.assertEqual(self.calls, [])
        self.assertFalse(self.out.exists())
        self.assertEqual(out.splitlines(), [
            "MSQA-9  Linux Manager 5.2 MU  [Open]  release 5.2",
            "  MIs: 5",
            "  WARNING: 2 entries still say NOT READY, repositories may not be published",
            "5.1: 1 MIs, SLFO PRs -",
            "5.2: 1 MIs, SLFO PRs 7",
        ])

    def test_dry_run_ticket_without_mis_and_not_ready(self):
        with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-9", "Linux Manager 5.1", "")), \
                mock.patch.dict(os.environ, {"JIRA_API_TOKEN": "t"}):
            rc, out = self.run_main("--jira", "MSQA-9", "--dry-run")
        self.assertEqual(rc, 0)
        self.assertIn("  MIs: none found\n", out)
        self.assertNotIn("WARNING", out)

    def test_dry_run_with_mi_ids_has_no_ticket_lines(self):
        _, out = self.run_main("--mi-ids", "1", "--dry-run", "--releases", "5.1")
        self.assertEqual(out, "5.1: 1 MIs, SLFO PRs -\n")

    def test_no_mis_found_aborts(self):
        with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-9", "Linux Manager 5.1", "")), \
                mock.patch.dict(os.environ, {"JIRA_API_TOKEN": "t"}):
            with self.assertRaises(SystemExit) as ctx:
                self.run_main("--jira", "MSQA-9", "--outdir", str(self.out))
        self.assertEqual(str(ctx.exception.code), "no MI ids found, nothing to generate")
        self.assertFalse(self.out.exists())

    def test_bad_option_messages_name_the_option(self):
        self.assertIn("--slfo-pr: expected", exit_message(self, self.run_main, "--mi-ids", "1", "--slfo-pr", "x"))
        self.assertIn("--proxy-pr-from: expected",
                      exit_message(self, self.run_main, "--mi-ids", "1", "--proxy-pr-from", "x"))

    def test_empty_plan_aborts(self):
        with mock.patch.object(h, "load_plan", return_value=({}, [])):
            with self.assertRaises(SystemExit) as ctx:
                self.run_main("--mi-ids", "1", "--outdir", str(self.out))
        self.assertIn("no MI ids", str(ctx.exception.code))

    def test_jira_run_prints_containers_hint_for_51_only(self):
        desc = "SUSE:Maintenance:11 SUSE:Maintenance:12"
        with mock.patch.object(h, "fetch_issue", return_value=issue("MSQA-1", "Linux Manager 5.1", desc)), \
                mock.patch.dict(os.environ, {"JIRA_API_TOKEN": "t"}):
            _, out = self.run_main("--jira", "MSQA-1", "--outdir", str(self.out))
        self.assertIn(f"  containers: {h.REGISTRY_HINT['5.1']}\n", out)
        self.assertEqual(out.count("containers:"), 1)
        self.assertIn("MSQA-1  Linux Manager 5.1  [Open]  release 5.1\n  MIs: 11 12\n", out)
        # the client tools MIs are shared: the 5.2 hub gets them as well
        self.assertEqual([c[0] for c in self.calls], ["51-sles", "51-micro", "52-sles", "52-micro"])

    def test_proxy_pr_from_applied(self):
        self.sles["slmicro61_minion"] = {"slfo_pr_5_x": "url"}
        self.micro["slmicro61_minion"] = {"slfo_pr_5_x": "url"}
        _, out = self.run_main("--mi-ids", "1", "--releases", "5.1", "--outdir", str(self.out),
                               "--proxy-pr-from", "5.1=slmicro61_minion")
        merged = json.loads((self.out / "hub-5.1-custom_repositories.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["proxy_transactional"]["slfo_pr_5_x"], "url")
        self.assertNotIn("slfo_pr_5_x", merged["proxy_non_transactional"])
        self.assertNotIn("proxy left unchanged", out)

    def test_proxy_pr_from_without_entries_warns(self):
        _, out = self.run_main("--mi-ids", "1", "--outdir", str(self.out),
                               "--proxy-pr-from", "5.1=nokey")
        self.assertEqual(out.count("WARNING: no slfo_pr_* entry on nokey, proxy left unchanged"), 1)
        self.assertIn("  WARNING: no slfo_pr_* entry on nokey, proxy left unchanged\n", out)
        merged = json.loads((self.out / "hub-5.2-custom_repositories.json").read_text(encoding="utf-8"))
        self.assertEqual(merged["proxy_transactional"], self.micro["proxy"])

    def test_generator_failure_propagates_and_writes_nothing(self):
        def boom(*a):
            raise SystemExit("generator failed")
        with self.assertRaises(SystemExit):
            self.run_main("--mi-ids", "1", "--outdir", str(self.out), generator=boom)
        self.assertEqual(os.listdir(self.out), [])

    def test_bad_slfo_pr_is_rejected_before_any_work(self):
        with self.assertRaises(SystemExit):
            self.run_main("--mi-ids", "1", "--slfo-pr", "x", "--outdir", str(self.out))
        self.assertEqual(self.calls, [])

    def test_script_runs_as_program(self):
        res = subprocess.run([sys.executable, os.path.join(target_module_path, "hub_release_repositories.py"),
                              "--mi-ids", "1", "--releases", "5.2", "--dry-run"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertEqual(res.stdout, "5.2: 1 MIs, SLFO PRs -\n")

    def test_script_exit_code_on_error(self):
        res = subprocess.run([sys.executable, os.path.join(target_module_path, "hub_release_repositories.py"),
                              "--mi-ids", "1", "--releases", "7.7"],
                             capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 1)
        self.assertIn("--releases must be a list", res.stderr)


class TestTicketPullRequestsAndDueDate(unittest.TestCase):
    """What parse_ticket reads for bv-prepare: the SLFO pull requests, the ones of the server/proxy Packages, the due date."""

    SLFO = "SLFO:Products:MultiLinuxManagerTools"

    def parse(self, description, **fields):
        data = issue("MSQA-9", "Linux Manager 5.2", description)
        data["fields"].update(fields)
        return h.parse_ticket(data)

    def test_a_pull_request_in_two_rows_is_listed_once_in_the_order_of_the_description(self):
        t = self.parse(f"|a|{self.SLFO}:PullRequest:20|\n|b|{self.SLFO}:PullRequest:10| |{self.SLFO}:PullRequest:20|")
        self.assertEqual(t["slfo_prs"], ["20", "10"])

    def test_the_packages_pull_requests_are_the_ones_of_a_packages_repository_only(self):
        t = self.parse(f"|a|{self.SLFO}:Packages:PullRequest:70|\n|b|{self.SLFO}:Packages:PullRequest:70|\n"
                       f"|c|{self.SLFO}:PullRequest:80|")
        self.assertEqual(t["slfo_prs"], ["70", "80"])
        self.assertEqual(t["packages_prs"], ["70"])

    def test_a_totest_repository_has_no_pull_request_but_the_rest_of_its_row_counts(self):
        t = self.parse(f"|a|released|{self.SLFO}:SL-Micro-6:ToTest| |{self.SLFO}:PullRequest:55|")
        self.assertEqual(t["slfo_prs"], ["55"])

    def test_the_due_date_of_jira_wins_over_the_one_in_the_description(self):
        t = self.parse("Due date: 2026-12-25", duedate="2026-12-24")
        self.assertEqual(t["due_date"], "2026-12-24")

    def test_the_due_date_is_read_from_the_description_without_the_field(self):
        self.assertEqual(self.parse("Release.\nDue date: 2026-12-25\n")["due_date"], "2026-12-25")
        self.assertEqual(self.parse("Release.\nDue date: 2026-12-25\n", duedate=None)["due_date"], "2026-12-25")

    def test_no_due_date_at_all(self):
        self.assertIsNone(self.parse("nothing")["due_date"])

    def test_a_ticket_without_description_has_nothing_to_release(self):
        t = h.parse_ticket({"key": "MSQA-9", "fields": {"summary": "Linux Manager 5.2", "description": None,
                                                         "status": {"name": "Open"}}})
        self.assertEqual((t["mi_ids"], t["slfo_prs"], t["not_ready_rows"]), ([], [], []))


class TestPlanWithPullRequestsOnly(unittest.TestCase):

    def test_a_pull_request_of_a_ticket_without_the_packages_key_reaches_both_releases(self):
        ticket = {"release": "5.2", "mi_ids": [], "slfo_prs": ["9"]}
        self.assertEqual(h.plan_releases([ticket]), {"5.1": [], "5.2": []})


if __name__ == "__main__":
    unittest.main()
