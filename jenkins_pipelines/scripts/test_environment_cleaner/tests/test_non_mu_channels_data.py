import json
import unittest
from pathlib import Path
from unittest.mock import MagicMock
from test_environment_cleaner_program.test_environment_cleaner_api import ResourceManager

DATA_DIR = Path(__file__).resolve().parents[2].parent / "data"
DATA_FILES = sorted(DATA_DIR.glob("non_MU_channels_tasks_*.json"))


class TestNonMuChannelsData(unittest.TestCase):
    def test_data_files_found(self):
        self.assertTrue(DATA_FILES, f"no non_MU_channels_tasks_*.json in {DATA_DIR}")

    def test_channels_to_delete_is_a_list_of_labels(self):
        for data_file in DATA_FILES:
            with self.subTest(file=data_file.name):
                channels = json.loads(data_file.read_text())["_channels_to_delete"]
                self.assertTrue(channels)
                self.assertTrue(all(isinstance(label, str) and label for label in channels))
                self.assertEqual(len(channels), len(set(channels)))

    def test_all_versions_delete_the_same_channels(self):
        # The cleanup job reads a single file for every version
        lists = {f.name: json.loads(f.read_text())["_channels_to_delete"] for f in DATA_FILES}
        self.assertEqual(len({tuple(sorted(v)) for v in lists.values()}), 1, lists)

    def test_listed_channels_are_deleted_by_the_cleaner(self):
        for data_file in DATA_FILES:
            channels = json.loads(data_file.read_text())["_channels_to_delete"]
            rm = ResourceManager("localhost", set(), channels)
            rm.client = MagicMock()
            rm.session_key = "k"
            rm.client.channel.listMyChannels.return_value = [{"label": c, "name": c} for c in channels]
            rm.client.channel.software.getDetails.return_value = {"parent_channel_label": "parent"}
            rm.delete_software_channels()
            deleted = [call.args[1] for call in rm.client.channel.software.delete.call_args_list]
            with self.subTest(file=data_file.name):
                self.assertCountEqual(deleted, channels)

    def test_unlisted_channel_is_kept(self):
        rm = ResourceManager("localhost", set(), ["listed-channel"])
        rm.client = MagicMock()
        rm.session_key = "k"
        rm.client.channel.listMyChannels.return_value = [{"label": "other-channel", "name": "Other"}]
        rm.delete_software_channels()
        rm.client.channel.software.delete.assert_not_called()


if __name__ == "__main__":
    unittest.main()
