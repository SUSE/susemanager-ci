"""Further unit tests for ResourceManager. The XML-RPC client is mocked: no network."""
import unittest
import xmlrpc.client
from unittest.mock import MagicMock, call, patch

from test_environment_cleaner_program import test_environment_cleaner_api as api_module
from test_environment_cleaner_program.test_environment_cleaner_api import ResourceManager, RETAIL_PROFILE_LABELS

SERVER_PROXY = "test_environment_cleaner_program.test_environment_cleaner_api.xmlrpc.client.ServerProxy"
KEY = "sess"


def logged(logs, text):
    """True when a captured record has exactly this message (not just a substring of it)."""
    return any(line.split(":", 2)[2].split("\n")[0] == text for line in logs.output)


def make_manager(to_delete=(), channels=()):
    with patch(SERVER_PROXY):
        rm = ResourceManager("mlm.example.org", to_delete, channels)
    rm.client = MagicMock()
    rm.session_key = KEY
    return rm


class TestConstructor(unittest.TestCase):
    def test_server_proxy_url(self):
        with patch(SERVER_PROXY) as proxy:
            rm = ResourceManager("mlm.example.org", [])
        proxy.assert_called_once_with("http://mlm.example.org/rpc/api")
        self.assertIs(rm.client, proxy.return_value)
        self.assertIsNone(rm.session_key)

    def test_all_resources_kept_by_default(self):
        self.assertEqual(make_manager().resources_to_keep, {"proxy", "monitoring", "build", "terminal"})

    def test_resources_to_delete_are_not_kept(self):
        rm = make_manager(["proxy", "build"])
        self.assertEqual(rm.resources_to_keep, {"monitoring", "terminal"})

    def test_all_resources_can_be_deleted(self):
        self.assertEqual(make_manager(["proxy", "monitoring", "build", "terminal"]).resources_to_keep, set())

    def test_unknown_resource_in_delete_list_is_ignored(self):
        self.assertEqual(make_manager(["other"]).resources_to_keep, {"proxy", "monitoring", "build", "terminal"})

    def test_channels_to_delete_is_a_set_and_defaults_empty(self):
        self.assertEqual(make_manager().channels_to_delete, set())
        self.assertEqual(make_manager(channels=["a", "b", "a"]).channels_to_delete, {"a", "b"})


class TestSession(unittest.TestCase):
    def test_login_stores_key_and_uses_admin(self):
        rm = make_manager()
        rm.session_key = None
        rm.client.auth.login.return_value = "abc"
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.get_session_key()
        rm.client.auth.login.assert_called_once_with("admin", "admin")
        self.assertEqual(rm.session_key, "abc")
        self.assertTrue(logged(logs, "Session key obtained."))

    def test_login_failure_propagates_and_keeps_no_key(self):
        rm = make_manager()
        rm.session_key = None
        rm.client.auth.login.side_effect = xmlrpc.client.Fault(2950, "bad credentials")
        with self.assertRaises(xmlrpc.client.Fault):
            rm.get_session_key()
        self.assertIsNone(rm.session_key)

    def test_logout(self):
        rm = make_manager()
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.logout_session()
        rm.client.auth.logout.assert_called_once_with(KEY)
        self.assertTrue(logged(logs, "Logged out from session."))

    def test_product_version(self):
        rm = make_manager()
        rm.client.api.systemVersion.return_value = "5.2.0 beta"
        with self.assertLogs(api_module.logger, "INFO") as logs:
            self.assertEqual(rm.get_product_version(), "5.2.0 beta")
        rm.client.api.systemVersion.assert_called_once_with()
        self.assertTrue(logged(logs, "Product version is 5.2.0 beta"))


