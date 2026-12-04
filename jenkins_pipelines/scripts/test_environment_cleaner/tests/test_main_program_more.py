"""Further unit tests for the TestEnvironmentCleaner main program. ResourceManager and SSHClientManager are mocked."""
import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

from test_environment_cleaner_program import TestEnvironmentCleaner as cleaner

MODULE = "test_environment_cleaner_program.TestEnvironmentCleaner"
URL = "mlm.example.org"

API_MODES = {
    "delete_users": "delete_users",
    "delete_activation_keys": "delete_activation_keys",
    "delete_config_projects": "delete_config_projects",
    "delete_software_channels": "delete_software_channels",
    "delete_systems": "delete_systems",
    "delete_repositories": "delete_channel_repos",
    "delete_salt_keys": "delete_salt_keys",
    "delete_system_groups": "delete_system_groups",
    "delete_images": "delete_images",
    "delete_image_profiles": "delete_image_profiles",
    "full_cleanup": "run",
}
ACTIONS = sorted(set(API_MODES.values()) | {"delete_system", "delete_salt_key"})


def logged(logs, text):
    """True when a captured record has exactly this message (not just a substring of it)."""
    return any(line.split(":", 2)[2].split("\n")[0] == text for line in logs.output)


class MainTestCase(unittest.TestCase):
    def setUp(self):
        for name in ("ResourceManager", "SSHClientManager"):
            patcher = patch(f"{MODULE}.{name}")
            setattr(self, name, patcher.start())
            self.addCleanup(patcher.stop)
        self.rm = self.ResourceManager.return_value
        self.rm.get_product_version.return_value = "5.2.1"
        self.ssh = self.SSHClientManager.return_value

    def run_main(self, *argv):
        with patch.object(sys, "argv", ["TestEnvironmentCleaner", *argv]):
            cleaner.main()


class TestArguments(MainTestCase):
    def parse_error(self, *argv):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as ctx:
            self.run_main(*argv)
        self.assertEqual(ctx.exception.code, 2)
        self.ResourceManager.assert_not_called()
        return err.getvalue()

    def test_url_is_required(self):
        self.assertIn("--url", self.parse_error("--mode", "delete_users"))

    def test_mode_is_required(self):
        self.assertIn("--mode", self.parse_error("--url", URL))

    def test_unknown_mode_rejected(self):
        self.assertIn("invalid choice", self.parse_error("--url", URL, "--mode", "format_disk"))

    def test_unknown_resource_rejected(self):
        self.assertIn("invalid choice", self.parse_error("--url", URL, "--mode", "delete_users",
                                                          "--default-resources-to-delete", "proxy", "monitoring"))

    def test_modes_list(self):
        self.assertEqual(len(cleaner.MODES), 17)
        self.assertEqual(set(cleaner.MODES), set(API_MODES) | {
            "delete_specific_system", "delete_salt_key", "delete_known_hosts", "update_custom_repositories",
            "delete_distributions", "update_terminal_mac_addresses"})

    def test_every_mode_is_accepted(self):
        for mode in cleaner.MODES:
            with self.subTest(mode=mode):
                self.run_main("--url", URL, "--mode", mode, "--controller_url", "c", "--hypervisor_url", "h")

    def test_url_is_passed_verbatim_to_resource_manager(self):
        self.run_main("--url", URL, "--mode", "delete_users")
        self.ResourceManager.assert_called_once_with(URL, [], [])

    def test_default_resources_mapping(self):
        self.run_main("--url", URL, "--mode", "delete_users", "--default-resources-to-delete",
                      "proxy", "monitoring-server", "build", "terminal")
        self.ResourceManager.assert_called_once_with(URL, ["proxy", "monitoring", "build", "terminal"], [])

    def test_default_resources_can_be_empty_flag(self):
        self.run_main("--url", URL, "--mode", "delete_users", "--default-resources-to-delete")
        self.ResourceManager.assert_called_once_with(URL, [], [])


