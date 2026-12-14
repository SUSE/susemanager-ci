"""bv-prepare through the whole job script: Jira and IBS are faked over HTTP, the script runs as a subprocess.

Observed: exit status (0 green, 10 blocked, 1 broken), the Repository set files and gate.json.
"""
import fnmatch
import gzip
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SCRIPT = Path(__file__).resolve().parent.parent / "json_generator" / "bv_prepare.py"
EXIT_GREEN, EXIT_BLOCKED, EXIT_BROKEN = 0, 10, 1

SUMMARY_51 = "SUSE Multi-Linux Manager 5.1 - 5.1.6 MU"
SUMMARY_52 = "SUSE Multi-Linux Manager 5.2 - 5.2.2"
DESCRIPTION_51 = """h2. *List of repositories and Status for the extensions*
|SLE 15-SP7|updated extensions|READY|SUSE:Maintenance:46932| |
|SL Micro 6.1|SLFO|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:9672| |
|SL Micro 6.1|released|READY|SLFO:Products:MultiLinuxManagerTools:SL-Micro-6:ToTest| |
h2. Other classic salt packages
|SLE 15-SP7|salt|READY|SUSE:Maintenance:99999|
|SL Micro 6.1|salt|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:7777| |
"""
DESCRIPTION_52 = """h2. *List of repositories and Status for the extensions*
|SLE 15-SP7|updated extensions|READY|SUSE:Maintenance:47000| |
|SL Micro 6.1|SLFO|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:9800| |
"""


class FakeServer(ThreadingHTTPServer):
    """Jira (/rest/api/2/issue/KEY) and IBS (any other path) on one port."""

    def __init__(self, tickets, published, flip=None, rpms=None):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.tickets, self.published, self.flip = tickets, published, flip
        self.rpms = rpms or {}  # repo path fragment -> [(package name, build time as epoch seconds)]
        self.hits = {}
        self.zst = False  # serve primary.xml.zst (the body is plain XML, the test's fake zstd command is cat)
        self.href = None  # the file that repomd.xml names as the primary metadata (a .gz one is served compressed)
        self.errors = {}  # path fragment -> HTTP status to answer instead (0: close the connection without an answer)
        self.lock = threading.Lock()
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def reply(self, code, body=b""):
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path, srv = self.path.split("?")[0], self.server
            if path.startswith("/rest/api/2/issue/"):
                ticket = srv.tickets.get(path.rsplit("/", 1)[1])
                if ticket is None:
                    return self.reply(404)
                return self.reply(200, json.dumps(ticket).encode())
            for fragment, code in srv.errors.items():
                if fragment in path:
                    if code == 0:
                        return self.connection.close()
                    return self.reply(code)
            for fragment, packages in srv.rpms.items():
                if fragment in path and srv.href and path.endswith("/repodata/repomd.xml"):
                    return self.reply(200, REPOMD.replace("primary.xml", srv.href).encode())
                if fragment in path and srv.href and path.endswith("/repodata/" + srv.href):
                    body = primary_xml(packages).encode()
                    return self.reply(200, gzip.compress(body) if srv.href.endswith(".gz") else body)
                if fragment in path and path.endswith("/repodata/repomd.xml"):
                    return self.reply(200, (REPOMD.replace("primary.xml", "primary.xml.zst") if srv.zst else REPOMD).encode())
                if fragment in path and path.endswith("/repodata/primary.xml.zst"):
                    return self.reply(200, primary_xml(packages).encode())
                if fragment in path and path.endswith("/Packages"):
                    return self.reply(200, "".join(f"Package: {n}\nVersion: 1\n\n" for n, *_ in packages).encode())
                if fragment in path and path.endswith("/repodata/primary.xml"):
                    return self.reply(200, primary_xml(packages).encode())
            with srv.lock:
                srv.hits[path] = srv.hits.get(path, 0) + 1
                nth = srv.hits[path]
            if srv.flip:  # (path fragment answering only on the 1st hit, one answering only after)
                first_only, later_only = srv.flip
                if first_only in path:
                    return self.reply(200 if nth == 1 else 404)
                if later_only in path:
                    return self.reply(404 if nth == 1 else 200)
            if any(fragment in path for fragment in srv.published):
                return self.reply(200)
            self.reply(404)


REPOMD = ('<repomd xmlns="http://linux.duke.edu/metadata/repo"><data type="primary">'
          '<location href="repodata/primary.xml"/></data></repomd>')


def primary_xml(packages):
    rows = "".join(f'<package type="rpm"><name>{n}</name><arch>{(a[0] if a else "x86_64")}</arch><time file="1" build="{t}"/></package>'
                   for n, t, *a in packages)
    return f'<metadata xmlns="http://linux.duke.edu/metadata/common">{rows}</metadata>'


def epoch(day):
    return int(datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=timezone.utc).timestamp())


def jira_issue(key, summary, description, duedate="2026-12-10"):
    return {"key": key, "fields": {"summary": summary, "description": description, "duedate": duedate,
                                   "status": {"name": "In Progress"}}}


