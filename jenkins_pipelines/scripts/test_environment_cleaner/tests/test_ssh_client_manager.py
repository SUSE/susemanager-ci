"""Unit tests for SSHClientManager. paramiko is mocked entirely: no network, no real ssh."""
import unittest
from unittest.mock import MagicMock, call, patch

import paramiko

from test_environment_cleaner_program import test_environment_cleaner_ssh as ssh_module
from test_environment_cleaner_program.test_environment_cleaner_ssh import SSHClientManager

CLIENT_CLASS = "test_environment_cleaner_program.test_environment_cleaner_ssh.paramiko.SSHClient"
KNOWN_HOSTS = "rm /var/lib/containers/storage/volumes/var-salt/_data/.ssh/known_hosts"
DIST_CMD = "rm -rf /var/lib/containers/storage/volumes/srv-www/_data/distributions/*"
ISO_CMD = "rm -rf /var/lib/containers/storage/volumes/srv-www/_data/htdocs/pub/*iso"


def logged(logs, text):
    """True when a captured record has exactly this message (not just a substring of it)."""
    return any(line.split(":", 2)[2].split("\n")[0] == text for line in logs.output)


def make_channel(out=b"", err=b"", status=0):
    stdin, stdout, stderr = MagicMock(), MagicMock(), MagicMock()
    stdout.read.return_value = out
    stderr.read.return_value = err
    stdout.channel.recv_exit_status.return_value = status
    return stdin, stdout, stderr


class SSHTestCase(unittest.TestCase):
    def setUp(self):
        patcher = patch(CLIENT_CLASS)
        self.client_class = patcher.start()
        self.addCleanup(patcher.stop)
        self.client = self.client_class.return_value
        self.client.exec_command.side_effect = lambda cmd: make_channel(b"")


class TestInit(SSHTestCase):
    def test_defaults(self):
        m = SSHClientManager("host")
        self.assertEqual(m.url, "host")
        self.assertEqual(m.username, "root")
        self.assertIsNone(m.password)
        self.assertIsNone(m.ssh_key_path)
        self.assertEqual(m.port, 22)
        self.assertEqual(m.product_version, "5.2")
        self.assertIsNone(m._client)

    def test_explicit_values(self):
        m = SSHClientManager("h", username="u", password="p", ssh_key_path="/k", port=2222, product_version="5.1")
        self.assertEqual((m.url, m.username, m.password, m.ssh_key_path, m.port, m.product_version),
                         ("h", "u", "p", "/k", 2222, "5.1"))

    def test_constructor_does_not_connect(self):
        SSHClientManager("host", password="x")
        self.client_class.assert_not_called()


class TestConnect(SSHTestCase):
    def test_key_has_priority_over_password(self):
        m = SSHClientManager("h", username="u", password="pw", ssh_key_path="/key", port=2200)
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            m._connect()
        self.client.connect.assert_called_once_with("h", port=2200, username="u", key_filename="/key")
        self.assertIs(m._client, self.client)
        self.assertTrue(logged(logs, "Connecting to server at: h:2200"))
        self.assertTrue(logged(logs, "SSH connection using SSH key successful."))

    def test_password_connection(self):
        m = SSHClientManager("h", username="u", password="pw")
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            m._connect()
        self.client.connect.assert_called_once_with("h", port=22, username="u", password="pw")
        self.assertTrue(logged(logs, "SSH connection using password successful."))

    @unittest.expectedFailure
    def test_unknown_host_keys_are_not_accepted(self):
        # Known weakness (the CodeQL alerts py/paramiko-missing-host-key-validation): the manager sets AutoAddPolicy, so
        # an unknown host key is accepted silently and never checked against known_hosts. This is the test of the fix,
        # which is not made here: any other policy passes it (RejectPolicy, WarningPolicy). Remove the expectedFailure
        # with the fix.
        SSHClientManager("h", password="pw")._connect()
        self.client.set_missing_host_key_policy.assert_called_once()
        policy = self.client.set_missing_host_key_policy.call_args[0][0]
        self.assertNotIsInstance(policy, paramiko.AutoAddPolicy)

    def test_policy_set_before_connect(self):
        parent = MagicMock()
        parent.attach_mock(self.client.set_missing_host_key_policy, "policy")
        parent.attach_mock(self.client.connect, "connect")
        SSHClientManager("h", password="pw")._connect()
        self.assertEqual([c[0] for c in parent.mock_calls], ["policy", "connect"])

    def test_no_credentials_raises_value_error(self):
        m = SSHClientManager("h")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(ValueError) as ctx:
                m._connect()
        self.assertEqual(str(ctx.exception), "You must provide either an SSH key path or a password to connect.")
        self.client.connect.assert_not_called()
        self.assertTrue(logged(logs, "No SSH key or password provided for connection."))

    def test_empty_password_counts_as_missing(self):
        with self.assertRaises(ValueError):
            SSHClientManager("h", password="")._connect()

    def test_second_connect_reuses_client(self):
        m = SSHClientManager("h", password="pw")
        m._connect()
        m._connect()
        self.client_class.assert_called_once_with()
        self.client.connect.assert_called_once()

    def test_authentication_error_is_logged_and_reraised(self):
        self.client.connect.side_effect = paramiko.AuthenticationException("bad")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(paramiko.AuthenticationException):
                SSHClientManager("h", password="pw")._connect()
        self.assertTrue(logged(logs, "Authentication failed while connecting to the server."))

    def test_ssh_exception_is_logged_and_reraised(self):
        self.client.connect.side_effect = paramiko.SSHException("kex failed")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(paramiko.SSHException):
                SSHClientManager("h", password="pw")._connect()
        self.assertTrue(logged(logs, "SSH connection error: kex failed"))

    def test_generic_error_is_logged_and_reraised(self):
        self.client.connect.side_effect = OSError("no route")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(OSError):
                SSHClientManager("h", password="pw")._connect()
        self.assertTrue(logged(logs, "Unexpected exception during SSH connection: no route"))

    def test_authentication_error_not_reported_as_generic_ssh_error(self):
        # AuthenticationException is a subclass of SSHException: must hit its own branch first.
        self.client.connect.side_effect = paramiko.AuthenticationException("bad")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(paramiko.AuthenticationException):
                SSHClientManager("h", password="pw")._connect()
        self.assertFalse(any("SSH connection error" in line for line in logs.output))

    def test_failed_connect_leaves_no_half_open_client(self):
        self.client.connect.side_effect = paramiko.AuthenticationException("bad")
        m = SSHClientManager("h", password="pw")
        with self.assertRaises(paramiko.AuthenticationException):
            m._connect()
        self.assertIsNone(m._client)


