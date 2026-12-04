import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

current_dir = os.path.dirname(os.path.abspath(__file__))
target_module_path = os.path.abspath(os.path.join(current_dir, '..', 'test_review_summary'))
if target_module_path not in sys.path:
    sys.path.insert(0, target_module_path)

import test_review_summary as rs

SCRIPT = os.path.join(target_module_path, "test_review_summary.py")
TESTDATA = os.path.join(current_dir, "testdata")


def step(status):
    return {"result": {"status": status}}


def scenario(name, statuses, tags=(), kind="scenario"):
    return {"type": kind, "name": name, "steps": [step(s) for s in statuses], "tags": [{"name": t} for t in tags]}


def feature(name, elements, tags=()):
    return {"name": name, "elements": elements, "tags": [{"name": t} for t in tags]}


def tag(name):
    return {"name": name}


class ReviewSummaryCase(unittest.TestCase):

    def write(self, data, raw=None):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "report.json")
        with open(path, "w", encoding="utf-8") as f:
            if raw is None:
                json.dump(data, f)
            else:
                f.write(raw)
        return path

    def summary(self, data):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rs.generate_summary(self.write(data))
        return out.getvalue()


class TestGetStatus(unittest.TestCase):

    def test_each_tag_maps_to_status(self):
        for name, status in (("@new_issue", "New and reported"), ("@under_debugging", "Debugging"),
                             ("@bug_reported", "Bug reported"), ("@test_issue", "Test Framework issue"),
                             ("@flaky", "Flaky Test")):
            with self.subTest(tag=name):
                self.assertEqual(rs.get_status([tag(name)]), status)

    def test_mapping_is_complete(self):
        self.assertEqual(len(rs.TAG_MAPPING), 5)

    def test_no_tags(self):
        self.assertEqual(rs.get_status([]), "Not reported")

    def test_irrelevant_tags(self):
        self.assertEqual(rs.get_status([tag("@smoke"), {"other": 1}]), "Not reported")

    def test_first_matching_tag_wins(self):
        self.assertEqual(rs.get_status([tag("@smoke"), tag("@flaky"), tag("@new_issue")]), "Flaky Test")
        self.assertEqual(rs.get_status([tag("@new_issue"), tag("@flaky")]), "New and reported")

    def test_tag_without_name_is_skipped(self):
        self.assertEqual(rs.get_status([{}, tag("@bug_reported")]), "Bug reported")

    def test_tag_name_is_case_sensitive(self):
        self.assertEqual(rs.get_status([tag("@FLAKY")]), "Not reported")