class BvPrepareCase(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.out = Path(self.tmp.name) / "out"
        self.expected_dir = Path(self.tmp.name) / "expected"
        self.expected_dir.mkdir()
        for release in ("5.1", "5.2"):
            (self.expected_dir / f"{release}.json").write_text('{"packages": {}}')

    def run_job(self, server, *args, jira_url=None, path=None, ibs_url=None):
        env = {**os.environ, "JIRA_URL": jira_url or server.url, "JIRA_API_TOKEN": "t",
              "IBS_URL_PREFIX": f"{ibs_url or server.url}/ibs/SUSE:"}
        if path is not None:
            env["PATH"] = path
        default = [] if "--expected-dir" in args else ["--expected-dir", str(self.expected_dir)]
        return subprocess.run([sys.executable, str(SCRIPT), *args, *default, "--outdir", str(self.out)],
                              cwd=self.tmp.name, env=env, capture_output=True, text=True, timeout=300)

    def serve(self, tickets, published, flip=None, rpms=None):
        server = FakeServer({t["key"]: t for t in tickets}, published, flip, rpms)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return server

    def expected(self, packages, **extra):
        """Writes the expected-package file of 5.1 and returns the args that point the job at it."""
        (self.expected_dir / "5.1.json").write_text(json.dumps({"packages": packages, **extra}))
        return ["--expected-dir", str(self.expected_dir)]

    def gate(self):
        return json.loads((self.out / "gate.json").read_text())


class TestBvPrepare(BvPrepareCase):

    def test_valid_ticket_writes_repository_set_and_green_gate(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"])
        result = self.run_job(server, "--jira", "MSQA-1061", "--recency-days", "21", "--releases", "5.1")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        repo_set = json.loads((self.out / "hub-5.1-custom_repositories.json").read_text())
        self.assertIn("server_non_transactional", repo_set)
        self.assertIn("server_transactional", repo_set)
        self.assertIn("46932", repo_set["sles15sp7_minion"])
        gate = self.gate()
        self.assertEqual(gate["status"], "green")
        self.assertEqual(gate["due_dates"], {"5.1": "2026-12-10"})
        self.assertEqual(gate["recency_days"], 21)
        self.assertEqual(gate["tickets"][0]["mi_ids"], ["46932"])
        self.assertEqual(gate["tickets"][0]["slfo_prs"], ["9672"])

    def test_gate_carries_the_registry_of_the_containers_mi(self):
        row = "|SLE 15-SP7 and SL Micro 6.1|containers|READY|SUSE:Maintenance:46932|x|\n"
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51.replace("h2. Other classic", row + "h2. Other classic"))],
                            ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"])
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1").returncode, EXIT_GREEN)
        self.assertEqual(self.gate()["container_registry"], {"5.1": "registry.suse.de/suse/maintenance/46932/suse_sle-15-sp7_update_products_multilinuxmanager51_update_containerfile"})
        self.assertEqual(json.loads((self.out / "gate-5.1.json").read_text())["container_registry"], self.gate()["container_registry"])

    def test_each_version_gets_the_registry_of_its_own_containers_mi(self):
        row = lambda mi: f"|SLE 15-SP7 and SL Micro|containers|READY|SUSE:Maintenance:{mi}|x|\n"
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51.replace("h2. Other classic", row(46932) + "h2. Other classic")),
                             jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52 + row(47000))],
                            ["/Maintenance:/46932/", "/Maintenance:/47000/", "PullRequest:/9672:/SLES", "PullRequest:/9800:/SLES"])
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        r51 = "registry.suse.de/suse/maintenance/46932/suse_sle-15-sp7_update_products_multilinuxmanager51_update_containerfile"
        r52 = "registry.suse.de/suse/maintenance/47000/suse_sle-15-sp7_update_products_multilinuxmanager52_update_containerfile"
        self.assertEqual(self.gate()["container_registry"], {"5.1": r51, "5.2": r52})
        for release, registry in (("5.1", r51), ("5.2", r52)):  # PER_RELEASE: a version's gate file holds its own entry only
            self.assertEqual(json.loads((self.out / f"gate-{release}.json").read_text())["container_registry"], {release: registry})

    def test_gate_warns_when_the_ticket_has_no_containers_mi(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"])
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1").returncode, EXIT_GREEN)
        self.assertEqual(self.gate()["container_registry"], {})
        self.assertTrue(any("no containers MI" in w for w in self.gate()["warnings"]))

    def test_other_classic_salt_packages_section_is_ignored(self):
        published = ["/Maintenance:/46932/", "/Maintenance:/99999/", "PullRequest:/9672:/SLES", "PullRequest:/7777:/SLES"]
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], published)
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061").returncode, EXIT_GREEN)
        text = (self.out / "hub-5.1-custom_repositories.json").read_text()
        self.assertNotIn("99999", text)
        self.assertNotIn("7777", text)

    def test_mi_without_any_repository_blocks(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], ["PullRequest:/9672:/SLES"])
        result = self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1")
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["status"], "blocked")
        self.assertEqual(self.gate()["missing"], {"5.1": ["46932"]})

    def test_shared_key_differing_between_sles_and_micro_blocks(self):
        # the fake IBS answers the two runs differently: sles sees only the Systems-Management repo, micro only the tools one
        flip = ("SLE-Module-Systems-Management_15-SP4_x86_64", "MultiLinuxManagerTools_SLE-15_x86_64")
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)],
                            ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"], flip)
        result = self.run_job(server, "--jira", "MSQA-1061")
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertIn("sles15sp4_minion", self.gate()["merge_warnings"]["5.1"])
        self.assertTrue((self.out / "hub-5.1-custom_repositories.json").exists())

    def test_two_tickets_give_one_repository_set_per_version_and_one_gate(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51),
                             jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52)],
                            ["/Maintenance:/46932/", "/Maintenance:/47000/", "PullRequest:/9672:/SLES", "PullRequest:/9800:/SLES"])
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        self.assertEqual(sorted(p.name for p in self.out.glob("*.json")),
                         ["gate-5.1.json", "gate-5.2.json", "gate.json", "hub-5.1-custom_repositories.json",
                          "hub-5.2-custom_repositories.json"])
        self.assertIn("47000", json.loads((self.out / "hub-5.2-custom_repositories.json").read_text())["sles15sp7_minion"])
        self.assertEqual([t["release"] for t in self.gate()["tickets"]], ["5.1", "5.2"])


DESCRIPTION_52_PACKAGES_PR = DESCRIPTION_52 + """|SL Micro 6.2|updated extensions|READY|[SUSE:SLFO:Products:Multi-Linux-Manager:5.2:Packages:PullRequest:68:SL-Micro|https://build.suse.de/project/show/SUSE:SLFO:Products:Multi-Linux-Manager:5.2:Packages:PullRequest:68:SL-Micro]| |
"""


class TestTwoTicketsRouting(BvPrepareCase):
    """Client tools are shared: each version gets the client tools of both tickets plus the server MUs of its own ticket."""
    TICKETS = [jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51),
               jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52_PACKAGES_PR)]
    PUBLISHED = ["/Maintenance:/46932/", "/Maintenance:/47000/", "PullRequest:/9672:/SLES", "PullRequest:/9800:/SLES",
                 "5.2:/Packages:/PullRequest:/68:/SL-Micro/product/repo/"]

    @staticmethod
    def keys(path):
        return {k for repos in json.loads(path.read_text()).values() for k in repos}

    def test_client_tools_prs_of_both_tickets_reach_both_sets_but_the_packages_pr_stays_with_its_release(self):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        keys_51 = self.keys(self.out / "hub-5.1-custom_repositories.json")
        self.assertTrue(any(k.startswith("slfo_pr_9800_") for k in keys_51), "5.2 client tools PR missing on 5.1")
        self.assertFalse(any(k.startswith("slfo_pr_68_") for k in keys_51), "5.2 Packages PR leaked into 5.1")
        keys_52 = self.keys(self.out / "hub-5.2-custom_repositories.json")
        self.assertTrue(any(k.startswith("slfo_pr_68_") for k in keys_52))
        self.assertTrue(any(k.startswith("slfo_pr_9672_") for k in keys_52), "client tools PR of the 5.1 ticket missing on 5.2")

    def test_pull_requests_gone_from_ibs_block_that_version_as_released_and_the_other_version_still_runs(self):
        # the 5.2 Packages PR (68) is gone: 5.2 is blocked with a clear reason, 5.1 does not need it and is still checked
        server = self.serve(self.TICKETS, self.PUBLISHED[:-1])
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        gate = self.gate()
        self.assertEqual(gate["status"], "blocked")
        self.assertTrue(any(b.startswith("5.2:") and "released" in b and "PullRequest 68 is gone" in b for b in gate["blockers"]), gate["blockers"])
        self.assertTrue((self.out / "hub-5.1-custom_repositories.json").exists())
        self.assertFalse((self.out / "hub-5.2-custom_repositories.json").exists())
        self.assertEqual(json.loads((self.out / "gate-5.1.json").read_text())["status"], "green")
        self.assertEqual(json.loads((self.out / "gate-5.2.json").read_text())["status"], "blocked")

    def test_releases_argument_builds_only_the_selected_versions(self):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062", "--releases", "5.2")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        self.assertEqual(sorted(p.name for p in self.out.glob("hub-*.json")), ["hub-5.2-custom_repositories.json"])
        self.assertEqual(list(self.gate()["due_dates"]), ["5.2"])

    def test_release_without_a_plan_is_rejected(self):
        no_pr = DESCRIPTION_51.replace("|SL Micro 6.1|SLFO|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:9672| |\n", "")
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, no_pr)], self.PUBLISHED)
        result = self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.2")
        self.assertEqual(result.returncode, EXIT_BROKEN)
        self.assertIn("5.2", self.gate()["error"])

    def test_one_gate_and_one_report_per_version(self):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        for release in ("5.1", "5.2"):
            part = json.loads((self.out / f"gate-{release}.json").read_text())
            self.assertEqual(list(part["due_dates"]), [release])
            self.assertEqual(part["status"], "green")
            self.assertIn(f"id='rel-{release}'", (self.out / f"report-{release}.html").read_text())
        self.assertNotIn("id='rel-5.2'", (self.out / "report-5.1.html").read_text())

    def test_a_blocked_version_does_not_block_the_other_one_in_its_own_gate(self):
        (self.expected_dir / "5.1.json").write_text('{"packages": {"nope": {}}}')
        server = self.serve(self.TICKETS, self.PUBLISHED)
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062").returncode, EXIT_BLOCKED)
        self.assertEqual(json.loads((self.out / "gate-5.1.json").read_text())["status"], "blocked")
        self.assertEqual(json.loads((self.out / "gate-5.2.json").read_text())["status"], "green")