class TestUsers(unittest.TestCase):
    def test_everybody_but_admin_is_deleted(self):
        rm = make_manager()
        rm.client.user.listUsers.return_value = [{"login": "admin"}, {"login": "bob"}, {"login": "administrator"},
                                                 {"login": "Admin"}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_users()
        rm.client.user.listUsers.assert_called_once_with(KEY)
        self.assertEqual(rm.client.user.delete.call_args_list,
                         [call(KEY, "bob"), call(KEY, "administrator"), call(KEY, "Admin")])
        self.assertTrue(logged(logs, "Delete user: bob"))

    def test_only_admin(self):
        rm = make_manager()
        rm.client.user.listUsers.return_value = [{"login": "admin"}]
        rm.delete_users()
        rm.client.user.delete.assert_not_called()

    def test_api_error_propagates(self):
        rm = make_manager()
        rm.client.user.listUsers.return_value = [{"login": "a"}, {"login": "b"}]
        rm.client.user.delete.side_effect = xmlrpc.client.Fault(1, "nope")
        with self.assertRaises(xmlrpc.client.Fault):
            rm.delete_users()
        self.assertEqual(rm.client.user.delete.call_count, 1)


class TestActivationKeys(unittest.TestCase):
    def test_protected_keys_depend_on_resources_to_delete(self):
        keys = [{"key": "1-proxy-key"}, {"key": "1-monitoring-key"}, {"key": "1-build-key"},
                {"key": "1-terminal-key"}, {"key": "1-sles-key"}]
        rm = make_manager(["build"])
        rm.client.activationkey.listActivationKeys.return_value = keys
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_activation_keys()
        rm.client.activationkey.listActivationKeys.assert_called_once_with(KEY)
        self.assertEqual(rm.client.activationkey.delete.call_args_list,
                         [call(KEY, "1-build-key"), call(KEY, "1-sles-key")])
        self.assertTrue(logged(logs, "Delete activation key: 1-sles-key"))

    def test_nothing_protected_when_everything_is_forced(self):
        rm = make_manager(["proxy", "monitoring", "build", "terminal"])
        rm.client.activationkey.listActivationKeys.return_value = [{"key": "proxy-k"}, {"key": "x"}]
        rm.delete_activation_keys()
        self.assertEqual(rm.client.activationkey.delete.call_count, 2)

    def test_empty_list(self):
        rm = make_manager()
        rm.client.activationkey.listActivationKeys.return_value = []
        rm.delete_activation_keys()
        rm.client.activationkey.delete.assert_not_called()


class TestConfigProjects(unittest.TestCase):
    def test_all_projects_removed(self):
        rm = make_manager()
        rm.client.contentmanagement.listProjects.return_value = [{"label": "p1"}, {"label": "p2"}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_config_projects()
        rm.client.contentmanagement.listProjects.assert_called_once_with(KEY)
        self.assertEqual(rm.client.contentmanagement.removeProject.call_args_list,
                         [call(KEY, "p1"), call(KEY, "p2")])
        self.assertTrue(logged(logs, "Delete project: p1"))

    def test_no_projects(self):
        rm = make_manager()
        rm.client.contentmanagement.listProjects.return_value = []
        rm.delete_config_projects()
        rm.client.contentmanagement.removeProject.assert_not_called()


class TestSoftwareChannels(unittest.TestCase):
    def setUp(self):
        self.rm = make_manager()
        self.sw = self.rm.client.channel.software
        self.parents = {}
        self.sw.getDetails.side_effect = lambda key, label: {"parent_channel_label": self.parents.get(label, "")}

    def run_delete(self, channels):
        self.rm.client.channel.listMyChannels.return_value = channels
        self.rm.delete_software_channels()

    def test_lists_channels_with_session_key(self):
        self.run_delete([])
        self.rm.client.channel.listMyChannels.assert_called_once_with(KEY)
        self.sw.getDetails.assert_not_called()

    def test_custom_in_label_any_case(self):
        self.parents.update({"my-custom-ch": "base", "My-CUSTOM-Ch2": "base"})
        self.run_delete([{"label": "my-custom-ch"}, {"label": "My-CUSTOM-Ch2"}])
        self.assertEqual(self.sw.delete.call_args_list, [call(KEY, "my-custom-ch"), call(KEY, "My-CUSTOM-Ch2")])

    def test_custom_channel_name_prefix(self):
        self.parents["c1"] = "base"
        self.run_delete([{"label": "c1", "name": "Custom Channel for X"}])
        self.sw.delete.assert_called_once_with(KEY, "c1")

    def test_name_must_start_with_custom_channel(self):
        self.run_delete([{"label": "c1", "name": "The Custom Channel"}, {"label": "c2", "name": "custom channel"}])
        self.sw.getDetails.assert_not_called()

    def test_label_listed_in_channels_to_delete(self):
        self.rm.channels_to_delete = {"vendor-ish-label"}
        self.parents["vendor-ish-label"] = "base"
        self.run_delete([{"label": "vendor-ish-label", "name": "n"}, {"label": "other", "name": "n"}])
        self.sw.delete.assert_called_once_with(KEY, "vendor-ish-label")

    def test_channels_to_delete_needs_exact_match(self):
        self.rm.channels_to_delete = {"abc"}
        self.run_delete([{"label": "abcd"}, {"label": "ab"}])
        self.sw.getDetails.assert_not_called()

    def test_non_candidates_never_queried(self):
        self.run_delete([{"label": "sles15-sp7-updates", "name": "SLES15-SP7-Updates"}, {"label": "x"}])
        self.sw.getDetails.assert_not_called()
        self.sw.delete.assert_not_called()

    def test_missing_name_key_is_tolerated(self):
        self.run_delete([{"label": "plain"}])
        self.sw.delete.assert_not_called()

    def test_protected_labels_are_skipped_before_any_api_call(self):
        for protected in ("proxy", "monitoring", "build", "terminal"):
            with self.subTest(protected=protected):
                self.sw.getDetails.reset_mock()
                self.run_delete([{"label": f"custom-{protected}-channel", "name": "Custom Channel x"}])
                self.sw.getDetails.assert_not_called()
                self.sw.delete.assert_not_called()

    def test_protected_channel_does_not_stop_processing_of_later_ones(self):
        self.parents["custom-later"] = "base"
        self.run_delete([{"label": "custom-proxy"}, {"label": "custom-later"}])
        self.sw.delete.assert_called_once_with(KEY, "custom-later")

    def test_protected_even_when_listed_explicitly(self):
        self.rm.channels_to_delete = {"x-proxy-y"}
        self.run_delete([{"label": "x-proxy-y"}])
        self.sw.delete.assert_not_called()

    def test_forced_resource_is_no_longer_protected(self):
        rm = make_manager(["proxy"])
        rm.client.channel.listMyChannels.return_value = [{"label": "custom-proxy"}, {"label": "custom-build"}]
        rm.client.channel.software.getDetails.return_value = {"parent_channel_label": "base"}
        rm.delete_software_channels()
        rm.client.channel.software.delete.assert_called_once_with(KEY, "custom-proxy")

    def test_parent_channels_are_kept(self):
        self.run_delete([{"label": "custom-base"}])
        self.sw.getDetails.assert_called_once_with(KEY, "custom-base")
        self.sw.delete.assert_not_called()

    def test_details_without_parent_key(self):
        self.sw.getDetails.side_effect = None
        self.sw.getDetails.return_value = {}
        self.run_delete([{"label": "custom-x"}])
        self.sw.delete.assert_not_called()

    def test_child_deleted_and_logged(self):
        self.parents["custom-child"] = "the-parent"
        with self.assertLogs(api_module.logger, "INFO") as logs:
            self.run_delete([{"label": "custom-child"}])
        self.sw.delete.assert_called_once_with(KEY, "custom-child")
        self.assertTrue(logged(logs, "Delete child channel: custom-child (parent: the-parent)"))

    def test_mixed_list_processes_each_channel_independently(self):
        self.parents.update({"custom-a": "p", "custom-c": "p"})
        self.run_delete([{"label": "custom-a"}, {"label": "custom-b"}, {"label": "other"}, {"label": "custom-c"}])
        self.assertEqual(self.sw.delete.call_args_list, [call(KEY, "custom-a"), call(KEY, "custom-c")])
        self.assertEqual(self.sw.getDetails.call_count, 3)

    def test_api_error_propagates(self):
        self.sw.getDetails.side_effect = xmlrpc.client.Fault(1, "gone")
        with self.assertRaises(xmlrpc.client.Fault):
            self.run_delete([{"label": "custom-a"}])


class TestSystems(unittest.TestCase):
    def test_delete_systems_skips_protected_names(self):
        rm = make_manager(["terminal"])
        rm.client.system.listSystems.return_value = [
            {"name": "x-proxy", "id": 1}, {"name": "x-terminal", "id": 2}, {"name": "sle15", "id": 3},
            {"name": "x-monitoring", "id": 4}, {"name": "x-build", "id": 5}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_systems()
        rm.client.system.listSystems.assert_called_once_with(KEY)
        self.assertEqual(rm.client.system.deleteSystem.call_args_list, [call(KEY, 2), call(KEY, 3)])
        self.assertTrue(logged(logs, "Delete system : sle15 | id : 3"))

    def test_delete_system_matches_exact_name_only(self):
        rm = make_manager()
        rm.client.system.listSystems.return_value = [
            {"name": "sle15", "id": 1}, {"name": "sle15-2", "id": 2}, {"name": "sle15", "id": 3},
            {"name": "SLE15", "id": 4}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_system("sle15")
        rm.client.system.listSystems.assert_called_once_with(KEY)
        self.assertEqual(rm.client.system.deleteSystem.call_args_list, [call(KEY, 1), call(KEY, 3)])
        self.assertTrue(logged(logs, "Delete system : sle15 | id : 1"))

    def test_delete_system_ignores_protection(self):
        rm = make_manager()
        rm.client.system.listSystems.return_value = [{"name": "my-proxy", "id": 9}]
        rm.delete_system("my-proxy")
        rm.client.system.deleteSystem.assert_called_once_with(KEY, 9)

    def test_delete_system_unknown_name(self):
        rm = make_manager()
        rm.client.system.listSystems.return_value = [{"name": "a", "id": 1}]
        rm.delete_system("zzz")
        rm.client.system.deleteSystem.assert_not_called()


class TestGroupsImagesRepos(unittest.TestCase):
    def test_delete_system_groups_by_name(self):
        rm = make_manager()
        rm.client.systemgroup.listAllGroups.return_value = [{"name": "g1"}, {"name": "g2"}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_system_groups()
        rm.client.systemgroup.listAllGroups.assert_called_once_with(KEY)
        self.assertEqual(rm.client.systemgroup.delete.call_args_list, [call(KEY, "g1"), call(KEY, "g2")])
        self.assertTrue(logged(logs, "Delete system group : g1"))

    def test_delete_images_by_id(self):
        rm = make_manager()
        rm.client.image.listImages.return_value = [{"name": "i1", "id": 11}, {"name": "i2", "id": 12}]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_images()
        rm.client.image.listImages.assert_called_once_with(KEY)
        self.assertEqual(rm.client.image.delete.call_args_list, [call(KEY, 11), call(KEY, 12)])
        self.assertTrue(logged(logs, "Delete image : i1"))

    def test_delete_channel_repos_logs_fault_and_continues(self):
        rm = make_manager()
        sw = rm.client.channel.software
        sw.listUserRepos.return_value = [{"label": "a"}, {"label": "b"}]
        sw.removeRepo.side_effect = [xmlrpc.client.Fault(42, "in use"), 1]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_channel_repos()
        sw.listUserRepos.assert_called_once_with(KEY)
        self.assertEqual(sw.removeRepo.call_args_list, [call(KEY, "a"), call(KEY, "b")])
        self.assertTrue(logged(logs, "Failed to delete repository a (fault 42): in use"))
        self.assertTrue(logged(logs, "Delete repository : b"))

    def test_delete_channel_repos_other_errors_propagate(self):
        rm = make_manager()
        sw = rm.client.channel.software
        sw.listUserRepos.return_value = [{"label": "a"}, {"label": "b"}]
        sw.removeRepo.side_effect = ConnectionError("down")
        with self.assertRaises(ConnectionError):
            rm.delete_channel_repos()
        self.assertEqual(sw.removeRepo.call_count, 1)


class TestSaltKeys(unittest.TestCase):
    def test_accepted_and_pending_keys_are_deleted_unless_protected(self):
        rm = make_manager(["proxy"])
        rm.client.saltkey.acceptedList.return_value = ["a-proxy", "a-build", "a-sle"]
        rm.client.saltkey.pendingList.return_value = ["p-terminal", "p-sle"]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            rm.delete_salt_keys()
        rm.client.saltkey.acceptedList.assert_called_once_with(KEY)
        rm.client.saltkey.pendingList.assert_called_once_with(KEY)
        self.assertEqual(rm.client.saltkey.delete.call_args_list,
                         [call(KEY, "a-proxy"), call(KEY, "a-sle"), call(KEY, "p-sle")])
        self.assertTrue(logged(logs, "Delete remaining accepted key : a-sle"))

    def test_no_keys(self):
        rm = make_manager()
        rm.client.saltkey.acceptedList.return_value = []
        rm.client.saltkey.pendingList.return_value = []
        rm.delete_salt_keys()
        rm.client.saltkey.delete.assert_not_called()

    def test_delete_single_salt_key(self):
        rm = make_manager()
        rm.delete_salt_key("minion-1")
        rm.client.saltkey.delete.assert_called_once_with(KEY, "minion-1")


class TestImageProfiles(unittest.TestCase):
    def setUp(self):
        self.rm = make_manager()
        self.profile = self.rm.client.image.profile

    def test_deletes_listed_profiles_by_label(self):
        self.profile.listImageProfiles.side_effect = [[{"label": "p1"}, {"label": "p2"}], []]
        with self.assertLogs(api_module.logger, "INFO") as logs:
            self.rm.delete_image_profiles()
        self.assertEqual(self.profile.delete.call_args_list, [call(KEY, "p1"), call(KEY, "p2")])
        self.assertEqual(self.profile.listImageProfiles.call_args_list, [call(KEY), call(KEY)])
        self.assertTrue(logged(logs, "Delete image profile: p1"))

    def test_listing_failure_falls_back_to_retail_labels_with_warning(self):
        self.profile.listImageProfiles.side_effect = [Exception("serializer"), []]
        with self.assertLogs(api_module.logger, "WARNING") as logs:
            self.rm.delete_image_profiles()
        self.assertEqual(self.profile.delete.call_args_list, [call(KEY, label) for label in RETAIL_PROFILE_LABELS])
        self.assertTrue(logged(logs, "Failed to list image profiles, deleting the known retail profiles by label"))
        self.assertTrue(any("serializer" in line for line in logs.output))  # exc_info attached

    def test_retail_labels(self):
        self.assertEqual(RETAIL_PROFILE_LABELS, ["suse_os_image_15_sp6", "suse_os_image_15_sp7"])

    def test_no_warning_when_listing_works(self):
        self.profile.listImageProfiles.side_effect = [[{"label": "p1"}], []]
        with self.assertNoLogs(api_module.logger, "WARNING"):
            self.rm.delete_image_profiles()

    def test_fault_on_delete_is_logged_and_next_profile_is_tried(self):
        self.profile.listImageProfiles.side_effect = [[{"label": "p1"}, {"label": "p2"}], []]
        self.profile.delete.side_effect = [xmlrpc.client.Fault(7, "no such profile"), 1]
        with self.assertLogs(api_module.logger, "WARNING") as logs:
            self.rm.delete_image_profiles()
        self.assertEqual(self.profile.delete.call_count, 2)
        self.assertTrue(logged(logs, "Failed to delete profile p1 (fault 7): no such profile"))

    def test_other_delete_errors_propagate(self):
        self.profile.listImageProfiles.side_effect = [[{"label": "p1"}], []]
        self.profile.delete.side_effect = ConnectionError("down")
        with self.assertRaises(ConnectionError):
            self.rm.delete_image_profiles()

    def test_leftover_profiles_raise_listing_all_labels(self):
        self.profile.listImageProfiles.side_effect = [[{"label": "a"}], [{"label": "a"}, {"label": "b"}]]
        with self.assertRaises(RuntimeError) as ctx:
            self.rm.delete_image_profiles()
        self.assertEqual(str(ctx.exception), "Image profiles left: a, b")

    def test_final_listing_failure_propagates(self):
        self.profile.listImageProfiles.side_effect = [[], Exception("still broken")]
        with self.assertRaises(Exception) as ctx:
            self.rm.delete_image_profiles()
        self.assertEqual(str(ctx.exception), "still broken")

    def test_listing_failure_twice_propagates(self):
        self.profile.listImageProfiles.side_effect = [Exception("first"), Exception("second")]
        with self.assertRaises(Exception) as ctx:
            self.rm.delete_image_profiles()
        self.assertEqual(str(ctx.exception), "second")


class TestRun(unittest.TestCase):
    def test_full_cleanup_order(self):
        rm = make_manager()
        parent = MagicMock()
        names = ["delete_users", "delete_activation_keys", "delete_config_projects", "delete_software_channels",
                 "delete_systems", "delete_channel_repos", "delete_salt_keys"]
        for name in names:
            setattr(rm, name, getattr(parent, name))
        rm.run()
        self.assertEqual([c[0] for c in parent.mock_calls], names)

    def test_failure_stops_the_run(self):
        rm = make_manager()
        rm.delete_users = MagicMock()
        rm.delete_activation_keys = MagicMock(side_effect=RuntimeError("x"))
        rm.delete_config_projects = MagicMock()
        with self.assertRaises(RuntimeError):
            rm.run()
        rm.delete_config_projects.assert_not_called()

    def test_run_does_not_touch_groups_images_or_profiles(self):
        rm = make_manager()
        for name in ("delete_users", "delete_activation_keys", "delete_config_projects",
                     "delete_software_channels", "delete_systems", "delete_channel_repos", "delete_salt_keys"):
            setattr(rm, name, MagicMock())
        rm.run()
        rm.client.systemgroup.delete.assert_not_called()
        rm.client.image.delete.assert_not_called()
        rm.client.image.profile.delete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