class TestGenerateSummary(ReviewSummaryCase):

    def test_header_and_empty_report(self):
        self.assertEqual(self.summary([]), (
            "=====================\n"
            " TEST REVIEW SUMMARY \n"
            "=====================\n"
            "\n"
            "- Failed Features: 0\n"
            "- Failed Scenarios: 0\n"
            "- Breakdown by Status:\n"
            "\n"
            "---------------------------------------------------\n"
            " List of failed features and first failed scenario \n"
            "---------------------------------------------------\n"))

    def test_only_passing_scenarios(self):
        out = self.summary([feature("F", [scenario("s", ["passed", "skipped"])])])
        self.assertIn("- Failed Features: 0\n- Failed Scenarios: 0\n", out)
        self.assertNotIn("* F", out)

    def test_full_report(self):
        data = [
            feature("Login", [
                scenario("ok", ["passed"]),
                scenario("bad one", ["passed", "failed"], ["@flaky"]),
                scenario("bad two", ["failed"]),
            ], tags=["@smoke"]),
            feature("Search", [scenario("broken", ["failed"], ["@bug_reported"])], tags=["@new_issue"]),
            feature("Clean", [scenario("fine", ["passed"])]),
        ]
        out = self.summary(data)
        self.assertEqual(out, (
            "=====================\n"
            " TEST REVIEW SUMMARY \n"
            "=====================\n"
            "\n"
            "- Failed Features: 2\n"
            "- Failed Scenarios: 3\n"
            "- Breakdown by Status:\n"
            " - Flaky Test: 1\n"
            " - New and reported: 1\n"
            " - Not reported: 1\n"
            "\n"
            "---------------------------------------------------\n"
            " List of failed features and first failed scenario \n"
            "---------------------------------------------------\n"
            "* Login\n"
            "    * [Flaky Test] bad one\n"
            "* Search\n"
            "    * [New and reported] broken\n"))

    def test_feature_tags_apply_to_scenarios_and_come_first(self):
        data = [feature("F", [scenario("s", ["failed"], ["@flaky"])], tags=["@under_debugging"])]
        self.assertIn("    * [Debugging] s\n", self.summary(data))

    def test_scenario_tag_used_when_feature_has_none(self):
        data = [feature("F", [scenario("s", ["failed"], ["@test_issue"])])]
        self.assertIn("    * [Test Framework issue] s\n", self.summary(data))

    def test_background_is_ignored_even_when_failed(self):
        data = [feature("F", [scenario("bg", ["failed"], kind="background"), scenario("s", ["passed"])])]
        out = self.summary(data)
        self.assertIn("- Failed Scenarios: 0\n", out)
        self.assertNotIn("bg", out)

    def test_element_without_type_is_ignored(self):
        data = [feature("F", [{"name": "x", "steps": [step("failed")]}])]
        self.assertIn("- Failed Features: 0\n", self.summary(data))

    def test_only_failed_status_counts(self):
        data = [feature("F", [scenario("a", ["undefined"]), scenario("b", ["pending"]),
                              scenario("c", ["FAILED"]), scenario("d", ["failed"])])]
        out = self.summary(data)
        self.assertIn("- Failed Scenarios: 1\n", out)
        self.assertIn("    * [Not reported] d\n", out)

    def test_only_first_failure_of_a_feature_is_listed(self):
        data = [feature("F", [scenario("first", ["failed"]), scenario("second", ["failed"])])]
        out = self.summary(data)
        self.assertIn("- Failed Features: 1\n- Failed Scenarios: 2\n", out)
        self.assertIn("first", out)
        self.assertNotIn("second", out)
        self.assertEqual(out.count("* F"), 1)

    def test_first_recorded_flag_is_per_feature(self):
        data = [feature("A", [scenario("a1", ["failed"])]), feature("B", [scenario("b1", ["failed"])])]
        out = self.summary(data)
        self.assertIn("* A\n    * [Not reported] a1\n* B\n    * [Not reported] b1\n", out)

    def test_status_counts_cover_all_failures_not_just_listed(self):
        data = [feature("F", [scenario("a", ["failed"], ["@flaky"]), scenario("b", ["failed"], ["@flaky"]),
                              scenario("c", ["failed"], ["@bug_reported"])])]
        out = self.summary(data)
        self.assertIn(" - Bug reported: 1\n - Flaky Test: 2\n", out)

    def test_breakdown_hides_zero_and_is_sorted(self):
        data = [feature("F", [scenario("a", ["failed"], ["@under_debugging"]),
                              scenario("b", ["failed"], ["@new_issue"]),
                              scenario("c", ["failed"], ["@test_issue"])])]
        out = self.summary(data)
        lines = [line for line in out.splitlines() if line.startswith(" - ")]
        self.assertEqual(lines, [" - Debugging: 1", " - New and reported: 1", " - Test Framework issue: 1"])

    def test_defaults_for_missing_names_and_fields(self):
        data = [{"elements": [{"type": "scenario", "steps": [{"result": {"status": "failed"}}]}]}]
        self.assertIn("* Unknown Feature\n    * [Not reported] Unnamed Scenario\n", self.summary(data))

    def test_features_without_elements(self):
        self.assertIn("- Failed Features: 0\n", self.summary([{"name": "F"}]))

    def test_steps_missing_or_without_result(self):
        data = [feature("F", [{"type": "scenario", "name": "s"},
                              {"type": "scenario", "name": "t", "steps": [{}, {"result": {}}]}])]
        self.assertIn("- Failed Scenarios: 0\n", self.summary(data))

    def test_any_failed_step_fails_the_scenario(self):
        data = [feature("F", [scenario("s", ["passed", "failed", "skipped"])])]
        self.assertIn("- Failed Scenarios: 1\n", self.summary(data))

    def test_fixture_report(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rs.generate_summary(os.path.join(TESTDATA, "review_summary_report.json"))
        out = buf.getvalue()
        self.assertIn("- Failed Features: 2\n- Failed Scenarios: 3\n", out)
        self.assertIn(" - Bug reported: 1\n", out)
        self.assertIn("* Core - Clients\n    * [Bug reported] Register a Debian client\n", out)

    def test_report_is_read_as_utf8(self):
        data = [feature("Fé", [scenario("sçénario ✓", ["failed"])])]
        path = self.write(data)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rs.generate_summary(path)
        self.assertIn("sçénario ✓", out.getvalue())


class TestErrors(ReviewSummaryCase):

    def run_failing(self, path):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            rs.generate_summary(path)
        return ctx.exception.code, out.getvalue()

    def test_missing_file(self):
        code, out = self.run_failing(os.path.join(tempfile.gettempdir(), "does-not-exist-review-summary.json"))
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("Error reading JSON file: "))
        self.assertNotIn("TEST REVIEW SUMMARY", out)

    def test_invalid_json(self):
        code, out = self.run_failing(self.write(None, raw="{not json"))
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("Error reading JSON file: "))

    def test_directory_instead_of_file(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = self.run_failing(d)
        self.assertEqual(code, 1)
        self.assertIn("Error reading JSON file", out)

    def test_unreadable_file(self):
        path = self.write([])
        with mock.patch("builtins.open", side_effect=PermissionError("denied")):
            code, out = self.run_failing(path)
        self.assertEqual((code, out), (1, "Error reading JSON file: denied\n"))

    def test_open_called_for_reading_as_utf8(self):
        path = self.write([])
        real_open = open
        with mock.patch("builtins.open", side_effect=real_open) as op, contextlib.redirect_stdout(io.StringIO()):
            rs.generate_summary(path)
        self.assertEqual(op.call_args.args, (path, "r"))
        self.assertEqual(op.call_args.kwargs, {"encoding": "utf-8"})


class TestCli(ReviewSummaryCase):

    def run_script(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60)

    def test_cli_prints_summary(self):
        path = self.write([feature("F", [scenario("s", ["failed"], ["@flaky"])])])
        res = self.run_script(path)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("- Failed Features: 1\n", res.stdout)
        self.assertIn("    * [Flaky Test] s\n", res.stdout)

    def test_cli_unreadable_file_exits_1(self):
        res = self.run_script(os.path.join(tempfile.gettempdir(), "no-such-review-summary.json"))
        self.assertEqual(res.returncode, 1)
        self.assertIn("Error reading JSON file", res.stdout)

    def test_cli_without_argument_is_a_usage_error(self):
        res = self.run_script()
        self.assertEqual(res.returncode, 2)
        self.assertIn("the following arguments are required: jsonfile", res.stderr)

    def test_cli_help(self):
        res = self.run_script("--help")
        self.assertEqual(res.returncode, 0)
        self.assertIn("Parse Cucumber JSON report for summary.", res.stdout)
        self.assertIn("Path to cucumber_report.html.json", res.stdout)


if __name__ == "__main__":
    unittest.main()