EL9 = "/Maintenance:/46932/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/"
PUBLISHED = ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"]

class TestPackageGate(BvPrepareCase):
    """Due date of the fake ticket is 2026-12-10, recency_days 21: a build older than 2026-11-19 is stale."""

    def gate_run(self, rpms, packages, *extra, tickets=None, **extra_file):
        server = self.serve(tickets or [jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED, rpms=rpms)
        only = [] if len(tickets or []) > 1 else ["--releases", "5.1"]  # the PR of the fixture ticket is client tools, so 5.2 has a plan too
        return self.run_job(server, "--jira", "MSQA-1061", *extra, *only, *self.expected(packages, **extra_file))

    def test_rpm_of_another_architecture_does_not_satisfy_the_gate(self):
        result = self.gate_run({EL9: [("mgrctl", epoch("2026-12-01"), "aarch64")]}, {"mgrctl": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["missing_packages"]["5.1"]["rhel9_minion"], ["mgrctl"])

    def test_noarch_rpm_satisfies_the_gate(self):
        result = self.gate_run({EL9: [("mgrctl", epoch("2026-12-01"), "noarch")]}, {"mgrctl": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_expected_package_present_and_fresh_is_green(self):
        result = self.gate_run({EL9: [("venv-salt-minion", epoch("2026-12-01"))]},
                               {"venv-salt-minion": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        self.assertEqual(self.gate()["missing_packages"], {"5.1": {}})

    def test_missing_expected_package_blocks_and_is_listed_per_component(self):
        result = self.gate_run({EL9: [("spacecmd", epoch("2026-12-01"))]},
                               {"venv-salt-minion": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["status"], "blocked")
        self.assertEqual(self.gate()["missing_packages"], {"5.1": {"rhel9_minion": ["venv-salt-minion"]}})

    def zstd_run(self, with_command):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED,
                            rpms={EL9: [("venv-salt-minion", epoch("2026-12-01"))]})
        server.zst = True
        bin_dir = Path(self.tmp.name) / "bin"
        bin_dir.mkdir()
        if with_command:  # a zstd that "decodes" by copying: the fake server sends plain XML
            (bin_dir / "zstd").write_text("#!/bin/sh\nexec /bin/cat\n")
            (bin_dir / "zstd").chmod(0o755)
        return self.run_job(server, "--jira", "MSQA-1061", *self.expected({"venv-salt-minion": {"only": ["rhel9_minion"]}}),
                            path=str(bin_dir))

    def test_zst_primary_metadata_is_decoded_with_the_zstd_command(self):
        result = self.zstd_run(with_command=True)
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_zst_primary_metadata_without_zstd_command_is_broken_and_says_why(self):
        result = self.zstd_run(with_command=False)
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertIn("zstd", self.gate()["error"])

    def metadata_run(self, href=None, errors=None, zst=False, zstd=None):
        """A run whose package metadata is served as `href`, or answered with `errors` (see FakeServer); `zst` serves the
        .zst file, `zstd` is the script of a fake zstd command."""
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED,
                            rpms={EL9: [("venv-salt-minion", epoch("2026-12-01"))]})
        server.href, server.errors, server.zst = href, errors or {}, zst
        bin_dir = Path(self.tmp.name) / "bin"
        bin_dir.mkdir()
        if zstd:
            (bin_dir / "zstd").write_text(zstd)
            (bin_dir / "zstd").chmod(0o755)
        return self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1",
                            *self.expected({"venv-salt-minion": {"only": ["rhel9_minion"]}}),
                            path=f"{bin_dir}:{os.environ['PATH']}")

    def test_gz_primary_metadata_is_decoded(self):
        result = self.metadata_run(href="primary.xml.gz")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_an_unknown_metadata_format_is_broken_and_names_the_file(self):
        result = self.metadata_run(href="primary.sqlite")
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertIn("unsupported primary metadata format repodata/primary.sqlite in http://127.0.0.1:", self.gate()["error"])

    def test_metadata_that_ibs_does_not_have_leaves_the_package_missing(self):
        result = self.metadata_run(errors={"/repodata/primary.xml": 404})
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["missing_packages"], {"5.1": {"rhel9_minion": ["venv-salt-minion"]}})

    def test_an_ibs_error_is_broken_and_says_the_status_and_the_url(self):
        result = self.metadata_run(errors={"/repodata/primary.xml": 500})
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertRegex(self.gate()["error"], r"IBS answered HTTP 500 for http://127\.0\.0\.1:\d+/.*primary\.xml")

    def test_an_ibs_that_cannot_be_reached_is_broken_and_asks_for_a_rerun(self):
        # Port 1: a program without privileges cannot bind it, so nothing listens there and the connection is refused at once.
        # (A free port found by binding and closing a socket can be taken by another process before the job uses it, and a port
        # that is bound but does not listen makes the connection hang instead of being refused.)
        port = 1
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        result = self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1", ibs_url=f"http://127.0.0.1:{port}")
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertIn("repository checks never completed", self.gate()["error"])
        self.assertIn("Re-run once IBS is reachable", self.gate()["error"])
        self.assertFalse((self.out / "hub-5.1-custom_repositories.json").exists())  # no half-written repository set

    def test_a_zstd_that_cannot_decode_is_broken_and_says_what_it_printed(self):
        result = self.metadata_run(zst=True, zstd="#!/bin/sh\necho 'not a zstd file' >&2\nexit 1\n")
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertIn("zstd could not decode the metadata", self.gate()["error"])
        self.assertIn("not a zstd file", self.gate()["error"])

    def test_help_prints_the_usage_and_is_not_a_broken_run(self):
        server = self.serve([], [])
        result = self.run_job(server, "--help")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        self.assertIn("usage:", result.stdout)
        self.assertFalse((self.out / "gate.json").exists())

    def test_package_name_must_match_exactly(self):
        result = self.gate_run({EL9: [("venv-salt-minion-lang", epoch("2026-12-01"))]},
                               {"venv-salt-minion": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED)

    def test_stale_package_blocks_and_is_listed_per_component(self):
        result = self.gate_run({EL9: [("venv-salt-minion", epoch("2026-11-01"))]},
                               {"venv-salt-minion": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        stale = self.gate()["stale_packages"]["5.1"]["rhel9_minion"]
        self.assertEqual([s["package"] for s in stale], ["venv-salt-minion"])

    def test_recency_days_is_configurable(self):
        rpms = {EL9: [("venv-salt-minion", epoch("2026-11-01"))]}
        packages = {"venv-salt-minion": {"only": ["rhel9_minion"]}}
        self.assertEqual(self.gate_run(rpms, packages, "--recency-days", "60").returncode, EXIT_GREEN)

    def test_newest_build_counts_not_the_oldest(self):
        rpms = {EL9: [("venv-salt-minion", epoch("2026-01-01")), ("venv-salt-minion", epoch("2026-12-01"))]}
        result = self.gate_run(rpms, {"venv-salt-minion": {"only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_only_and_except_select_client_targets(self):
        rpms = {EL9: [("mgrctl", epoch("2026-12-01"))]}
        # rhel8 has no repo content, so it would be missing if the except did not exclude it
        packages = {"mgrctl": {"only": ["rhel9_minion", "rhel8_minion"], "except": ["rhel8_*"]}}
        result = self.gate_run(rpms, packages)
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_required_package_is_checked_on_every_target_it_applies_to(self):
        result = self.gate_run({EL9: [("mgrctl", epoch("2026-12-01"))]}, {"mgrctl": {"only": ["rhel*_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED)
        missing = self.gate()["missing_packages"]["5.1"]
        self.assertIn("rhel8_minion", missing)
        self.assertNotIn("rhel9_minion", missing)

    def test_watched_package_is_ignored_when_no_mi_ships_it(self):
        result = self.gate_run({EL9: [("mgrctl", epoch("2026-12-01"))]},
                               {"golang-github-prometheus": {"tier": "watched", "only": ["rhel9_minion"]}})
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)

    def test_watched_package_is_checked_when_an_mi_ships_it(self):
        rpms = {EL9: [("golang-github-prometheus", epoch("2026-12-01"))]}
        result = self.gate_run(rpms, {"golang-github-prometheus": {"tier": "watched", "only": ["rhel*_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED)
        self.assertIn("rhel8_minion", self.gate()["missing_packages"]["5.1"])

    def deb_run(self, names):
        debian = "/Maintenance:/46932/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/"
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED, rpms={debian: [(n, 0) for n in names]})
        packages = {"venv-salt-minion": {"only": ["debian13_minion"], "deb": "venv-salt-minion-deb"}}
        return self.run_job(server, "--jira", "MSQA-1061", *self.expected(packages))

    def test_deb_alias_names_the_package_on_debian_targets(self):
        self.assertEqual(self.deb_run(["venv-salt-minion-deb"]).returncode, EXIT_GREEN)

    def test_deb_target_without_the_alias_is_missing(self):
        self.assertEqual(self.deb_run(["venv-salt-minion"]).returncode, EXIT_BLOCKED)
        self.assertEqual(self.gate()["missing_packages"]["5.1"], {"debian13_minion": ["venv-salt-minion"]})

    def test_no_expected_file_blocks_with_a_reason(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        (self.expected_dir / "5.1.json").unlink()
        result = self.run_job(server, "--jira", "MSQA-1061")
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["status"], "blocked")
        self.assertTrue(any("5.1" in b and "no expected-package file" in b for b in self.gate()["blockers"]))

    def test_client_target_without_any_repository_is_missing(self):
        # rhel8_minion is a client target of the node tables but the fake IBS publishes nothing for it
        result = self.gate_run({EL9: [("mgrctl", epoch("2026-12-01"))]}, {"mgrctl": {"only": ["rhel8_minion"]}})
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        self.assertEqual(self.gate()["missing_packages"]["5.1"], {"rhel8_minion": ["mgrctl"]})

    def test_due_date_and_cutoff_are_per_release(self):
        # 5.1 due 2026-12-10 (build of 2026-11-25 is fresh), 5.2 due 2026-12-01 (cutoff 2026-11-10: same build is fresh);
        # a 5.2 build of 2026-11-15 is stale only against the 5.1 cutoff 2026-11-19
        tickets = [jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51, duedate="2026-12-10"),
                   jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52, duedate="2026-12-01")]
        server = self.serve(tickets, PUBLISHED + ["/Maintenance:/47000/", "PullRequest:/9800:/SLES"],
                            rpms={EL9: [("venv-salt-minion", epoch("2026-11-15"))],
                                  "/Maintenance:/47000/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64/": [("venv-salt-minion", epoch("2026-11-15"))]})
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {"venv-salt-minion": {"only": ["rhel9_minion"]}}}))
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062",
                     *self.expected({"venv-salt-minion": {"only": ["rhel9_minion"]}}))
        gate = self.gate()
        self.assertEqual(gate["due_dates"], {"5.1": "2026-12-10", "5.2": "2026-12-01"})
        self.assertTrue(gate["stale_packages"]["5.1"])
        self.assertEqual(gate["stale_packages"]["5.2"], {})

    def test_deb_staleness_is_declared_not_checked(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        self.run_job(server, "--jira", "MSQA-1061")
        self.assertTrue(any("deb staleness not checked" in w for w in self.gate()["warnings"]))

    NOT_READY = DESCRIPTION_51.replace(
        "h2. Other", "|SLE 15-SP7|monitoring|NOT READY|SUSE:Maintenance:46932| |\nh2. Other")

    def test_not_ready_row_blocks(self):
        result = self.gate_run({}, {}, tickets=[jira_issue("MSQA-1061", SUMMARY_51, self.NOT_READY)])
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        rows = self.gate()["not_ready_rows"]["5.1"]
        self.assertEqual(len(rows), 1)
        self.assertIn("monitoring", rows[0])

    def test_not_ready_row_on_the_non_blocking_list_only_warns(self):
        result = self.gate_run({}, {}, tickets=[jira_issue("MSQA-1061", SUMMARY_51, self.NOT_READY)],
                               non_blocking=["monitoring"])
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        self.assertEqual(self.gate()["not_ready_rows"], {"5.1": []})
        self.assertTrue(any("NOT READY" in w and "monitoring" in w for w in self.gate()["warnings"]))

    def test_empty_non_blocking_entry_does_not_whitelist_everything(self):
        result = self.gate_run({}, {}, tickets=[jira_issue("MSQA-1061", SUMMARY_51, self.NOT_READY)], non_blocking=["", "  "])
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)

    def test_non_blocking_list_of_another_release_does_not_apply(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, self.NOT_READY)], PUBLISHED)
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {}, "non_blocking": ["monitoring"]}))
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061").returncode, EXIT_BLOCKED)

    def test_not_ready_row_in_the_ignored_salt_section_is_ignored(self):
        description = DESCRIPTION_51 + "|SLE 15-SP7|salt|NOT READY|SUSE:Maintenance:99999|\n"
        result = self.gate_run({}, {}, tickets=[jira_issue("MSQA-1061", SUMMARY_51, description)])
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)


class TestReport(BvPrepareCase):
    """report.html is the page the Jenkins job publishes on the build."""

    def report(self):
        return (self.out / "report.html").read_text()

    def test_report_shows_mis_prs_repository_set_and_gate(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51),
                             jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52)], PUBLISHED + ["/Maintenance:/47000/", "PullRequest:/9800:/SLES"])
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062",
                              *self.expected({"venv-salt-minion": {"only": ["rhel9_minion"]}}))
        self.assertEqual(result.returncode, EXIT_BLOCKED, result.stdout + result.stderr)
        page = self.report()
        for text in ("MSQA-1061", "MSQA-1062", "46932", "47000", "9672", "9800", "2026-12-10", "rhel9_minion",
                     "/Maintenance:/46932/SUSE_Updates_MultiLinuxManagerTools_EL-9_x86_64", "blocked", "venv-salt-minion"):
            self.assertIn(text, page)

    def test_report_escapes_jira_text(self):
        description = DESCRIPTION_51.replace(
            "h2. Other", "|SLE 15-SP7|<script>alert(1)</script>|NOT READY|SUSE:Maintenance:46932| |\nh2. Other")
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, description)], PUBLISHED)
        self.run_job(server, "--jira", "MSQA-1061")
        self.assertNotIn("<script>", self.report())
        self.assertIn("&lt;script&gt;", self.report())

    def test_report_exists_when_the_run_is_broken(self):
        server = self.serve([], [])
        self.run_job(server, "--jira", "MSQA-1")
        self.assertIn("broken", self.report())


