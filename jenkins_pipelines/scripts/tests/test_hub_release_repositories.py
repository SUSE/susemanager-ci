import os
import sys
import unittest

current_dir = os.path.dirname(os.path.abspath(__file__))
target_module_path = os.path.abspath(os.path.join(current_dir, '..', 'json_generator'))
if target_module_path not in sys.path:
    sys.path.insert(0, target_module_path)

import hub_release_repositories as h

DESCRIPTION_51 = """
|SLE 15-SP7|updated extensions|{color:#de350b}NOT READY{color}|SUSE:Maintenance:46932| |
|SLE 15-SP7 and SL Micro 6.1|containers|{color:#de350b}NOT READY{color}|SUSE:Maintenance:46932|General filter: x|
"""
DESCRIPTION_52 = "|EL 10|x|SUSE:Maintenance:47441|\n|Ubuntu|x|SUSE:Maintenance:47565|\n|EL 9|x|SUSE:Maintenance:47441|"


def issue(key, summary, description):
    return {"key": key, "fields": {"summary": summary, "description": description, "status": {"name": "In Progress"}}}


class TestParse(unittest.TestCase):

    def test_ignored_section_ends_only_at_same_or_higher_heading(self):
        description = ("h2. Packages\n|a|READY|SUSE:Maintenance:1|\n"
                       "h3. Other classic salt packages\n|a|READY|SUSE:Maintenance:2|\n"
                       "h4. Details\n|a|READY|SUSE:Maintenance:3|\n"
                       "h3. Next\n|a|READY|SUSE:Maintenance:4|\n")
        ticket = h.parse_ticket(issue("MSQA-1", "Linux Manager 5.1", description))
        self.assertEqual(ticket["mi_ids"], ["1", "4"])

    def test_release_and_mis_from_ticket(self):
        t = h.parse_ticket(issue("MSQA-1061", "SUSE Multi-Linux Manager 5.1 - 5.1.6 MU", DESCRIPTION_51))
        self.assertEqual(t["release"], "5.1")
        self.assertEqual(t["mi_ids"], ["46932"])
        self.assertEqual(t["not_ready"], 2)

    def test_containers_mi_comes_from_the_containers_row(self):
        t = h.parse_ticket(issue("MSQA-1061", "SUSE Multi-Linux Manager 5.1 - 5.1.6 MU",
                                 "|SLE 15-SP7|updated extensions|READY|SUSE:Maintenance:46932| |\n|SLE 15-SP7 and SL Micro 6.1|containers|READY|SUSE:Maintenance:48356|x|"))
        self.assertEqual(t["container_mi"], "48356")
        self.assertIsNone(h.parse_ticket(issue("MSQA-1062", "SUSE Multi-Linux Manager 5.2 - 5.2.2", DESCRIPTION_52))["container_mi"])

    def test_container_registry_of_a_maintenance_incident(self):
        self.assertEqual(h.container_registry("5.1", "48356"), "registry.suse.de/suse/maintenance/48356/suse_sle-15-sp7_update_products_multilinuxmanager51_update_containerfile")
        self.assertEqual(h.container_registry("5.2", "48385"), "registry.suse.de/suse/maintenance/48385/suse_sle-15-sp7_update_products_multilinuxmanager52_update_containerfile")

    def test_mis_are_deduplicated_in_order(self):
        t = h.parse_ticket(issue("MSQA-1062", "SUSE Multi-Linux Manager 5.2 - 5.2.2", DESCRIPTION_52))
        self.assertEqual(t["mi_ids"], ["47441", "47565"])

    def test_unknown_release_needs_override(self):
        with self.assertRaises(SystemExit):
            h.parse_ticket(issue("MSQA-1", "Something else", ""))
        t = h.parse_ticket(issue("MSQA-1", "Something else", ""), "5.2")
        self.assertEqual(t["release"], "5.2")

    def test_ticket_key_accepts_url_and_override(self):
        self.assertEqual(h.ticket_key("https://jira.suse.com/browse/MSQA-1062"), ("MSQA-1062", None))
        self.assertEqual(h.ticket_key("MSQA-1062=5.2"), ("MSQA-1062", "5.2"))
        with self.assertRaises(SystemExit):
            h.ticket_key("nonsense")


