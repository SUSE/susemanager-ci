# Copyright (c) 2026 SUSE LLC
#
# This software is licensed to you under the GNU General Public License,
# version 2 (GPLv2). There is NO WARRANTY for this software, express or
# implied, including the implied warranties of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. You should have received a copy of GPLv2
# along with this software; if not, see
# http://www.gnu.org/licenses/old-licenses/gpl-2.0.txt.

"""
Tests for edit_bci_project/edit.py (the wait logic is in test_edit_bci_wait.py).

osc (subprocess.run) and the HTTP transport (requests.get) are mocked, but the
libraries themselves are real: the HTML is parsed by the real BeautifulSoup and the
responses are real requests.Response objects, so that an incompatible bump of
requests or beautifulsoup4 is caught here.
"""

import contextlib
import functools
import io
import os
import subprocess
import sys
import tempfile
import unittest
import warnings
import xml.etree.ElementTree as ET
from unittest import mock

import requests
import bs4

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', 'edit_bci_project'))
import edit  # noqa: E402

TESTDATA = os.path.join(os.path.dirname(__file__), 'testdata')


def data(name):
    with open(os.path.join(TESTDATA, name), encoding='utf-8') as f:
        return f.read()


def response(text="", status=200, url="http://example.invalid/"):
    """A real requests.Response, as requests.get would return it."""
    r = requests.Response()
    r.status_code = status
    r._content = text.encode('utf-8')
    r.encoding = 'utf-8'
    r.url = url
    r.reason = {200: "OK", 404: "Not Found", 500: "Internal Server Error"}.get(status, "")
    return r


def run_main(argv):
    """Runs edit.main() with argv; returns (exit code or None, stdout)."""
    out = io.StringIO()
    code = None
    with mock.patch.object(sys, 'argv', ['edit.py'] + argv), contextlib.redirect_stdout(out):
        try:
            edit.main()
        except SystemExit as e:
            code = e.code
    return code, out.getvalue()


class LibraryApiTest(unittest.TestCase):
    """Pins the parts of requests/bs4 that edit.py relies on."""

    def test_requests_response_surface(self):
        ok = response("hello\nworld")
        ok.raise_for_status()
        self.assertEqual(ok.text.splitlines(), ["hello", "world"])
        with self.assertRaises(requests.exceptions.HTTPError) as cm:
            response("", 404).raise_for_status()
        self.assertIsInstance(cm.exception, requests.exceptions.RequestException)
        self.assertIsInstance(requests.exceptions.ConnectionError(), requests.exceptions.RequestException)
        self.assertTrue(callable(requests.get))

    def test_beautifulsoup_surface(self):
        soup = bs4.BeautifulSoup('<a href="x.txt">x</a><a>none</a><a href="">e</a>', 'html.parser')
        links = soup.find_all('a')
        self.assertEqual([a.get('href') for a in links], ["x.txt", None, ""])


class RunOscCommandTest(unittest.TestCase):

    def test_success_returns_stdout_and_passes_arguments(self):
        with mock.patch('subprocess.run') as run:
            run.return_value = mock.Mock(stdout="the output")
            out = edit.run_osc_command(["osc", "api", "/x"], input_data="in", timeout=7)
        self.assertEqual(out, "the output")
        run.assert_called_once_with(
            ["osc", "api", "/x"], input="in", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding="utf-8", check=True, cwd=tempfile.gettempdir(), timeout=7)

    def test_defaults(self):
        with mock.patch('subprocess.run') as run:
            run.return_value = mock.Mock(stdout="")
            edit.run_osc_command(["osc"])
        self.assertIsNone(run.call_args.kwargs['input'])
        self.assertIsNone(run.call_args.kwargs['timeout'])

    def test_failure_logs_output_and_exits_1(self):
        err = subprocess.CalledProcessError(1, ["osc"], output="  out text \n", stderr=" err text\n")
        with mock.patch('subprocess.run', side_effect=err), \
                self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            edit.run_osc_command(["osc"])
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(cm.records[0].getMessage(), "STDOUT:\nout text\nSTDERR:\nerr text")

    def test_timeout_is_not_caught(self):
        with mock.patch('subprocess.run', side_effect=subprocess.TimeoutExpired(["osc"], 1)):
            with self.assertRaises(subprocess.TimeoutExpired):
                edit.run_osc_command(["osc"], timeout=1)


class GetMiRepoNamesTest(unittest.TestCase):

    def get(self, xml):
        with mock.patch.object(edit, 'run_osc_command', return_value=xml) as run:
            try:
                return edit.get_mi_repo_names("https://api", "SUSE:Maintenance:4444"), run
            except SystemExit:
                raise

    def test_filters_replaces_and_deduplicates(self):
        repos, run = self.get(data('edit_bci_mi_meta.xml'))
        self.assertEqual(repos, ["SUSE_SLFO_1.2", "SUSE_SLFO_Products_Bar"])
        run.assert_called_once_with(["osc", "-A", "https://api", "meta", "prj", "SUSE:Maintenance:4444"])

    def test_filter_is_anchored_at_start(self):
        xml = ('<project><repository name="r">'
               '<path project="X:SUSE:Maintenance:1"/><path project="Y:SUSE:Updates:2"/>'
               '<path project="SUSE:Updates"/><path project="SUSE:Maintenance"/>'
               '</repository></project>')
        repos, _ = self.get(xml)
        self.assertEqual(repos, ["X_SUSE_Maintenance_1", "Y_SUSE_Updates_2"])

    def test_only_repository_paths_are_used(self):
        xml = '<project><path project="Top:Level"/><repository name="r"><path project="A:B"/></repository></project>'
        repos, _ = self.get(xml)
        self.assertEqual(repos, ["A_B"])

    def test_no_valid_base_project_exits_1(self):
        xml = '<project><repository name="r"><path project="SUSE:Updates:1"/><path repository="x"/></repository></project>'
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.get(xml)
        self.assertEqual(e.exception.code, 1)
        self.assertIn("Could not find any valid base projects in SUSE:Maintenance:4444 metadata.",
                      "\n".join(cm.output))

    def test_invalid_xml_exits_1(self):
        with self.assertLogs(level="ERROR"), self.assertRaises(SystemExit) as e:
            self.get("<project><unclosed>")
        self.assertEqual(e.exception.code, 1)