class TestReleaseSection(unittest.TestCase):
    def test_mi_badges_count_repositories_and_no_mi_is_said(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        gate = {"status": "green", "due_dates": {"5.1": None, "5.2": None}, "recency_days": "21", "tickets": [], "blockers": [], "warnings": [],
                "missing": {"5.1": [], "5.2": []}, "merge_warnings": {"5.1": [], "5.2": []}, "missing_packages": {"5.1": {}, "5.2": {}},
                "stale_packages": {"5.1": {}, "5.2": {}}, "not_ready_rows": {"5.1": [], "5.2": []},
                "mis": {"5.1": [{"mi": "48325", "ticket": "MSQA-1064", "shared": False}], "5.2": []}}
        sets = {"5.1": {"server": {"48325": "http://x/a", "48325_1": "http://x/b", "other": "http://x/c"}}}
        page = bv_prepare.render_report(gate, sets)
        self.assertIn("<span class='pill p-grn'>48325</span> <span class='hint'>MSQA-1064 · 2 repositories</span>", page)
        self.assertIn("this release has no MI of its own", page)
        self.assertIn("<b>Repository set</b> (3 repositories)", page)


class TestGateCards(unittest.TestCase):
    def gate(self, **over):
        gate = {"status": "green", "due_dates": {"5.1": "2026-12-10"}, "recency_days": "21", "tickets": [], "missing": {"5.1": []},
                "missing_packages": {"5.1": {}}, "stale_packages": {"5.1": {}}, "blockers": [], "merge_warnings": {"5.1": []},
                "not_ready_rows": {"5.1": []}, "warnings": []}
        return {**gate, **over}

    def cards(self, gate):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        return bv_prepare.render_report(gate, {})

    def test_green_gate_shows_three_pass_cards(self):
        page = self.cards(self.gate())
        for title in ("Repository", "Package list", "Date"):
            self.assertIn(f"PASS · {title}", page)

    def test_blocker_stops_the_package_and_date_cards(self):
        page = self.cards(self.gate(status="blocked", blockers=["5.1: no expected-package file x"], missing={"5.1": ["46932"]}))
        self.assertIn("BLOCK · Repository", page)
        self.assertIn("NOT CHECKED · Package list", page)
        self.assertIn("NOT CHECKED · Date", page)

    def test_merge_conflicts_block_the_repository_card(self):
        page = self.cards(self.gate(status="blocked", merge_warnings={"5.1": ["slmicro61_minion"]}))
        self.assertIn("BLOCK · Repository", page)
        self.assertIn("slmicro61_minion: repositories differ between the sles and micro runs", page)

    def test_a_released_ticket_blocks_the_repository_card_and_stops_the_others(self):
        blocker = "5.1: the ticket(s) look released, SLFO PullRequest 372 is gone from IBS (its repositories are deleted once released)"
        page = self.cards(self.gate(status="blocked", blockers=[blocker]))
        self.assertIn("BLOCK · Repository", page)
        self.assertIn("NOT CHECKED · Package list", page)
        self.assertIn("NOT CHECKED · Date", page)

    def test_missing_and_stale_packages_block_their_cards(self):
        page = self.cards(self.gate(status="blocked", missing_packages={"5.1": {"rhel9_minion": ["mgrctl"]}},
                                    stale_packages={"5.1": {"rhel9_minion": [{"package": "spacecmd", "build_time": "2026-01-01"}]}}))
        self.assertIn("BLOCK · Package list", page)
        self.assertIn("BLOCK · Date", page)


    def test_due_dates_and_not_ready_rows_are_readable(self):
        row = "|SL Micro 6.2|vm and bare metal images|{color:#de350b}NOT READY{color}| | |"
        page = self.cards(self.gate(due_dates={"5.1": "2026-12-10", "5.2": None}, not_ready_rows={"5.1": [row], "5.2": []},
                                    missing_packages={"5.1": {}, "5.2": {}}, stale_packages={"5.1": {}, "5.2": {}},
                                    missing={"5.1": [], "5.2": []}, merge_warnings={"5.1": [], "5.2": []}))
        self.assertIn("5.1: 2026-12-10, 5.2: not available", page)
        self.assertNotIn("#de350b", page)
        self.assertNotIn("&#x27;", page)
        self.assertIn("<b>SL Micro 6.2</b> · vm and bare metal images", page)
        self.assertIn("NOT READY</span>", page)


class TestCanStart(TestGateCards):
    def split(self, gate):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        return bv_prepare.split_gate(gate, "5.1")

    def test_green_version_can_start_without_reasons(self):
        part = self.split(self.gate())
        self.assertEqual((part["can_start"], part["reasons"]), (True, []))

    def test_blocked_version_lists_every_reason_in_plain_words(self):
        row = "|SL Micro 6.2|vm and bare metal images|{color:#de350b}NOT READY{color}| | |"
        part = self.split(self.gate(
            status="blocked", blockers=["5.1: no expected-package file x", "5.2: other"], not_ready_rows={"5.1": [row]},
            missing={"5.1": ["46932"]}, merge_warnings={"5.1": ["slmicro61_minion"]},
            missing_packages={"5.1": {"rhel9_minion": ["mgrctl"]}},
            stale_packages={"5.1": {"rhel9_minion": [{"package": "spacecmd", "build_time": "2026-01-01"}]}}))
        self.assertFalse(part["can_start"])
        self.assertEqual(part["reasons"], [
            "5.1: no expected-package file x", "MI 46932 has no repository",
            "slmicro61_minion: repositories differ between the sles and micro runs",
            "rhel9_minion: mgrctl missing", "rhel9_minion: spacecmd built 2026-01-01 (too old)",
            "SL Micro 6.2 | vm and bare metal images | NOT READY"])


CLIENT_TOOLS_ROW = "h2. *List of repositories and Status for the client tools*\n|venv-salt-minion|NOT READY| | |\n"
SERVER_ROW = "h2. *List of repositories and Status for the extensions*\n|SL Micro 6.2|vm and bare metal images|NOT READY| | |\n"


class TestNotReadyOwnership(BvPrepareCase):
    """Client tools are shared: a NOT READY client tools row blocks both versions, whichever ticket has it.
    A server/proxy (extensions) row blocks the release of its ticket only."""
    PUBLISHED = ["/Maintenance:/46932/", "/Maintenance:/47000/", "PullRequest:/9672:/SLES", "PullRequest:/9800:/SLES"]

    def run_rows(self, row_51="", row_52="", extra=(), **non_blocking):
        tickets = [jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51 + row_51),
                   jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52 + row_52)]
        server = self.serve(tickets, self.PUBLISHED)
        self.expected({})
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {}, **non_blocking}))
        result = self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062", *extra)
        return result, {r: json.loads((self.out / f"gate-{r}.json").read_text())["status"]
                        for r in ("5.1", "5.2") if (self.out / f"gate-{r}.json").exists()}

    def test_a_server_row_of_the_51_ticket_does_not_block_52(self):
        _, status = self.run_rows(row_51=SERVER_ROW)
        self.assertEqual(status, {"5.1": "blocked", "5.2": "green"})

    def test_a_client_tools_row_of_the_51_ticket_blocks_both_versions(self):
        _, status = self.run_rows(row_51=CLIENT_TOOLS_ROW)
        self.assertEqual(status, {"5.1": "blocked", "5.2": "blocked"})

    def test_a_client_tools_row_of_the_52_ticket_blocks_both_versions(self):
        _, status = self.run_rows(row_52=CLIENT_TOOLS_ROW)
        self.assertEqual(status, {"5.1": "blocked", "5.2": "blocked"})

    def test_a_server_row_of_the_52_ticket_blocks_52_only(self):
        _, status = self.run_rows(row_52=SERVER_ROW)
        self.assertEqual(status, {"5.1": "green", "5.2": "blocked"})

    def test_a_52_ticket_with_only_a_not_ready_server_row_blocks_52(self):
        ready = "h2. *List of repositories and Status for the extensions*\n|SLE 15-SP7|updated extensions|READY|SUSE:Maintenance:46932| |\n"
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, ready), jira_issue("MSQA-1062", SUMMARY_52, SERVER_ROW)],
                            ["/Maintenance:/46932/"])
        self.expected({})
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {}}))
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        status = {r: json.loads((self.out / f"gate-{r}.json").read_text())["status"] for r in ("5.1", "5.2")}
        self.assertEqual(status, {"5.1": "green", "5.2": "blocked"})

    def test_non_blocking_list_of_the_ticket_release_applies_when_only_the_other_version_is_built(self):
        result, status = self.run_rows(row_52=CLIENT_TOOLS_ROW, extra=("--releases", "5.1"), non_blocking=["venv-salt-minion|NOT READY"])
        self.assertEqual((result.returncode, status), (EXIT_GREEN, {"5.1": "green"}), result.stdout + result.stderr)