class TestHelp(MainTestCase):
    def test_help_describes_the_program_and_every_option(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as ctx:
            self.run_main("--help")
        self.assertEqual(ctx.exception.code, 0)
        text = " ".join(out.getvalue().split())
        for expected in ("Manage Multi-Linux Manager API actions.",
                         "The URL of the Multi-Linux Manager XML-RPC API.",
                         "The mode of operation.",
                         "List of default modules to force deletion",
                         "The controller URL.",
                         "The terminal hypervisor URL.",
                         "System name to delete",
                         "non_MU_channels_tasks JSON file; its _channels_to_delete labels are removed by "
                         "delete_software_channels."):
            with self.subTest(expected=expected):
                self.assertRegex(text, r"(?<![A-Za-z])" + __import__("re").escape(expected) + r"(?![A-Za-z])")
        self.ResourceManager.assert_not_called()


class TestChannelsFile(MainTestCase):
    def write(self, content):
        fd, path = tempfile.mkstemp(suffix=".json")
        self.addCleanup(os.remove, path)
        with os.fdopen(fd, "w") as handle:
            handle.write(content)
        return path

    def test_channels_to_delete_are_read_from_file(self):
        path = self.write(json.dumps({
            "_channels_to_delete": ["a-custom", "b-child"],
            "_other": {"x": 1},
            "SLES": {"channels": ["x"]}}))
        self.run_main("--url", URL, "--mode", "delete_software_channels", "--non-mu-channels-file", path)
        self.ResourceManager.assert_called_once_with(URL, [], ["a-custom", "b-child"])

    def test_empty_channel_list(self):
        path = self.write('{"_channels_to_delete": []}')
        self.run_main("--url", URL, "--mode", "delete_software_channels", "--non-mu-channels-file", path)
        self.ResourceManager.assert_called_once_with(URL, [], [])

    def test_file_is_only_read_when_given(self):
        with patch(f"{MODULE}.open", create=True) as opened:
            self.run_main("--url", URL, "--mode", "delete_users")
        opened.assert_not_called()

    def test_missing_key_is_an_error(self):
        path = self.write('{"other": []}')
        with self.assertRaises(KeyError):
            self.run_main("--url", URL, "--mode", "delete_software_channels", "--non-mu-channels-file", path)
        self.ResourceManager.assert_not_called()

    def test_missing_file_is_an_error(self):
        with self.assertRaises(FileNotFoundError):
            self.run_main("--url", URL, "--mode", "delete_software_channels",
                          "--non-mu-channels-file", "/nonexistent/file.json")
        self.ResourceManager.assert_not_called()

    def test_invalid_json_is_an_error(self):
        path = self.write("{not json")
        with self.assertRaises(json.JSONDecodeError):
            self.run_main("--url", URL, "--mode", "delete_software_channels", "--non-mu-channels-file", path)

    def test_file_is_closed(self):
        path = self.write('{"_channels_to_delete": ["a"]}')
        handles = []
        real_open = open

        def spy(*args, **kwargs):
            handle = real_open(*args, **kwargs)
            handles.append(handle)
            return handle

        with patch(f"{MODULE}.open", spy, create=True):
            self.run_main("--url", URL, "--mode", "delete_software_channels", "--non-mu-channels-file", path)
        self.assertEqual(len(handles), 1)
        self.assertTrue(handles[0].closed)


class TestApiModes(MainTestCase):
    def test_each_mode_runs_exactly_its_action(self):
        for mode, method in API_MODES.items():
            with self.subTest(mode=mode):
                self.rm.reset_mock()
                self.run_main("--url", URL, "--mode", mode)
                getattr(self.rm, method).assert_called_once_with()
                for other in ACTIONS:
                    if other != method:
                        getattr(self.rm, other).assert_not_called()
                self.rm.get_session_key.assert_called_once_with()
                self.rm.logout_session.assert_called_once_with()
                self.SSHClientManager.assert_not_called()

    def test_call_order(self):
        for mode, method in API_MODES.items():
            with self.subTest(mode=mode):
                self.rm.reset_mock()
                self.run_main("--url", URL, "--mode", mode)
                self.assertEqual([c[0] for c in self.rm.mock_calls if not c[0].endswith("__bool__")],
                                 ["get_product_version", "get_session_key", method, "logout_session"])

    def test_specific_system_gets_name(self):
        self.run_main("--url", URL, "--mode", "delete_specific_system", "--system-to-delete", "sle15-minion")
        self.rm.delete_system.assert_called_once_with("sle15-minion")
        self.rm.delete_salt_key.assert_not_called()

    def test_salt_key_gets_name(self):
        self.run_main("--url", URL, "--mode", "delete_salt_key", "--system-to-delete", "sle15-minion")
        self.rm.delete_salt_key.assert_called_once_with("sle15-minion")
        self.rm.delete_system.assert_not_called()
        self.rm.logout_session.assert_called_once_with()

    def test_system_name_defaults_to_none(self):
        self.run_main("--url", URL, "--mode", "delete_specific_system")
        self.rm.delete_system.assert_called_once_with(None)

    def test_logout_even_when_action_fails_and_error_propagates(self):
        self.rm.delete_users.side_effect = RuntimeError("api down")
        with self.assertRaises(RuntimeError):
            self.run_main("--url", URL, "--mode", "delete_users")
        self.rm.logout_session.assert_called_once_with()

    def test_login_failure_means_no_action_and_no_logout(self):
        self.rm.get_session_key.side_effect = RuntimeError("bad credentials")
        with self.assertRaises(RuntimeError):
            self.run_main("--url", URL, "--mode", "delete_users")
        self.rm.delete_users.assert_not_called()
        self.rm.logout_session.assert_not_called()

    def test_product_version_failure_aborts_before_login(self):
        self.rm.get_product_version.side_effect = ConnectionError("unreachable")
        with self.assertRaises(ConnectionError):
            self.run_main("--url", URL, "--mode", "delete_users")
        self.rm.get_session_key.assert_not_called()

    def test_forced_resources_and_channels_reach_the_manager(self):
        self.run_main("--url", URL, "--mode", "full_cleanup", "--default-resources-to-delete", "proxy", "build")
        self.ResourceManager.assert_called_once_with(URL, ["proxy", "build"], [])
        self.rm.run.assert_called_once_with()


class TestSshModes(MainTestCase):
    def test_known_hosts_and_distributions(self):
        for mode in ("delete_known_hosts", "delete_distributions"):
            with self.subTest(mode=mode):
                self.SSHClientManager.reset_mock()
                self.rm.reset_mock()
                self.ssh.reset_mock()
                self.run_main("--url", URL, "--mode", mode)
                self.SSHClientManager.assert_called_once_with(url=URL, password="linux", product_version="5.2.1")
                getattr(self.ssh, mode).assert_called_once_with()
                self.assertEqual(len(self.ssh.method_calls), 1)
                self.rm.get_product_version.assert_called_once_with()
                self.rm.get_session_key.assert_not_called()
                self.rm.logout_session.assert_not_called()

    def test_update_custom_repositories_skips_version_lookup(self):
        self.run_main("--url", URL, "--mode", "update_custom_repositories")
        self.rm.get_product_version.assert_not_called()
        self.SSHClientManager.assert_called_once_with(url=URL, password="linux", product_version=5.2)
        self.ssh.update_custom_repositories.assert_called_once_with()
        self.rm.get_session_key.assert_not_called()

    def test_ssh_failure_propagates(self):
        self.ssh.delete_known_hosts.side_effect = RuntimeError("ssh down")
        with self.assertRaises(RuntimeError):
            self.run_main("--url", URL, "--mode", "delete_known_hosts")

    def test_unrecognized_mode_is_logged(self):
        with patch.object(cleaner, "MODES", cleaner.MODES + ["bogus"]):
            with self.assertLogs(cleaner.logger, "ERROR") as logs:
                self.run_main("--url", URL, "--mode", "bogus")
        self.assertTrue(logged(logs, "Mode 'bogus' is not recognized."))
        self.assertEqual(self.ssh.method_calls, [])


class TestUpdateTerminalMacAddresses(MainTestCase):
    def setUp(self):
        super().setUp()
        self.controller = MagicMock(name="controller")
        self.hypervisor = MagicMock(name="hypervisor")

        def factory(**kwargs):
            return self.controller if kwargs.get("password") == "linux" else self.hypervisor

        self.SSHClientManager.side_effect = factory
        self.args = ("--url", URL, "--mode", "update_terminal_mac_addresses",
                     "--controller_url", "controller.example.org", "--hypervisor_url", "hv.example.org")

    def test_sessions_are_created_with_expected_credentials(self):
        self.hypervisor.run_command.return_value = ""
        self.run_main(*self.args)
        self.assertEqual(self.SSHClientManager.call_args_list, [
            call(url="controller.example.org", password="linux"),
            call(url="hv.example.org", ssh_key_path="/home/jenkins/.ssh/id_ed25519.worker")])
        self.rm.get_session_key.assert_not_called()

    def test_no_terminals_means_no_updates(self):
        for output in ("", "  \n ", "\n"):
            with self.subTest(output=output):
                self.hypervisor.reset_mock()
                self.controller.reset_mock()
                self.hypervisor.run_command.return_value = output
                self.run_main(*self.args)
                self.hypervisor.run_command.assert_called_once()
                self.controller.run_command.assert_not_called()

    def test_virsh_list_command_uses_major_minor_version(self):
        for version, digits in (("5.2", "52"), ("5.2.1", "52"), ("5.1.9.9", "51"), ("5", "5")):
            with self.subTest(version=version):
                self.hypervisor.reset_mock()
                self.rm.get_product_version.return_value = version
                self.hypervisor.run_command.return_value = ""
                self.run_main(*self.args)
                self.hypervisor.run_command.assert_called_once_with(
                    f"virsh list | grep terminal | grep {digits} | awk '{{print $2}}'")

    def test_each_terminal_updates_controller_bashrc(self):
        outputs = {
            "virsh domiflist uyuni-52-sle15sp7-terminal-pxe | grep -v 'Interface' | awk '{print $5}'": "aa:bb:cc:dd:ee:01",
            "virsh domiflist uyuni-52-slesap-terminal-pxe | grep -v 'Interface' | awk '{print $5}'": "aa:bb:cc:dd:ee:02",
        }

        def hv(command):
            if command.startswith("virsh list"):
                return "uyuni-52-sle15sp7-terminal-pxe\nuyuni-52-slesap-terminal-pxe\n"
            return outputs[command]

        self.hypervisor.run_command.side_effect = hv
        self.run_main(*self.args)
        self.assertEqual(self.controller.run_command.call_args_list, [
            call("sed -i 's|^export TERMINAL_TERMINAL_MAC=\".*\"|export TERMINAL_TERMINAL_MAC=\"AA:BB:CC:DD:EE:01\"|' /root/.bashrc"),
            call("sed -i 's|^export TERMINAL_TERMINAL_MAC=\".*\"|export TERMINAL_TERMINAL_MAC=\"AA:BB:CC:DD:EE:02\"|' /root/.bashrc"),
        ])

    def test_environment_name_is_second_to_last_dash_part_upper_cased(self):
        macs = {"vm-52-sle15sp7-minion": "11:22", "vm-52-rocky9-minion": "33:44"}

        def hv(command):
            if command.startswith("virsh list"):
                return "vm-52-sle15sp7-minion\nvm-52-rocky9-minion"
            return macs[command.split()[2]]

        self.hypervisor.run_command.side_effect = hv
        self.run_main(*self.args)
        self.assertEqual(self.controller.run_command.call_args_list, [
            call("sed -i 's|^export SLE15SP7_TERMINAL_MAC=\".*\"|export SLE15SP7_TERMINAL_MAC=\"11:22\"|' /root/.bashrc"),
            call("sed -i 's|^export ROCKY9_TERMINAL_MAC=\".*\"|export ROCKY9_TERMINAL_MAC=\"33:44\"|' /root/.bashrc"),
        ])

    def test_domiflist_is_queried_per_terminal_in_order(self):
        def hv(command):
            if command.startswith("virsh list"):
                return "a-x-y\nb-x-y\nc-x-y"
            return "mac"

        self.hypervisor.run_command.side_effect = hv
        self.run_main(*self.args)
        queries = [c.args[0] for c in self.hypervisor.run_command.call_args_list[1:]]
        self.assertEqual(queries, [f"virsh domiflist {n}-x-y | grep -v 'Interface' | awk '{{print $5}}'"
                                   for n in "abc"])
        self.assertEqual(self.controller.run_command.call_count, 3)

    def test_debug_logging_of_terminals(self):
        def hv(command):
            return "vm-52-sle15sp7-minion" if command.startswith("virsh list") else "mac"

        self.hypervisor.run_command.side_effect = hv
        with self.assertLogs(cleaner.logger, "DEBUG") as logs:
            self.run_main(*self.args)
        self.assertTrue(logged(logs, "Terminal list: ['vm-52-sle15sp7-minion']"))
        self.assertTrue(logged(logs, "Updating the mac address to controller for SLE15SP7"))

    def test_hypervisor_failure_propagates(self):
        self.hypervisor.run_command.side_effect = RuntimeError("virsh failed")
        with self.assertRaises(RuntimeError):
            self.run_main(*self.args)
        self.controller.run_command.assert_not_called()

    def test_name_without_enough_dashes_is_an_error(self):
        self.hypervisor.run_command.return_value = "single"
        with self.assertRaises(IndexError):
            self.run_main(*self.args)


class TestAsScript(unittest.TestCase):
    def test_module_is_executable_with_main_guard(self):
        with open(cleaner.__file__) as source:
            text = source.read()
        self.assertIn('if __name__ == "__main__":\n    main()', text)


class TestEntryPointAndMissingAction(MainTestCase):
    def test_an_api_mode_without_an_action_is_logged_and_the_session_is_closed(self):
        # Every mode of the list has an action today; this is what happens if one is added without it
        self.rm.delete_users = None
        with self.assertLogs(level="ERROR") as logs:
            self.run_main("--url", URL, "--mode", "delete_users")
        self.assertTrue(logged(logs, "Mode 'delete_users' is not recognized."))
        self.rm.logout_session.assert_called_once_with()

    def test_the_script_runs_main_when_it_is_the_main_program(self):
        # The code under `if __name__ == "__main__"`, as `python3 TestEnvironmentCleaner.py ...` runs it
        with patch("test_environment_cleaner_api.ResourceManager") as resource_manager, \
                patch.object(sys, "argv", ["TestEnvironmentCleaner.py", "--url", URL, "--mode", "delete_users"]):
            runpy.run_path(cleaner.__file__, run_name="__main__")
        resource_manager.return_value.delete_users.assert_called_once_with()
        resource_manager.return_value.logout_session.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