TICKET_WITH_CLIENT_TOOLS = ("h2. *List of repositories and Status for the extensions*\n"
                            "|SLE 15-SP7|updated extensions|READY|SUSE:Maintenance:46932| |\n"
                            "h2. *List of repositories and Status for the client tools*\n"
                            "|EL-9 client tools|READY|SUSE:Maintenance:47442| |\n"
                            "|SL Micro 6.1 salt|READY|[SUSE:SLFO:1.2:PullRequest:9674:SL-Micro|x]| |\n")


class TestSharedClientTools(unittest.TestCase):
    """Client tools are shared by 5.1 and 5.2, whichever ticket delivers them. Server/proxy ('extensions') content is not."""

    def test_mis_outside_the_server_sections_are_shared(self):
        t = h.parse_ticket(issue("MSQA-9", "Linux Manager 5.1 - 5.1.7", TICKET_WITH_CLIENT_TOOLS))
        self.assertEqual(t["mi_ids"], ["46932", "47442"])
        self.assertEqual(t["shared_mi_ids"], ["47442"])

    def test_client_tools_of_a_51_ticket_feed_52_but_its_server_mu_does_not(self):
        t51 = h.parse_ticket(issue("MSQA-9", "Linux Manager 5.1 - 5.1.7", TICKET_WITH_CLIENT_TOOLS))
        self.assertEqual(h.plan_releases([t51]), {"5.1": ["46932", "47442"], "5.2": ["47442"]})

    def test_client_tools_prs_of_a_51_ticket_feed_52_but_its_packages_pr_does_not(self):
        t51 = {"release": "5.1", "slfo_prs": ["9674", "70"], "packages_prs": ["70"]}
        t52 = {"release": "5.2", "slfo_prs": ["68"], "packages_prs": ["68"]}
        self.assertEqual(h.plan_slfo_prs([t51, t52]), {"5.1": ["9674", "70"], "5.2": ["9674", "68"]})


    def test_a_nested_heading_keeps_the_server_section_open(self):
        description = ("h2. *List of repositories and Status for the extensions*\n|a|READY|SUSE:Maintenance:1| |\n"
                       "h3. Images\n|SL Micro 6.2|vm images|NOT READY|SUSE:Maintenance:2| |\n"
                       "h2. *List of repositories and Status for the client tools*\n|EL-9|READY|SUSE:Maintenance:3| |\n"
                       "h3. Details\n|EL-10|NOT READY|SUSE:Maintenance:4| |\n")
        t = h.parse_ticket(issue("MSQA-9", "Linux Manager 5.2 - 5.2.3", description))
        self.assertEqual(t["not_ready_server_rows"], ["|SL Micro 6.2|vm images|NOT READY|SUSE:Maintenance:2| |"])
        self.assertEqual(t["shared_mi_ids"], ["3", "4"])


    def test_pr_only_client_tools_of_a_51_ticket_give_a_52_plan_without_mis(self):
        t51 = {"release": "5.1", "mi_ids": ["46932"], "shared_mi_ids": [], "slfo_prs": ["9674"], "packages_prs": []}
        self.assertEqual(h.plan_releases([t51]), {"5.1": ["46932"], "5.2": []})

    def test_a_packages_pr_alone_gives_no_52_plan(self):
        t51 = {"release": "5.1", "mi_ids": ["46932"], "shared_mi_ids": [], "slfo_prs": ["70"], "packages_prs": ["70"]}
        self.assertEqual(h.plan_releases([t51]), {"5.1": ["46932"]})

    def test_empty_mi_list_never_asks_the_generator_to_discover_incidents(self):
        from unittest import mock
        with mock.patch.object(h.subprocess, "run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="", stderr="")
            with mock.patch.object(h, "Path") as _:
                pass
            try:
                h.run_generator("52-sles", [], ["9674"], h.Path("/tmp"))
            except Exception:  # the fake result has no json file; only the command matters
                pass
            command = run.call_args[0][0]
        self.assertIn("--no-mi-discovery", command)
        self.assertNotIn("--mi_ids", command)


class TestPlan(unittest.TestCase):
    """Each release gets the MIs of its own tickets plus the shared (client tools) MIs of the other tickets."""
    T51 = {"release": "5.1", "mi_ids": ["46932"], "shared_mi_ids": []}
    T52 = {"release": "5.2", "mi_ids": ["47441", "47565", "47560"], "shared_mi_ids": ["47441", "47565"]}

    def test_two_tickets(self):
        plan = h.plan_releases([self.T51, self.T52])
        self.assertEqual(plan["5.1"], ["46932", "47441", "47565"])  # the 5.2 server MU (47560) stays with 5.2
        self.assertEqual(plan["5.2"], ["47441", "47565", "47560"])

    def test_only_52_ticket_feeds_both_releases_with_its_client_tools(self):
        self.assertEqual(h.plan_releases([self.T52]), {"5.1": ["47441", "47565"], "5.2": ["47441", "47565", "47560"]})

    def test_only_51_ticket_gives_no_52_file(self):
        self.assertEqual(h.plan_releases([self.T51]), {"5.1": ["46932"]})

    def test_overlapping_mis_are_listed_once_in_order(self):
        t51 = {"release": "5.1", "mi_ids": ["46932", "47441"], "shared_mi_ids": ["47441"]}
        plan = h.plan_releases([t51, self.T52])
        self.assertEqual(plan["5.1"], ["46932", "47441", "47565"])
        self.assertEqual(plan["5.2"], ["47441", "47565", "47560"])

    def test_a_ticket_without_mi_or_pr_still_gives_its_release_a_plan(self):
        t52 = {"release": "5.2", "mi_ids": [], "shared_mi_ids": [], "slfo_prs": [], "packages_prs": []}
        self.assertEqual(h.plan_releases([self.T51, t52]), {"5.1": ["46932"], "5.2": []})

    def test_no_ticket_gives_empty_plan(self):
        self.assertEqual(h.plan_releases([]), {})


class TestHelpers(unittest.TestCase):

    def test_proxy_pr_copied_to_transactional_proxies_only(self):
        merged = {
            "slmicro61_minion": {"slfo_pr_9674_slmicro61_x86_64": "u", "other": "x"},
            "proxy_transactional": {"a": "1"}, "proxy_non_transactional": {"b": "2"},
        }
        self.assertTrue(h.apply_proxy_pr(merged, "slmicro61_minion"))
        self.assertIn("slfo_pr_9674_slmicro61_x86_64", merged["proxy_transactional"])
        self.assertNotIn("slfo_pr_9674_slmicro61_x86_64", merged["proxy_non_transactional"])
        self.assertNotIn("other", merged["proxy_transactional"])

    def test_proxy_pr_without_entry_reports_false(self):
        self.assertFalse(h.apply_proxy_pr({"proxy_transactional": {}}, "slmicro61_minion"))

    def test_per_release(self):
        self.assertEqual(h.per_release(["5.1=1,2", "5.2=3", "5.1=4"], "x"), {"5.1": ["1", "2", "4"], "5.2": ["3"]})
        with self.assertRaises(SystemExit):
            h.per_release(["6.0=1"], "x")

    def test_args_need_exactly_one_source(self):
        with self.assertRaises(SystemExit):
            h.parse_args([])
        with self.assertRaises(SystemExit):
            h.parse_args(["--jira", "MSQA-1", "--mi-ids", "1"])


if __name__ == "__main__":
    unittest.main()