class TestProxyPr(BvPrepareCase):
    """The SL Micro PR of a minion is also copied to the transactional proxy (same step as hub_release_repositories --proxy-pr-from)."""
    TICKETS = TestTwoTicketsRouting.TICKETS
    PUBLISHED = TestTwoTicketsRouting.PUBLISHED

    def proxy_keys(self, *extra):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062", *extra)
        return set(json.loads((self.out / "hub-5.1-custom_repositories.json").read_text())["proxy_transactional"])

    def test_proxy_gets_the_pr_of_the_named_minion(self):
        self.assertTrue(any(k.startswith("slfo_pr_9672_") for k in self.proxy_keys("--proxy-pr-from=5.1=slmicro62_minion")))

    def test_default_also_covers_52_with_slmicro62(self):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        proxy_52 = json.loads((self.out / "hub-5.2-custom_repositories.json").read_text())["proxy_transactional"]
        self.assertTrue(any(k.startswith("slfo_pr_9800_") for k in proxy_52))

    def test_empty_setting_leaves_the_proxy_alone(self):
        self.assertFalse(any(k.startswith("slfo_pr_") for k in self.proxy_keys("--proxy-pr-from=")))

    def test_minion_without_a_pr_is_a_warning(self):
        self.proxy_keys("--proxy-pr-from=5.1=slmicro61_minion")
        self.assertTrue(any("no slfo_pr_* entry on slmicro61_minion" in w for w in self.gate()["warnings"]))

    def test_bad_setting_is_a_broken_gate(self):
        server = self.serve(self.TICKETS, self.PUBLISHED)
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061", "--proxy-pr-from=nonsense").returncode, 1)
        self.assertEqual(self.gate()["status"], "broken")


