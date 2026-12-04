import paramiko
import re
import logging
from urllib.parse import urlparse

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SSHClientManager:
    def __init__(self, url, username="root", password=None, ssh_key_path=None, port=22, product_version="5.2"):
        self.url = url
        self.username = username
        self.password = password
        self.ssh_key_path = ssh_key_path
        self.port = port
        self.product_version = product_version
        self._client = None

    def _connect(self):
        """Establishes an SSH connection to the server."""
        if not self._client:
            # self._client is set only when the connection worked: a failed one would be taken for a connected one
            client = paramiko.SSHClient()
            client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            try:
                logger.info(f"Connecting to server at: {self.url}:{self.port}")
                if self.ssh_key_path:
                    # Connect using the private key file
                    client.connect(self.url, port=self.port, username=self.username, key_filename=self.ssh_key_path)
                    logger.info("SSH connection using SSH key successful.")
                elif self.password:
                    # Connect using a password
                    client.connect(self.url, port=self.port, username=self.username, password=self.password)
                    logger.info("SSH connection using password successful.")
                else:
                    logger.error("No SSH key or password provided for connection.")
                    raise ValueError("You must provide either an SSH key path or a password to connect.")
            except paramiko.AuthenticationException:
                logger.error("Authentication failed while connecting to the server.")
                client.close()
                raise
            except paramiko.SSHException as ssh_exception:
                logger.error(f"SSH connection error: {ssh_exception}")
                client.close()
                raise
            except Exception as e:
                logger.error(f"Unexpected exception during SSH connection: {e}")
                client.close()
                raise
            self._client = client

    def _close(self):
        """Closes the SSH connection."""
        if self._client:
            self._client.close()
            self._client = None
            logger.info("SSH connection closed.")

    def run_command(self, command):
        """
        Runs a command on the remote server.

        :param command: Command to execute on the server.
        :return: Command output, or the error message when the command failed (exit status other than 0).
        """
        self._connect()
        stdin = None  # not set when exec_command raises: the finally below must not hide that error
        try:
            logger.info(f"Executing command: {command}")
            stdin, stdout, stderr = self._client.exec_command(command)
            output = stdout.read().decode().strip()
            error = stderr.read().decode().strip()

            if stdout.channel.recv_exit_status() != 0:
                message = error or output
                logger.error(f"Command error: {message}")
                return message
            if error:
                # A command that worked can still write to stderr (a warning): its output is what is returned
                logger.warning(f"Command warning: {error}")
            logger.info(f"Command output: {output}")
            return output
        except Exception as e:
            logger.error(f"Error while executing command: {e}")
            raise
        finally:
            if stdin is not None:
                stdin.close()

    def _copy_file(self, local_path, remote_path):
        """
        Copies a file to the remote server.

        :param local_path: Path of the local file to copy.
        :param remote_path: Destination path on the remote server.
        :return: Success message or error details.
        """
        try:
            self._connect()
            sftp = self._client.open_sftp()
            sftp.put(local_path, remote_path)
            sftp.close()
            logger.info(f"File {local_path} copied to {remote_path} on server {self.url}")
        except Exception as e:
            logger.error(f"Exception during file copy: {str(e)}")
            raise
        finally:
            self._close()

    def delete_known_hosts(self):
        """
        Deletes the known_hosts file based on the product version.
        """
        try:
            self._connect()
            if any(self.product_version.startswith(version) for version in ["5.1", "5.2"]):
                logger.info("Checking files before cleanup...")
                self.run_command("rm /var/lib/containers/storage/volumes/var-salt/_data/.ssh/known_hosts")
                logger.info("Known_hosts file cleaned up.")
            else:
                logger.warning(f"Unsupported product version for known_hosts deletion: {self.product_version}")
        finally:
            self._close()


    def delete_distributions(self):
        """
        Deletes distributions directories based on the product version.
        """
        try:
            self._connect()
            if any(self.product_version.startswith(version) for version in ["5.1", "5.2"]):
                self.run_command("rm -rf /var/lib/containers/storage/volumes/srv-www/_data/distributions/*")
                self.run_command("rm -rf /var/lib/containers/storage/volumes/srv-www/_data/htdocs/pub/*iso")
                logger.info("Distributions directories deleted.")
            else:
                logger.error(f"Unsupported product product version: {self.product_version}")
        finally:
            self._close()

    def update_custom_repositories(self):
        """
        Updates custom repositories by copying a configuration file to the server.
        """
        local_path = "./custom_repositories.json"
        remote_path = "/root/spacewalk/testsuite/features/upload_files/custom_repositories.json"
        logger.info(f"Copying file from {local_path} to {remote_path}")
        self._copy_file(local_path, remote_path)
        logger.info("Custom repositories updated successfully.")

    @staticmethod
    def extract_ip_from_url(url):
        """Extracts and validates the IP address from a URL."""
        parsed_url = urlparse(url)
        hostname = parsed_url.hostname

        if not hostname:
            raise ValueError("No hostname found in the provided URL.")

        ip_pattern = re.compile(r'(\d{1,3}\.){3}\d{1,3}')
        if ip_pattern.fullmatch(hostname) and all(int(octet) <= 255 for octet in hostname.split('.')):
            return hostname
        else:
            raise ValueError(f"Invalid IP address format in URL: {hostname}")