class TestClose(SSHTestCase):
    def test_close_without_connection_is_a_noop(self):
        m = SSHClientManager("h", password="pw")
        with self.assertNoLogs(ssh_module.logger, "INFO"):
            m._close()
        self.client.close.assert_not_called()

    def test_close_closes_and_resets(self):
        m = SSHClientManager("h", password="pw")
        m._connect()
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            m._close()
        self.client.close.assert_called_once_with()
        self.assertIsNone(m._client)
        self.assertTrue(logged(logs, "SSH connection closed."))

    def test_reconnect_after_close_creates_new_client(self):
        m = SSHClientManager("h", password="pw")
        m._connect()
        m._close()
        m._connect()
        self.assertEqual(self.client_class.call_count, 2)


class TestRunCommand(SSHTestCase):
    def setUp(self):
        super().setUp()
        self.m = SSHClientManager("h", password="pw")

    def test_returns_stripped_stdout(self):
        channel = make_channel(out=b"  hello world\n\n")
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            result = self.m.run_command("echo hi")
        self.assertEqual(result, "hello world")
        self.client.exec_command.assert_called_once_with("echo hi")
        self.assertTrue(logged(logs, "Executing command: echo hi"))
        self.assertTrue(logged(logs, "Command output: hello world"))

    def test_connects_before_executing(self):
        self.m.run_command("x")
        self.client.connect.assert_called_once()

    def test_a_failed_command_returns_its_error_message(self):
        channel = make_channel(out=b"some output", err=b"  boom \n", status=1)
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            result = self.m.run_command("bad")
        self.assertEqual(result, "boom")
        self.assertTrue(logged(logs, "Command error: boom"))

    def test_a_failed_command_without_stderr_returns_its_output(self):
        channel = make_channel(out=b"rm: no such file\n", status=1)
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            self.assertEqual(self.m.run_command("bad"), "rm: no such file")
        self.assertTrue(logged(logs, "Command error: rm: no such file"))

    def test_a_command_that_worked_returns_stdout_when_it_also_wrote_to_stderr(self):
        # virsh warns on stderr and lists the VMs on stdout, with an exit status of 0
        channel = make_channel(out=b"vm-a\nvm-b\n", err=b" warning: something \n")
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            result = self.m.run_command("virsh list")
        self.assertEqual(result, "vm-a\nvm-b")
        self.assertTrue(logged(logs, "Command warning: warning: something"))
        self.assertFalse([line for line in logs.output if line.startswith("ERROR")])

    def test_whitespace_only_stderr_is_not_an_error(self):
        channel = make_channel(out=b"ok", err=b" \n")
        self.client.exec_command.side_effect = lambda cmd: channel
        self.assertEqual(self.m.run_command("c"), "ok")

    def test_empty_output(self):
        self.assertEqual(self.m.run_command("true"), "")

    def test_stdin_is_closed_after_success_and_error_output(self):
        for out, err in ((b"o", b""), (b"o", b"e")):
            channel = make_channel(out=out, err=err)
            self.client.exec_command.side_effect = lambda cmd, ch=channel: ch
            self.m.run_command("c")
            channel[0].close.assert_called_once_with()

    def test_output_decoded_as_text(self):
        channel = make_channel(out="café".encode())
        self.client.exec_command.side_effect = lambda cmd: channel
        self.assertEqual(self.m.run_command("c"), "café")

    def test_read_failure_is_logged_reraised_and_stdin_closed(self):
        channel = make_channel()
        channel[1].read.side_effect = OSError("channel dropped")
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(OSError):
                self.m.run_command("c")
        self.assertTrue(logged(logs, "Error while executing command: channel dropped"))
        channel[0].close.assert_called_once_with()

    def test_connection_failure_propagates(self):
        self.client.connect.side_effect = paramiko.AuthenticationException("bad")
        with self.assertRaises(paramiko.AuthenticationException):
            self.m.run_command("c")
        self.client.exec_command.assert_not_called()

    def test_exec_command_failure_surfaces_original_error(self):
        self.client.exec_command.side_effect = paramiko.SSHException("session closed")
        with self.assertRaises(paramiko.SSHException):
            self.m.run_command("c")