class TestPrOnlyDelivery(BvPrepareCase):
    """A client tools PR without any MI (salt PR only) still gives the other version a plan, and no incident is discovered."""
    CLIENT_TOOLS_PR = ("h2. *List of repositories and Status for the client tools*\n"
                       "|SL Micro 6.1 salt|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:9674| |\n")

    def test_a_51_ticket_with_only_a_client_tools_pr_builds_52_from_it(self):
        description = DESCRIPTION_51.replace("|SL Micro 6.1|SLFO|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest:9672| |\n", "") + self.CLIENT_TOOLS_PR
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, description)], ["/Maintenance:/46932/", "PullRequest:/9674:/SLES"])
        self.expected({})
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {}}))
        result = self.run_job(server, "--jira", "MSQA-1061")
        self.assertEqual(result.returncode, EXIT_GREEN, result.stdout + result.stderr)
        keys_52 = {k for repos in json.loads((self.out / "hub-5.2-custom_repositories.json").read_text()).values() for k in repos}
        self.assertTrue(any(k.startswith("slfo_pr_9674_") for k in keys_52))
        self.assertNotIn("46932", keys_52)  # the 5.1 server MU stays with 5.1


class TestCombinedGateAndEarlyErrors(BvPrepareCase):
    def test_combined_gate_has_the_decision_fields(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], ["PullRequest:/9672:/SLES"])
        self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1")
        gate = self.gate()
        self.assertEqual((gate["can_start"], gate["reasons"]), (False, ["MI 46932 has no repository"]))

    def test_green_combined_gate_can_start(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], ["/Maintenance:/46932/", "PullRequest:/9672:/SLES"])
        self.expected({})
        self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1")
        gate = self.gate()
        self.assertEqual((gate["can_start"], gate["reasons"]), (True, []))

    def test_broken_gate_cannot_start_and_says_why(self):
        self.run_job(self.serve([], []), "--jira", "MSQA-1")
        gate = self.gate()
        self.assertFalse(gate["can_start"])
        self.assertEqual(gate["reasons"], [gate["error"]])

    def test_outdir_without_a_value_is_a_broken_gate_in_the_default_directory(self):
        server = self.serve([], [])
        env = {**os.environ, "JIRA_URL": server.url, "JIRA_API_TOKEN": "t"}
        result = subprocess.run([sys.executable, str(SCRIPT), "--jira", "MSQA-1", "--outdir"], cwd=self.tmp.name, env=env,
                                capture_output=True, text=True, timeout=60)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        gate = json.loads((Path(self.tmp.name) / "bv-prepare" / "gate.json").read_text())
        self.assertEqual(gate["status"], "broken")