class VerifyMetadataTest(unittest.TestCase):

    MI = "SUSE:Maintenance:4444"

    def verify(self, *projects, repo="containerfile"):
        paths = "".join(f'<path project="{p}" repository="x"/>' for p in projects)
        xml = f'<project><repository name="{repo}">{paths}</repository></project>'
        with mock.patch.object(edit, 'run_osc_command', return_value=xml) as run:
            edit.verify_metadata("https://api", "prj", self.MI)
        run.assert_called_once_with(["osc", "-A", "https://api", "meta", "prj", "prj"])

    def test_passes(self):
        with self.assertLogs(level="INFO") as cm:
            self.verify("SUSE:SLFO:1.2", self.MI)
        self.assertIn("Metadata verification passed.", "\n".join(cm.output))

    def test_stale_mi_exits_1(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.verify("SUSE:Maintenance:1111", self.MI)
        self.assertEqual(e.exception.code, 1)
        self.assertIn("['SUSE:Maintenance:1111']", "\n".join(cm.output))

    def test_missing_mi_exits_1(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.verify("SUSE:SLFO:1.2")
        self.assertEqual(e.exception.code, 1)
        self.assertIn(f"expected MI path '{self.MI}' not found", "\n".join(cm.output))

    def test_non_mi_maintenance_like_names_are_not_stale(self):
        # only SUSE:Maintenance:<digits> exactly counts as an MI path
        self.verify("SUSE:Maintenance:abc", "SUSE:Maintenance:12:x", "XSUSE:Maintenance:5", self.MI)

    def test_only_containerfile_repository_is_checked(self):
        xml = ('<project><repository name="containerfile"><path project="SUSE:Maintenance:4444"/></repository>'
               '<repository name="other"><path project="SUSE:Maintenance:9"/></repository></project>')
        with mock.patch.object(edit, 'run_osc_command', return_value=xml):
            edit.verify_metadata("u", "prj", self.MI)

    def test_path_without_project_is_ignored(self):
        xml = '<project><repository name="containerfile"><path repository="x"/><path project="SUSE:Maintenance:4444"/></repository></project>'
        with mock.patch.object(edit, 'run_osc_command', return_value=xml):
            edit.verify_metadata("u", "prj", self.MI)


class DescribeTest(unittest.TestCase):

    def test_with_and_without_details(self):
        self.assertEqual(edit._describe([("a", "x86_64", "failed", "why"), ("b", "s390x", "blocked", "")]),
                         "a (x86_64) failed: why; b (s390x) blocked")
        self.assertEqual(edit._describe([]), "")


class WaitSetupTest(unittest.TestCase):
    """What wait_for_build_completion hands to osc and the clock."""

    def test_first_sleep_command_and_timeout_argument(self):
        sleeps, calls = [], []

        def run(cmd, timeout=None):
            calls.append((cmd, timeout))
            return ('<r><result arch="x86_64"><status package="a" code="succeeded"/></result></r>')

        edit.wait_for_build_completion("https://api", "prj", repository="repo", timeout=500,
                                       sleep=sleeps.append, now=lambda: 100, run=run)
        self.assertEqual(sleeps, [60])
        self.assertEqual(calls, [(["osc", "-A", "https://api", "results", "prj", "-r", "repo", "--xml"], 500)])

    def test_remaining_time_is_passed_and_at_least_1s(self):
        times = iter([0, 0, 599.9, 600])
        timeouts = []

        def run(cmd, timeout=None):
            timeouts.append(timeout)
            return '<r/>'

        with self.assertRaises(SystemExit):
            edit.wait_for_build_completion("u", "p", timeout=600, sleep=lambda s: None,
                                           now=lambda: next(times), run=run)
        self.assertEqual(timeouts[0], 1)  # 0.1 s left rounds up to the 1 s floor


class WaitBehaviourTest(unittest.TestCase):
    """Edge cases of the polling loop, complementing test_edit_bci_wait.py."""

    def wait(self, answers, **kw):
        it = iter(answers)
        t = [0]
        sleeps = []

        def sleep(s):
            sleeps.append(s)
            t[0] += s

        def run(cmd, timeout=None):
            a = next(it)
            if isinstance(a, BaseException):
                raise a
            return a

        kw.setdefault('timeout', 100000)
        try:
            return edit.wait_for_build_completion("u", "p", sleep=sleep, now=lambda: t[0], run=run, **kw), sleeps
        except SystemExit as e:
            e.sleeps = sleeps
            raise

    @staticmethod
    def res(*pkgs, arch="x86_64"):
        body = "".join(f'<status package="{p}" code="{c}"/>' for p, c in pkgs)
        return f'<r><result arch="{arch}">{body}</result></r>'

    def test_polls_every_20_seconds_until_done(self):
        root, sleeps = self.wait([self.res(("a", "building")), self.res(("a", "scheduled")),
                                  self.res(("a", "succeeded"))])
        self.assertEqual(sleeps, [60, 20, 20])
        self.assertEqual(root.find(".//status").get('code'), "succeeded")

    def test_excluded_and_disabled_are_final(self):
        root, _ = self.wait([self.res(("a", "excluded"), ("b", "disabled"), ("c", "succeeded"))])
        self.assertEqual(len(root.findall(".//status")), 3)

    def test_empty_result_waits_then_succeeds(self):
        with self.assertLogs(level="INFO") as cm:
            root, sleeps = self.wait(["<r/>", self.res(("a", "succeeded"))])
        self.assertEqual(sleeps, [60, 20])
        self.assertIn("No package status found yet. Waiting...", "\n".join(cm.output))

    def test_no_status_until_deadline_exits_2(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait(["<r/>"] * 20, timeout=100)
        self.assertEqual(e.exception.code, 2)

    def test_deadline_message_names_pending_packages(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait([self.res(("a", "building"))] * 20, timeout=100)
        self.assertEqual(e.exception.code, 2)
        self.assertIn("timeout after 100s, non-final packages: a (x86_64) building", "\n".join(cm.output))

    def test_deadline_exactly_reached_during_pending_poll(self):
        # now == deadline right after an in-progress answer: still exit 2, not another sleep/poll
        with self.assertRaises(SystemExit) as e:
            self.wait([self.res(("a", "building"))] * 3, timeout=60)
        self.assertEqual(e.exception.code, 2)

    def test_errors_recover_and_reset_counter(self):
        boom = RuntimeError("x")
        answers = ([boom] * 9 + [self.res(("a", "building"))] + [boom] * 9 + [self.res(("a", "succeeded"))])
        root, sleeps = self.wait(answers)
        self.assertEqual(sleeps.count(10), 18)
        self.assertEqual(root.find(".//status").get('code'), "succeeded")

    def test_ten_errors_exit_3_after_nine_retry_sleeps(self):
        with self.assertLogs(level="WARNING") as cm, self.assertRaises(SystemExit) as e:
            self.wait([RuntimeError("down")] * 20)
        self.assertEqual(e.exception.code, 3)
        self.assertEqual(e.exception.sleeps, [60] + [10] * 9)
        msgs = "\n".join(cm.output)
        self.assertIn("Error during polling (1/10): down. Retrying...", msgs)
        self.assertIn("Giving up after 10 consecutive polling errors: down", msgs)

    def test_invalid_xml_is_a_polling_error(self):
        root, sleeps = self.wait(["<not xml", self.res(("a", "succeeded"))])
        self.assertEqual(sleeps, [60, 10])

    def test_unresolvable_resolved_within_grace_is_ok(self):
        answers = [self.res(("a", "unresolvable"))] * 3 + [self.res(("a", "succeeded"))]
        root, _ = self.wait(answers, unresolvable_grace=900)
        self.assertEqual(root.find(".//status").get('code'), "succeeded")

    def test_unresolvable_exactly_at_grace_fails(self):
        # first seen at t=60, seen again at t=80 and t=100: 40 s >= grace 40
        answers = [self.res(("a", "unresolvable"))] * 10
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait(answers, unresolvable_grace=40)
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(e.exception.sleeps, [60, 20, 20])
        self.assertIn("a (x86_64) unresolvable for 0 min", "\n".join(cm.output))

    def test_unresolvable_grace_message_in_minutes(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit):
            self.wait([self.res(("a", "unresolvable"))] * 100, unresolvable_grace=120)
        self.assertIn("unresolvable for 2 min", "\n".join(cm.output))

    def test_unresolvable_timer_resets_when_package_recovers(self):
        answers = ([self.res(("a", "unresolvable"))] * 2 + [self.res(("a", "building"))]
                   + [self.res(("a", "unresolvable"))] * 2 + [self.res(("a", "succeeded"))])
        root, sleeps = self.wait(answers, unresolvable_grace=50)
        self.assertEqual(root.find(".//status").get('code'), "succeeded")

    def test_unresolvable_is_tracked_per_arch_and_package(self):
        # b is unresolvable for the whole time; a only appears later and must have its own timer
        answers = [self.res(("b", "unresolvable"))] * 2 + [
            '<r><result arch="x86_64"><status package="b" code="unresolvable"/></result>'
            '<result arch="s390x"><status package="b" code="unresolvable"/></result></r>'] + [
            self.res(("b", "succeeded"))]
        root, sleeps = self.wait(answers, unresolvable_grace=45)
        self.assertEqual(sleeps, [60, 20, 20, 20])

    def test_failure_beats_pending_and_reports_all_failed(self):
        xml = self.res(("a", "building"), ("b", "failed"), ("c", "broken"))
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait([xml])
        self.assertEqual(e.exception.code, 1)
        self.assertIn("b (x86_64) failed; c (x86_64) broken", "\n".join(cm.output))

    def test_details_are_stripped(self):
        xml = ('<r><result arch="x86_64"><status package="a" code="failed"><details>  boom \n</details>'
               '</status></result></r>')
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit):
            self.wait([xml])
        self.assertIn("a (x86_64) failed: boom", "\n".join(cm.output))
        self.assertNotIn("boom ", "\n".join(cm.output))

    def test_in_progress_message_counts_pending(self):
        with self.assertLogs(level="INFO") as cm:
            self.wait([self.res(("a", "building"), ("b", "scheduled"), ("c", "succeeded")),
                       self.res(("a", "succeeded"), ("b", "succeeded"), ("c", "succeeded"))])
        self.assertIn("Build in progress. Packages processing: 2", "\n".join(cm.output))


class WaitDeadlineBoundaryTest(unittest.TestCase):
    """The clock is moved by osc itself (a slow answer), to hit each deadline check."""

    PENDING = '<r><result arch="x86_64"><status package="a" code="building"/></result></r>'
    FINAL = '<r><result arch="x86_64"><status package="a" code="succeeded"/></result></r>'

    def wait(self, answer, run_takes, **kw):
        t = [0]
        polls = []
        sleeps = []

        def run(cmd, timeout=None):
            polls.append(timeout)
            t[0] += run_takes
            if isinstance(answer, BaseException):
                raise answer
            return answer

        def sleep(s):
            sleeps.append(s)
            t[0] += s

        kw.setdefault('timeout', 100)
        try:
            return edit.wait_for_build_completion("u", "p", sleep=sleep, now=lambda: t[0], run=run, **kw)
        except SystemExit as e:
            e.polls = polls
            e.sleeps = sleeps
            raise

    def test_deadline_reached_exactly_at_loop_start_stops_before_polling(self):
        # start 60 + 20 s sleep: the second loop starts at t == deadline
        with self.assertRaises(SystemExit) as e:
            self.wait(self.PENDING, 0, timeout=20)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 1)

    def test_pending_answer_arriving_exactly_at_deadline_exits_2(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait(self.PENDING, 40, timeout=40)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 1)
        self.assertEqual(e.exception.sleeps, [60])  # no further sleep once the deadline is reached
        self.assertIn("non-final packages: a (x86_64) building", "\n".join(cm.output))

    def test_empty_answer_arriving_exactly_at_deadline_exits_2(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait("<r/>", 40, timeout=40)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 1)
        self.assertIn("no package status found", "\n".join(cm.output))

    def test_empty_answer_just_before_the_deadline_polls_again(self):
        with self.assertRaises(SystemExit) as e:
            self.wait("<r/>", 19, timeout=40)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 2)

    def test_pending_answer_just_before_the_deadline_polls_again(self):
        with self.assertRaises(SystemExit) as e:
            self.wait(self.PENDING, 19, timeout=40)
        self.assertEqual(len(e.exception.polls), 2)

    def test_polling_error_exactly_at_deadline_exits_2(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait(RuntimeError("slow failure"), 40, timeout=40)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 1)
        self.assertIn("timeout after 40s, last polling error: slow failure", "\n".join(cm.output))

    def test_polling_error_just_before_the_deadline_retries(self):
        with self.assertRaises(SystemExit) as e:
            self.wait(RuntimeError("x"), 29, timeout=40)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(len(e.exception.polls), 2)

    def test_zero_timeout_reports_that_no_status_was_seen(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.wait(self.PENDING, 0, timeout=0)
        self.assertEqual(e.exception.code, 2)
        self.assertEqual(e.exception.polls, [])
        self.assertIn("non-final packages: no package status yet", "\n".join(cm.output))

    def test_default_arguments(self):
        # default repository, default timeout (handed to osc) and default unresolvable grace (900 s)
        t = [0]
        cmds, timeouts = [], []

        def run(cmd, timeout=None):
            cmds.append(cmd)
            timeouts.append(timeout)
            return '<r><result arch="x86_64"><status package="a" code="unresolvable"/></result></r>'

        def sleep(s):
            t[0] += s

        with self.assertRaises(SystemExit) as e:
            edit.wait_for_build_completion("u", "p", sleep=sleep, now=lambda: t[0], run=run)
        self.assertEqual(e.exception.code, 1)
        self.assertEqual(cmds[0][-3:], ["-r", "containerfile", "--xml"])
        self.assertEqual(timeouts[0], 3600)
        self.assertEqual(t[0], 60 + 900)  # first seen at 60 s, fails at 60 + 900 s

    def test_all_stuck_packages_are_reported(self):
        xml = ('<r><result arch="x86_64"><status package="a" code="unresolvable"><details>da</details></status>'
               '<status package="b" code="unresolvable"><details>db</details></status></result></r>')
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit):
            self.wait(xml, 0, timeout=100000, unresolvable_grace=0)
        self.assertEqual(cm.records[0].getMessage(),
                         "ERROR: a (x86_64) unresolvable for 0 min: da; b (x86_64) unresolvable for 0 min: db")


class PrintMiBuildInfoTest(unittest.TestCase):

    MI = "SUSE:Maintenance:4444"

    def results(self, xml):
        return ET.fromstring(xml)

    def test_prints_only_bdeps_of_mi_project_and_builds_command(self):
        res = self.results('<r><result arch="x86_64"><status package="server-image" code="succeeded"/></result></r>')
        out = io.StringIO()
        with mock.patch.object(edit, 'run_osc_command', return_value=data('edit_bci_buildinfo.xml')) as run, \
                contextlib.redirect_stdout(out):
            edit.print_mi_build_info("https://api", "prj", self.MI, res, repository="repo")
        run.assert_called_once_with(["osc", "-A", "https://api", "buildinfo", "prj", "server-image", "repo", "x86_64"])
        self.assertEqual(out.getvalue().splitlines(), [
            '  <bdep name="bash" version="5.2" release="1.1" arch="x86_64" project="SUSE:Maintenance:4444" '
            'repository="SUSE_SLFO_1.2"/>',
            '  <bdep name="zlib" version="1.3" release="2.1" arch="noarch" project="SUSE:Maintenance:4444" '
            'repository="SUSE_SLFO_1.2"/>',
        ])

    def test_default_repository_is_containerfile(self):
        res = self.results('<r><result arch="aarch64"><status package="p" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command', return_value='<buildinfo/>') as run:
            edit.print_mi_build_info("u", "prj", self.MI, res)
        self.assertEqual(run.call_args.args[0][-2:], ["containerfile", "aarch64"])

    def test_arch_is_paired_with_its_own_result(self):
        res = self.results('<r><result arch="x86_64"><status package="a" code="succeeded"/></result>'
                           '<result arch="s390x"><status package="b" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command', return_value='<buildinfo/>') as run:
            edit.print_mi_build_info("u", "prj", self.MI, res)
        cmds = [c.args[0][-3:] for c in run.call_args_list]
        self.assertEqual(cmds, [["a", "containerfile", "x86_64"],
                                ["b", "containerfile", "s390x"]])

    def test_skips_non_succeeded_and_incomplete_entries(self):
        res = self.results('<r><result arch="x86_64">'
                           '<status package="a" code="failed"/><status package="b" code="building"/>'
                           '<status code="succeeded"/></result>'
                           '<result><status package="c" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command') as run:
            edit.print_mi_build_info("u", "prj", self.MI, res)
        run.assert_not_called()

    def test_skipped_entries_do_not_end_the_scan(self):
        res = self.results('<r><result arch="x86_64"><status package="a" code="failed"/>'
                           '<status code="succeeded"/><status package="b" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command', return_value='<buildinfo/>') as run:
            edit.print_mi_build_info("u", "prj", self.MI, res)
        self.assertEqual([c.args[0][5] for c in run.call_args_list], ["b"])

    def test_error_in_one_package_does_not_stop_the_others(self):
        res = self.results('<r><result arch="x86_64"><status package="a" code="succeeded"/>'
                           '<status package="b" code="succeeded"/></result></r>')
        out = io.StringIO()
        bdep = ('<buildinfo><bdep name="n" version="1" release="2" arch="x" project="%s" repository="r"/>'
                '</buildinfo>' % self.MI)
        with mock.patch.object(edit, 'run_osc_command', side_effect=["<broken", bdep]), \
                self.assertLogs(level="ERROR") as cm, contextlib.redirect_stdout(out):
            edit.print_mi_build_info("u", "prj", self.MI, res)
        self.assertIn("Failed to process buildinfo for a:", "\n".join(cm.output))
        self.assertEqual(out.getvalue().count("<bdep "), 1)

    def test_non_string_arguments_are_converted(self):
        res = self.results('<r><result arch="x86_64"><status package="a" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command', return_value='<buildinfo/>') as run:
            edit.print_mi_build_info(1, 2, self.MI, res, repository=3)
        self.assertEqual(run.call_args.args[0], ["osc", "-A", "1", "buildinfo", "2", "a", "3", "x86_64"])

    def test_sys_exit_from_osc_propagates(self):
        # a failing osc call exits the whole script (run_osc_command exits; it is not an Exception)
        res = self.results('<r><result arch="x86_64"><status package="a" code="succeeded"/></result></r>')
        with mock.patch.object(edit, 'run_osc_command', side_effect=SystemExit(1)):
            with self.assertRaises(SystemExit):
                edit.print_mi_build_info("u", "prj", self.MI, res)


class PrintRegistriesTest(unittest.TestCase):

    BASE = "http://download.suse.de/ibs/Devel:/Galaxy:/Containers:/MLM-5.2/containerfile/"

    def run_print(self, get):
        out = io.StringIO()
        with mock.patch('requests.get', side_effect=get) as g, contextlib.redirect_stdout(out):
            edit.print_registries("Devel:Galaxy:Containers:MLM-5.2")
        return g, out.getvalue()

    def test_prints_last_word_of_second_line_of_each_registry_file(self):
        files = {
            self.BASE: response(data('edit_bci_registry_index.html'), url=self.BASE),
            self.BASE + "server-image.x86_64-5.2.0-Build1.1.registry.txt":
                response("# header\nregistry.suse.de/suse/mlm/5.2/server:5.2.0-1.1  extra tag\n"),
            self.BASE + "proxy-image.x86_64-5.2.0-Build2.1.registry.txt":
                response("# header\n  registry.suse.de/suse/mlm/5.2/proxy:5.2.0-2.1\n"),
        }
        with self.assertNoLogs(level="WARNING"):
            g, out = self.run_print(lambda url: files[url])
        self.assertEqual(out.splitlines(), ["tag", "registry.suse.de/suse/mlm/5.2/proxy:5.2.0-2.1"])
        self.assertEqual([c.args[0] for c in g.call_args_list], list(files))

    def test_html_is_parsed_with_an_explicit_parser(self):
        # bs4 warns (GuessedAtParserWarning) when no parser name is given
        files = {self.BASE: response(data('edit_bci_registry_index.html')),
                 self.BASE + "head.registry.txt": response("h\nx\n")}
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            with mock.patch('requests.get', side_effect=lambda u: files.get(u, response("h\ny\n"))), \
                    contextlib.redirect_stdout(io.StringIO()):
                edit.print_registries("Devel:Galaxy:Containers:MLM-5.2")

    def test_registry_file_without_second_line_is_skipped_and_warns(self):
        index = '<a href="a.registry.txt">a</a>'
        files = {self.BASE: response(index), self.BASE + "a.registry.txt": response("only one line")}
        with self.assertLogs(level="WARNING") as cm:
            g, out = self.run_print(lambda url: files[url])
        self.assertEqual(out, "")
        self.assertIn("No *.registry.txt files found.", "\n".join(cm.output))

    def test_empty_second_line_is_skipped(self):
        files = {self.BASE: response('<a href="a.registry.txt">a</a>'),
                 self.BASE + "a.registry.txt": response("x\n\n")}
        with self.assertLogs(level="WARNING"):
            _, out = self.run_print(lambda url: files[url])
        self.assertEqual(out, "")

    def test_no_registry_links_warns(self):
        with self.assertLogs(level="WARNING") as cm:
            g, out = self.run_print(lambda url: response('<a href="x.packages">x</a><a>y</a><a href="">e</a>'))
        self.assertEqual(out, "")
        self.assertEqual(g.call_count, 1)
        self.assertIn("No *.registry.txt files found.", "\n".join(cm.output))

    def test_found_any_stays_true_after_a_skipped_file(self):
        files = {self.BASE: response('<a href="a.registry.txt">a</a><a href="b.registry.txt">b</a>'),
                 self.BASE + "a.registry.txt": response("h\nimg:1\n"),
                 self.BASE + "b.registry.txt": response("short")}
        with self.assertNoLogs(level="WARNING"):
            _, out = self.run_print(lambda url: files[url])
        self.assertEqual(out, "img:1\n")

    def test_http_error_on_index_exits_1(self):
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.run_print(lambda url: response("", 404, url))
        self.assertEqual(e.exception.code, 1)
        self.assertIn("Failed to access build results URL", "\n".join(cm.output))

    def test_http_error_on_registry_file_exits_1(self):
        files = {self.BASE: response('<a href="a.registry.txt">a</a>'),
                 self.BASE + "a.registry.txt": response("", 500)}
        with self.assertLogs(level="ERROR"), self.assertRaises(SystemExit) as e:
            self.run_print(lambda url: files[url])
        self.assertEqual(e.exception.code, 1)

    def test_connection_error_exits_1(self):
        def get(url):
            raise requests.exceptions.ConnectionError("no route")
        with self.assertLogs(level="ERROR") as cm, self.assertRaises(SystemExit) as e:
            self.run_print(get)
        self.assertEqual(e.exception.code, 1)
        self.assertIn("no route", "\n".join(cm.output))

    def test_other_exceptions_are_not_swallowed(self):
        def get(url):
            raise ValueError("bug")
        with self.assertRaises(ValueError):
            self.run_print(get)


class MainTest(unittest.TestCase):

    PROJECT = "Devel:Galaxy:Containers:MLM-5.2"
    MI = "SUSE:Maintenance:4444"

    def setUp(self):
        self.calls = []
        self.uploaded = []
        self.tmpnames = []
        self.responses = {}

    def fake_osc(self, command, input_data=None, timeout=None):
        self.calls.append(list(command))
        if "-F" in command:
            name = command[command.index("-F") + 1]
            self.tmpnames.append(name)
            with open(name, encoding='utf-8') as f:
                self.uploaded.append(f.read())
            return ""
        key = tuple(command[3:5])
        if key in self.responses:
            return self.responses[key]
        return ""

    def patched(self, **extra):
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(edit, 'run_osc_command', side_effect=self.fake_osc))
        for name, value in extra.items():
            stack.enter_context(mock.patch.object(edit, name, **value))
        return stack

    # --- argument parsing ---

    def test_container_project_is_required(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, _ = run_main([])
        self.assertEqual(code, 2)
        self.assertIn("--container-project", err.getvalue())

    def test_unknown_argument_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = run_main(["--container-project", "p", "--bogus"])
        self.assertEqual(code, 2)

    def test_non_integer_timeout_exits_2(self):
        with contextlib.redirect_stderr(io.StringIO()):
            code, _ = run_main(["--container-project", "p", "--timeout", "soon"])
        self.assertEqual(code, 2)

    def test_nothing_to_do_without_prefer_and_mi_project(self):
        with self.patched():
            code, out = run_main(["--container-project", self.PROJECT])
        self.assertIsNone(code)
        self.assertEqual(self.calls, [])

    def test_logging_goes_to_stderr_at_info_level(self):
        with self.patched(), mock.patch('logging.basicConfig') as cfg:
            run_main(["--container-project", self.PROJECT])
        cfg.assert_called_once_with(level=edit.logging.INFO, format='%(levelname)s: %(message)s',
                                    stream=sys.stderr)

    def test_help_text_describes_the_options(self):
        code, out = run_main(["--help"])
        self.assertEqual(code, 0)
        for text in ("--container-project", "--api-url", "--prefer", "--mi-project", "--timeout",
                     "--unresolvable-grace", "Automate editing OBS project metadata"):
            self.assertIn(text, out)

    # --- prjconf editing ---

    def test_prefer_replaces_existing_line_and_keeps_others(self):
        self.responses[("meta", "prjconf")] = (
            "%vendor SUSE\n  Prefer: container:suse-manager-server-image-old\nPrefer: other:thing\n")
        with self.patched():
            code, _ = run_main(["--container-project", self.PROJECT, "--api-url", "https://x",
                                "--prefer", "container:suse-manager-server-image-5.2"])
        self.assertIsNone(code)
        self.assertEqual(self.uploaded, [
            "%vendor SUSE\nPrefer: container:suse-manager-server-image-5.2\nPrefer: other:thing\n"])
        self.assertEqual(self.calls[0], ["osc", "-A", "https://x", "meta", "prjconf", self.PROJECT])
        self.assertEqual(self.calls[1][:6], ["osc", "-A", "https://x", "meta", "prjconf", self.PROJECT])
        self.assertEqual(self.calls[1][6], "-F")
        self.assertEqual(len(self.calls), 2)

    def test_prefer_is_appended_when_absent(self):
        self.responses[("meta", "prjconf")] = "%vendor SUSE\nPrefer: other:thing\n"
        with self.patched():
            run_main(["--container-project", self.PROJECT, "--prefer", "container:suse-manager-new"])
        self.assertEqual(self.uploaded, ["%vendor SUSE\nPrefer: other:thing\nPrefer: container:suse-manager-new\n"])

    def test_prefer_on_empty_prjconf(self):
        with self.patched():
            run_main(["--container-project", self.PROJECT, "--prefer", "x"])
        self.assertEqual(self.uploaded, ["Prefer: x\n"])
        self.assertEqual(self.calls[0][1:3], ["-A", "https://api.suse.de"])  # default api url

    def test_multiple_existing_prefer_lines_are_all_replaced_once_each(self):
        self.responses[("meta", "prjconf")] = "Prefer: container:suse-manager-a\nPrefer: container:suse-manager-b\n"
        with self.patched():
            run_main(["--container-project", self.PROJECT, "--prefer", "N"])
        self.assertEqual(self.uploaded, ["Prefer: N\nPrefer: N\n"])

    def test_prjconf_temp_file_is_removed(self):
        with self.patched():
            run_main(["--container-project", self.PROJECT, "--prefer", "x"])
        self.assertEqual(len(self.tmpnames), 1)
        self.assertFalse(os.path.exists(self.tmpnames[0]))

    def test_prjconf_upload_failure_exits_1(self):
        def osc(command, input_data=None, timeout=None):
            if "-F" in command:
                raise SystemExit(1)
            return ""
        with mock.patch.object(edit, 'run_osc_command', side_effect=osc):
            code, _ = run_main(["--container-project", self.PROJECT, "--prefer", "x"])
        self.assertEqual(code, 1)

    # --- project metadata editing ---

    def run_mi(self, project_meta=None, extra_args=(), **kw):
        project_meta = data('edit_bci_project_meta.xml') if project_meta is None else project_meta
        mi_meta = data('edit_bci_mi_meta.xml')
        seen = []

        def osc(command, input_data=None, timeout=None):
            self.calls.append(list(command))
            if "-F" in command:
                name = command[command.index("-F") + 1]
                self.tmpnames.append(name)
                with open(name, encoding='utf-8') as f:
                    self.uploaded.append(f.read())
                return ""
            if command[3:5] == ["meta", "prjconf"]:
                return self.responses.get(("meta", "prjconf"), "")
            if command[3:5] == ["meta", "prj"]:
                seen.append(command[5])
                return mi_meta if command[5] == self.MI else project_meta
            return ""

        wait = mock.Mock(return_value=ET.fromstring('<r/>'))
        patches = dict(wait_for_build_completion=wait, verify_metadata=mock.Mock(),
                       print_mi_build_info=mock.Mock(), print_registries=mock.Mock())
        patches.update(kw)
        with mock.patch.object(edit, 'run_osc_command', side_effect=osc), \
                mock.patch.multiple(edit, **patches):
            code, out = run_main(["--container-project", self.PROJECT, "--mi-project", self.MI,
                                  "--api-url", "https://x", *extra_args])
        return code, out, patches

    def test_metadata_is_rewritten_and_uploaded(self):
        code, _, _ = self.run_mi()
        self.assertIsNone(code)
        root = ET.fromstring(self.uploaded[0])
        container = root.find(".//repository[@name='containerfile']")
        paths = [(p.get('project'), p.get('repository')) for p in container.findall('path')]
        # old MI paths gone; new ones sit before the last remaining path
        self.assertEqual(paths, [
            ("SUSE:SLFO:1.2", "standard"),
            (self.MI, "SUSE_SLFO_1.2"), (self.MI, "SUSE_SLFO_Products_Bar"),
            ("SUSE:SLFO:Products:Foo", "standard")])
        # the other repository and the non path children are untouched
        self.assertEqual(root.find(".//repository[@name='other']/path").get('project'), "SUSE:Maintenance:3333")
        self.assertEqual(container.find('arch').text, "x86_64")
        self.assertEqual(root.find('title').text, "Containers")

    def test_command_order_and_arguments(self):
        code, _, p = self.run_mi(extra_args=["--timeout", "77", "--unresolvable-grace", "33"])
        upload = [c for c in self.calls if "-F" in c][0]
        self.assertEqual(upload[:6], ["osc", "-A", "https://x", "meta", "prj", self.PROJECT])
        self.assertEqual(self.calls[0], ["osc", "-A", "https://x", "meta", "prj", self.MI])
        self.assertEqual(self.calls[1], ["osc", "-A", "https://x", "meta", "prj", self.PROJECT])
        self.assertEqual(upload, self.calls[2][:6] + ["-F", self.tmpnames[0]])
        self.assertEqual(self.calls[3], ["osc", "-A", "https://x", "wipebinaries", "--all", self.PROJECT])
        self.assertEqual(len(self.calls), 4)
        p['verify_metadata'].assert_called_once_with("https://x", self.PROJECT, self.MI)
        p['wait_for_build_completion'].assert_called_once_with(
            "https://x", self.PROJECT, timeout=77, unresolvable_grace=33)
        p['print_mi_build_info'].assert_called_once_with(
            "https://x", self.PROJECT, self.MI, p['wait_for_build_completion'].return_value)
        p['print_registries'].assert_called_once_with(self.PROJECT)

    def test_default_timeouts(self):
        _, _, p = self.run_mi()
        p['wait_for_build_completion'].assert_called_once_with(
            "https://x", self.PROJECT, timeout=3600, unresolvable_grace=900)

    def test_metadata_temp_file_is_removed(self):
        self.run_mi()
        self.assertFalse(os.path.exists(self.tmpnames[0]))

    def test_without_remaining_paths_the_new_paths_go_first(self):
        meta = ('<project><repository name="containerfile"><path project="SUSE:Maintenance:1" repository="x"/>'
                '<arch>x86_64</arch></repository></project>')
        self.run_mi(project_meta=meta)
        container = ET.fromstring(self.uploaded[0]).find(".//repository[@name='containerfile']")
        self.assertEqual([c.tag for c in container], ["path", "path", "arch"])
        self.assertEqual([p.get('project') for p in container.findall('path')], [self.MI, self.MI])

    def test_only_maintenance_with_digits_are_replaced(self):
        meta = ('<project><repository name="containerfile">'
                '<path project="SUSE:Maintenance:12" repository="x"/>'
                '<path project="SUSE:Maintenance:abc" repository="x"/>'
                '<path repository="x"/>'
                '<path project="SUSE:SLFO:1.2" repository="x"/></repository></project>')
        self.run_mi(project_meta=meta)
        container = ET.fromstring(self.uploaded[0]).find(".//repository[@name='containerfile']")
        self.assertEqual([p.get('project') for p in container.findall('path')],
                         ["SUSE:Maintenance:abc", None, self.MI, self.MI, "SUSE:SLFO:1.2"])

    def test_missing_containerfile_repository_exits_1(self):
        with self.assertLogs(level="ERROR") as cm:
            code, _, p = self.run_mi(project_meta='<project><repository name="other"/></project>')
        self.assertEqual(code, 1)
        self.assertIn("Error:", "\n".join(cm.output))
        p['verify_metadata'].assert_not_called()
        self.assertEqual(self.uploaded, [])

    def test_invalid_project_metadata_exits_1(self):
        with self.assertLogs(level="ERROR"):
            code, _, _ = self.run_mi(project_meta="<broken")
        self.assertEqual(code, 1)

    def test_exception_in_later_step_exits_1(self):
        with self.assertLogs(level="ERROR") as cm:
            code, _, p = self.run_mi(print_registries=mock.Mock(side_effect=RuntimeError("late")))
        self.assertEqual(code, 1)
        self.assertIn("Error: late", "\n".join(cm.output))

    def test_verification_failure_stops_before_wipe(self):
        code, _, p = self.run_mi(verify_metadata=mock.Mock(side_effect=SystemExit(1)))
        self.assertEqual(code, 1)
        self.assertFalse([c for c in self.calls if "wipebinaries" in c])
        p['wait_for_build_completion'].assert_not_called()

    def test_wait_failure_skips_the_reports(self):
        _, _, p = self.run_mi(wait_for_build_completion=mock.Mock(side_effect=SystemExit(2)))
        p['print_mi_build_info'].assert_not_called()
        p['print_registries'].assert_not_called()

    def test_prefer_and_mi_project_together(self):
        self.responses[("meta", "prjconf")] = "A\n"
        self.run_mi(extra_args=["--prefer", "P"])
        self.assertEqual(self.uploaded[0], "A\nPrefer: P\n")
        self.assertTrue(self.uploaded[1].startswith("<project"))


class MainEndToEndTest(unittest.TestCase):
    """main() with only subprocess.run and requests.get mocked."""

    def test_full_flow(self):
        project = "Devel:Galaxy:Containers:MLM-5.2"
        mi = "SUSE:Maintenance:4444"
        ok_results = ('<r><result arch="x86_64"><status package="server-image" code="succeeded"/></result></r>')
        calls = []

        def run(command, **kw):
            calls.append(command)
            sub = command[3]
            if sub == "meta" and command[4] == "prj" and "-F" not in command:
                if command[5] == mi:
                    return mock.Mock(stdout=data('edit_bci_mi_meta.xml'))
                return mock.Mock(stdout=self.current_meta)
            if sub == "meta" and "-F" in command:
                with open(command[command.index("-F") + 1], encoding='utf-8') as f:
                    self.current_meta = f.read()
                return mock.Mock(stdout="")
            if sub == "results":
                return mock.Mock(stdout=ok_results)
            if sub == "buildinfo":
                return mock.Mock(stdout=data('edit_bci_buildinfo.xml'))
            return mock.Mock(stdout="")

        base = "http://download.suse.de/ibs/Devel:/Galaxy:/Containers:/MLM-5.2/containerfile/"
        files = {base: response(data('edit_bci_registry_index.html')),
                 base + "server-image.x86_64-5.2.0-Build1.1.registry.txt": response("h\nreg/server:5.2\n"),
                 base + "proxy-image.x86_64-5.2.0-Build2.1.registry.txt": response("h\nreg/proxy:5.2\n")}
        self.current_meta = data('edit_bci_project_meta.xml')
        wait = functools.partial(edit.wait_for_build_completion, sleep=lambda s: None)
        with mock.patch('subprocess.run', side_effect=run), \
                mock.patch.object(edit, 'wait_for_build_completion', wait), \
                mock.patch('requests.get', side_effect=lambda url: files[url]):
            code, out = run_main(["--container-project", project, "--mi-project", mi])
        self.assertIsNone(code)
        lines = out.splitlines()
        self.assertEqual(sum('<bdep ' in l for l in lines), 2)
        self.assertEqual(lines[-2:], ["reg/server:5.2", "reg/proxy:5.2"])
        self.assertTrue(any(c[3] == "wipebinaries" for c in calls))


if __name__ == "__main__":
    unittest.main()