class TestCopyFile(SSHTestCase):
    def test_copy_uploads_and_closes_everything(self):
        m = SSHClientManager("h", password="pw")
        sftp = self.client.open_sftp.return_value
        with self.assertLogs(ssh_module.logger, "INFO") as logs:
            m._copy_file("/local/a", "/remote/b")
        sftp.put.assert_called_once_with("/local/a", "/remote/b")
        sftp.close.assert_called_once_with()
        self.client.close.assert_called_once_with()
        self.assertIsNone(m._client)
        self.assertTrue(logged(logs, "File /local/a copied to /remote/b on server h"))

    def test_put_failure_is_logged_reraised_and_connection_closed(self):
        m = SSHClientManager("h", password="pw")
        self.client.open_sftp.return_value.put.side_effect = IOError("disk full")
        with self.assertLogs(ssh_module.logger, "ERROR") as logs:
            with self.assertRaises(IOError):
                m._copy_file("/a", "/b")
        self.assertTrue(logged(logs, "Exception during file copy: disk full"))
        self.client.close.assert_called_once_with()
        self.assertIsNone(m._client)

    def test_connection_failure_is_logged_and_reraised(self):
        m = SSHClientManager("h")
        with self.assertLogs(ssh_module.logger, "ERROR"):
            with self.assertRaises(ValueError):
                m._copy_file("/a", "/b")
        self.client.open_sftp.assert_not_called()


class TestDeleteKnownHosts(SSHTestCase):
    def test_supported_versions_run_rm(self):
        for version in ("5.1", "5.2", "5.2.1", "5.1.3 beta"):
            with self.subTest(version=version):
                self.client.exec_command.reset_mock()
                m = SSHClientManager("h", password="pw", product_version=version)
                with self.assertLogs(ssh_module.logger, "INFO") as logs:
                    m.delete_known_hosts()
                self.client.exec_command.assert_called_once_with(KNOWN_HOSTS)
                self.assertTrue(logged(logs, "Known_hosts file cleaned up."))
                self.assertTrue(logged(logs, "Checking files before cleanup..."))
                self.assertIsNone(m._client)

    def test_unsupported_versions_only_warn(self):
        for version in ("5.0", "4.3", "uyuni", "", "15.2", "5"):
            with self.subTest(version=version):
                self.client.exec_command.reset_mock()
                m = SSHClientManager("h", password="pw", product_version=version)
                with self.assertLogs(ssh_module.logger, "WARNING") as logs:
                    m.delete_known_hosts()
                self.client.exec_command.assert_not_called()
                self.assertTrue(logged(logs, "Unsupported product version for known_hosts deletion: " + version))
                self.assertIsNone(m._client)

    def test_connection_closed_even_if_command_fails(self):
        m = SSHClientManager("h", password="pw")
        channel = make_channel()
        channel[1].read.side_effect = OSError("x")
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertRaises(OSError):
            m.delete_known_hosts()
        self.client.close.assert_called_once_with()
        self.assertIsNone(m._client)

    def test_connection_error_propagates(self):
        with self.assertRaises(ValueError):
            SSHClientManager("h", product_version="5.2").delete_known_hosts()