class TestDueDateOfAReleaseWithItsOwnTicket(BvPrepareCase):
    def test_a_ticket_without_due_date_does_not_borrow_the_one_of_the_other_ticket(self):
        tickets = [jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51, duedate=None),
                   jira_issue("MSQA-1062", SUMMARY_52, DESCRIPTION_52, duedate="2026-12-10")]
        server = self.serve(tickets, ["/Maintenance:/46932/", "/Maintenance:/47000/", "PullRequest:/9672:/SLES", "PullRequest:/9800:/SLES"])
        self.expected({})
        (self.expected_dir / "5.2.json").write_text(json.dumps({"packages": {}}))
        self.run_job(server, "--jira", "MSQA-1061", "MSQA-1062")
        gate = json.loads((self.out / "gate.json").read_text())
        self.assertEqual(gate["due_dates"], {"5.1": None, "5.2": "2026-12-10"})
        self.assertTrue(any(w.startswith("5.1: no due date") for w in gate["warnings"]))


class TestArgumentsAreData(BvPrepareCase):
    """Whatever Jenkins hands over, a broken gate.json and report.html are written and the exit is EXIT_BROKEN."""

    def assert_broken(self, result, text):
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        gate = json.loads((self.out / "gate.json").read_text())
        self.assertEqual(gate["status"], "broken")
        self.assertIn(text, gate["error"])
        self.assertTrue((self.out / "report.html").exists())

    def test_option_hidden_in_the_ticket_string_is_a_bad_ticket(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], [])
        self.assert_broken(self.run_job(server, "--jira=MSQA-1061 --expected-dir /tmp/bypass"), "bad --jira value")

    def test_help_hidden_in_the_ticket_string_does_not_exit_green(self):
        server = self.serve([], [])
        self.assert_broken(self.run_job(server, "--jira=--help"), "bad --jira value")

    def test_empty_ticket_string(self):
        self.assert_broken(self.run_job(self.serve([], []), "--jira="), "no ticket")

    def test_three_tickets(self):
        self.assert_broken(self.run_job(self.serve([], []), "--jira=MSQA-1 MSQA-2 MSQA-3"), "at most two tickets")

    def test_unknown_option(self):
        self.assert_broken(self.run_job(self.serve([], []), "--jira", "MSQA-1", "--nope"), "unrecognized arguments")


class TestCheckedTargets(unittest.TestCase):
    def test_target_without_custom_repository_is_not_checked_but_named(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        repository_set = {"rhel9_minion": {"46932": "http://127.0.0.1:1/none/"}}
        self.assertNotIn("rhel8_minion", bv_prepare.package_gate(
            repository_set, {"packages": {"mgrctl": {"only": ["rhel*_minion"]}}}, None, {("http://127.0.0.1:1/none/", False, ("x86_64", "noarch")): {}})[0])
        unchecked = bv_prepare.unchecked_targets("5.1", repository_set)
        self.assertIn("rhel8_minion", unchecked)
        self.assertNotIn("rhel9_minion", unchecked)


class TestContentScopes(unittest.TestCase):
    def test_server_content_skips_client_targets(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        url = "http://127.0.0.1:1/none/"
        repository_set = {"server": {"1": url}, "sles15sp5_minion": {"1": url}}
        cache = {(url, False, ("x86_64", "noarch")): {}}
        expected = {"packages": {"mgrctl": {"scope": "server"}, "spacewalk-client-tools": {}}}
        missing = bv_prepare.package_gate(repository_set, expected, None, cache, bv_prepare.CONTENT_SCOPES["server"])[0]
        self.assertEqual(missing, {"server": ["mgrctl"]})
        everything = bv_prepare.package_gate(repository_set, expected, None, cache)[0]
        self.assertIn("sles15sp5_minion", everything)


class TestContentValidation(unittest.TestCase):
    def test_duplicate_release_and_bad_value_are_refused(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        for content, text in (("5.1=server 5.1=client_tools", "more than once"), ("5.1=server,client_tools", "bad --content value"),
                              ("5.1=all", "bad --content value")):
            args = type("A", (), {"jira": [], "recency_days": "21", "content": content})
            with self.assertRaises(SystemExit) as caught:
                bv_prepare.validate(args)
            self.assertIn(text, str(caught.exception.code))


class TestBoldSections(unittest.TestCase):
    def test_mi_under_a_bold_server_line_is_not_shared(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import hub_release_repositories as hub
        description = ("h2. *List of maintenance requests*\n*5.1 Server/proxy/RBS: Product & Dependencies*\n"
                       "NOTES: rebuild from https://build.suse.de/project/show/SUSE:Maintenance:48325\n----\n"
                       "*CLIENT TOOLS SUBMITTED ONLY WITH 5.2 UPDATES*\nSUSE:Maintenance:50000:1\n")
        ticket = hub.parse_ticket({"key": "MSQA-1", "fields": {"summary": "5.1 release", "description": description}}, "5.1")
        self.assertEqual(ticket["mi_ids"], ["48325", "50000"])
        self.assertEqual(ticket["shared_mi_ids"], ["50000"])
        self.assertEqual(hub.plan_releases([ticket]), {"5.1": ["48325", "50000"], "5.2": ["50000"]})


class TestFamilies(unittest.TestCase):
    def setUp(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        self.bv = bv_prepare

    def test_family_name_in_only_and_except_expands_to_its_minions(self):
        spec = {"only": ["el9"], "except": ["liberty9_minion"]}
        self.assertTrue(self.bv.applies(spec, "rhel9_minion"))
        self.assertFalse(self.bv.applies(spec, "liberty9_minion"))
        self.assertFalse(self.bv.applies(spec, "rhel8_minion"))

    def test_every_minion_of_the_node_tables_belongs_to_a_family(self):
        from repository_versions import nodes_by_version
        minions = {k for nodes in nodes_by_version.values() for part in nodes.values() for k in part if k.endswith("_minion")}
        orphans = {m for m in minions if not any(fnmatch.fnmatch(m, g) for globs in self.bv.FAMILIES.values() for g in globs)}
        self.assertEqual(orphans, set(), "add these minions to FAMILIES in bv_prepare.py")


class TestDebKeys(unittest.TestCase):

    def test_is_deb_over_every_target_key_of_the_node_tables(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        from repository_versions import nodes_by_version
        keys = {k for nodes in nodes_by_version.values() for part in nodes.values() for k in part}
        self.assertEqual({k for k in keys if bv_prepare.is_deb(k)},
                         {"debian13_minion", "raspios13_minion", "ubuntu2204_minion", "ubuntu2404_minion", "ubuntu2604_minion"})


class TestShippedExpectedFiles(unittest.TestCase):

    def test_every_only_entry_of_5_1_and_5_2_is_a_minion_of_the_node_tables_or_a_server_proxy_glob(self):
        sys.path.insert(0, str(SCRIPT.parent))
        from repository_versions import nodes_by_version
        import bv_prepare
        for release, digits in (("5.1", "51"), ("5.2", "52")):
            minions = {k for part in nodes_by_version[f"{digits}-sles"].values() for k in part}
            data = json.loads((SCRIPT.parent / "expected_packages" / f"{release}.json").read_text())
            for package, spec in data["packages"].items():
                for entry in spec.get("only", []):
                    self.assertTrue(entry in minions or entry in ("server*", "proxy*") or entry in bv_prepare.FAMILIES, f"{release} {package}: {entry}")

    def test_5_2_drops_sle12_monitoring_stack_that_5_1_still_has(self):
        packages = {r: json.loads((SCRIPT.parent / "expected_packages" / f"{r}.json").read_text())["packages"] for r in ("5.1", "5.2")}
        for package in ("prometheus", "alertmanager", "grafana"):
            self.assertTrue(any(m.startswith("sles12") for m in packages["5.1"][package]["only"]))
            self.assertFalse(any(m.startswith("sles12") for m in packages["5.2"][package]["only"]))


class TestBvPrepareBroken(BvPrepareCase):

    def test_unexpected_exception_writes_a_broken_gate_and_fails(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        (self.expected_dir / "5.1.json").write_text("{not json")
        result = self.run_job(server, "--jira", "MSQA-1061")
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertEqual(self.gate()["status"], "broken")
        self.assertTrue(self.gate()["error"])
        self.assertIn("broken", (self.out / "report.html").read_text())

    def test_bad_jira_tokens_are_rejected_before_use(self):
        server = self.serve([], [])
        for token in ("MSQA-1; rm -rf /", "$(id)", "msqa-1", "MSQA-1=6.0", "MSQA-1\n--x"):
            with self.subTest(token=token):
                result = self.run_job(server, "--jira", token)
                self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
                self.assertIn("jira", self.gate()["error"].lower())
                self.assertEqual(server.hits, {})

    def test_bad_recency_days_are_rejected(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        for value in ("0", "-5", "abc", "21; id", "100000", "1.5", ""):
            with self.subTest(value=value):
                result = self.run_job(server, "--jira", "MSQA-1061", "--recency-days", value)
                self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
                self.assertIn("recency", self.gate()["error"].lower())

    def test_unreachable_jira_is_a_failure(self):
        server = self.serve([], [])
        result = self.run_job(server, "--jira", "MSQA-1061", jira_url="http://127.0.0.1:1")
        self.assertEqual(result.returncode, EXIT_BROKEN, result.stdout + result.stderr)
        self.assertEqual(self.gate()["status"], "broken")

    def test_unknown_ticket_is_a_failure(self):
        server = self.serve([], [])
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1").returncode, EXIT_BROKEN)

    def test_ticket_with_unknown_release_is_a_failure(self):
        server = self.serve([jira_issue("MSQA-7", "Something else", DESCRIPTION_51)], [])
        self.assertEqual(self.run_job(server, "--jira", "MSQA-7").returncode, EXIT_BROKEN)

    def test_ticket_without_mis_is_a_failure(self):
        server = self.serve([jira_issue("MSQA-8", SUMMARY_51, "nothing here")], [])
        self.assertEqual(self.run_job(server, "--jira", "MSQA-8").returncode, EXIT_BROKEN)


class TestArchitectureAndRowParsing(BvPrepareCase):

    def test_arch_of_target(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import bv_prepare
        self.assertEqual(bv_prepare.arches_of("opensuse161arm_minion"), ("aarch64", "noarch"))
        self.assertEqual(bv_prepare.arches_of("opensuse161ppc_minion"), ("ppc64le", "noarch"))
        self.assertEqual(bv_prepare.arches_of("sles15sp5s390_minion"), ("s390x", "noarch"))
        self.assertEqual(bv_prepare.arches_of("server"), ("x86_64", "noarch"))

    def test_totest_repository_does_not_hide_an_unrelated_pr_of_the_same_row(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import hub_release_repositories as hub
        for sep in (":", ":/"):
            row = (f"|SL Micro 6.1|SLFO|READY|SLFO:Products:MultiLinuxManagerTools{sep}SL-Micro-6{sep}ToTest "
                   f"and SLFO:Products:MultiLinuxManagerTools:PullRequest{sep}9672| |\n"
                   f"|x|y|READY|SLFO:Products:MultiLinuxManagerTools:PullRequest{sep}111{sep}ToTest| |")
            ticket = hub.parse_ticket(jira_issue("MSQA-1", SUMMARY_51, row))
            self.assertEqual(ticket["slfo_prs"], ["9672"], sep)

    def test_slash_separated_packages_url_stays_with_its_release(self):
        sys.path.insert(0, str(SCRIPT.parent))
        import hub_release_repositories as hub
        row = "|SL Micro 6.2|x|READY|SLFO:Products:Multi-Linux-Manager:5.2:Packages:/PullRequest:/68:/SL-Micro| |"
        ticket = hub.parse_ticket(jira_issue("MSQA-2", SUMMARY_52, row))
        self.assertEqual(ticket["packages_prs"], ["68"])
        self.assertEqual(hub.plan_slfo_prs([ticket])["5.1"], [])

    def test_failed_rerun_removes_the_files_of_the_earlier_green_run(self):
        server = self.serve([jira_issue("MSQA-1061", SUMMARY_51, DESCRIPTION_51)], PUBLISHED)
        self.assertEqual(self.run_job(server, "--jira", "MSQA-1061", "--releases", "5.1").returncode, EXIT_GREEN)
        self.assertTrue((self.out / "gate-5.1.json").exists())
        self.assertEqual(self.run_job(server, "--jira", "MSQA-9999").returncode, EXIT_BROKEN)
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), ["gate.json", "report.html"])


if __name__ == "__main__":
    unittest.main()