class TestDeleteDistributions(SSHTestCase):
    def test_supported_versions_run_both_commands_in_order(self):
        for version in ("5.1", "5.2", "5.2.0"):
            with self.subTest(version=version):
                self.client.exec_command.reset_mock()
                m = SSHClientManager("h", password="pw", product_version=version)
                with self.assertLogs(ssh_module.logger, "INFO") as logs:
                    m.delete_distributions()
                self.assertEqual(self.client.exec_command.call_args_list, [call(DIST_CMD), call(ISO_CMD)])
                self.assertTrue(logged(logs, "Distributions directories deleted."))
                self.assertIsNone(m._client)

    def test_unsupported_version_logs_error(self):
        for version in ("5.0", "uyuni", ""):
            with self.subTest(version=version):
                self.client.exec_command.reset_mock()
                m = SSHClientManager("h", password="pw", product_version=version)
                with self.assertLogs(ssh_module.logger, "ERROR") as logs:
                    m.delete_distributions()
                self.client.exec_command.assert_not_called()
                self.assertTrue(logged(logs, "Unsupported product product version: " + version))
                self.assertIsNone(m._client)

    def test_connection_closed_even_if_command_fails(self):
        m = SSHClientManager("h", password="pw")
        channel = make_channel()
        channel[1].read.side_effect = OSError("x")
        self.client.exec_command.side_effect = lambda cmd: channel
        with self.assertRaises(OSError):
            m.delete_distributions()
        self.client.close.assert_called_once_with()


class TestUpdateCustomRepositories(SSHTestCase):
    def test_copies_the_json_file(self):
        m = SSHClientManager("h", password="pw")
        with patch.object(m, "_copy_file") as copy_file, self.assertLogs(ssh_module.logger, "INFO") as logs:
            m.update_custom_repositories()
        copy_file.assert_called_once_with(
            "./custom_repositories.json",
            "/root/spacewalk/testsuite/features/upload_files/custom_repositories.json")
        self.assertTrue(logged(logs, "Custom repositories updated successfully."))
        self.assertTrue(logged(logs, "Copying file from ./custom_repositories.json to "
                                     "/root/spacewalk/testsuite/features/upload_files/custom_repositories.json"))

    def test_end_to_end_with_sftp(self):
        m = SSHClientManager("h", password="pw")
        m.update_custom_repositories()
        self.client.open_sftp.return_value.put.assert_called_once_with(
            "./custom_repositories.json",
            "/root/spacewalk/testsuite/features/upload_files/custom_repositories.json")

    def test_copy_failure_skips_success_message(self):
        m = SSHClientManager("h", password="pw")
        with patch.object(m, "_copy_file", side_effect=IOError("x")):
            with self.assertLogs(ssh_module.logger, "INFO") as logs:
                with self.assertRaises(IOError):
                    m.update_custom_repositories()
        self.assertFalse(any("updated successfully" in line for line in logs.output))


class TestExtractIpFromUrl(unittest.TestCase):
    def test_valid_urls(self):
        for url, expected in (("http://10.0.0.1/path", "10.0.0.1"),
                              ("https://192.168.1.20:8443/rpc", "192.168.1.20"),
                              ("ssh://1.2.3.4", "1.2.3.4"),
                              ("http://255.255.255.255", "255.255.255.255")):
            with self.subTest(url=url):
                self.assertEqual(SSHClientManager.extract_ip_from_url(url), expected)

    def test_missing_hostname(self):
        for url in ("", "no-scheme-path", "http://"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError) as ctx:
                    SSHClientManager.extract_ip_from_url(url)
                self.assertEqual(str(ctx.exception), "No hostname found in the provided URL.")

    def test_hostname_is_not_an_ip(self):
        for url in ("http://example.com", "http://1.2.3", "http://1.2.3.4.5", "http://a.1.2.3",
                    "http://1234.1.1.1", "http://1.1.1.1234"):
            with self.subTest(url=url):
                with self.assertRaises(ValueError) as ctx:
                    SSHClientManager.extract_ip_from_url(url)
                self.assertIn("Invalid IP address format in URL", str(ctx.exception))

    def test_can_be_called_on_instance(self):
        self.assertEqual(SSHClientManager("h").extract_ip_from_url("http://1.1.1.1"), "1.1.1.1")

    def test_the_limit_of_an_octet_is_255(self):
        self.assertEqual(SSHClientManager.extract_ip_from_url("http://255.255.255.255"), "255.255.255.255")
        for url in ("http://256.1.1.1", "http://1.256.1.1", "http://1.1.1.256"):
            with self.assertRaises(ValueError, msg=url):
                SSHClientManager.extract_ip_from_url(url)

    def test_out_of_range_octets_are_rejected(self):
        with self.assertRaises(ValueError):
            SSHClientManager.extract_ip_from_url("http://999.999.999.999")


if __name__ == "__main__":
    unittest.main()
