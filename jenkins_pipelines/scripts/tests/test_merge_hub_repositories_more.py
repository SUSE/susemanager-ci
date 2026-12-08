import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
import logging

current_dir = os.path.dirname(os.path.abspath(__file__))
target_module_path = os.path.abspath(os.path.join(current_dir, '..', 'json_generator'))
if target_module_path not in sys.path:
    sys.path.insert(0, target_module_path)

import merge_hub_repositories as m

SCRIPT = os.path.join(target_module_path, "merge_hub_repositories.py")
SLES = {"server": {"1": "s"}, "proxy": {"2": "p"}, "zeta_minion": {"9": "z"}, "alpha_minion": {"8": "a"}}
MICRO = {"server": {"3": "ms"}, "proxy": {"4": "mp"}, "zeta_minion": {"9": "z"}, "alpha_minion": {"8": "a"}}


class TestMergeMore(unittest.TestCase):

    def test_split_keys(self):
        self.assertEqual(m.SPLIT_KEYS, ("server", "proxy"))

    def test_inputs_are_not_modified(self):
        sles, micro = json.loads(json.dumps(SLES)), json.loads(json.dumps(MICRO))
        m.merge(sles, micro)
        self.assertEqual((sles, micro), (SLES, MICRO))

    def test_empty_inputs(self):
        self.assertEqual(m.merge({}, {}), {})

    def test_micro_only_key_does_not_warn(self):
        with self.assertNoLogs(level="WARNING"):
            merged = m.merge({"server": {}}, {"extra_minion": {"1": "x"}})
        self.assertEqual(merged, {"server_non_transactional": {}, "extra_minion": {"1": "x"}})

    def test_equal_shared_key_does_not_warn(self):
        with self.assertNoLogs(level="WARNING"):
            m.merge(SLES, MICRO)

    def test_warning_message(self):
        with self.assertLogs(level="WARNING") as logs:
            m.merge({"a_minion": {"1": "x"}}, {"a_minion": {"1": "y"}})
        self.assertEqual(logs.records[0].getMessage(),
                         "a_minion differs between the sles and micro runs, keeping the micro one")
        self.assertEqual(logs.records[0].levelno, logging.WARNING)

    def test_server_only_in_micro_and_proxy_only_in_sles(self):
        merged = m.merge({"proxy": {"p": 1}}, {"server": {"s": 2}})
        self.assertEqual(merged, {"proxy_non_transactional": {"p": 1}, "server_transactional": {"s": 2}})

    def test_flat_keys_never_leak_from_micro(self):
        merged = m.merge({}, {"server": {"s": 1}, "proxy": {"p": 1}})
        self.assertEqual(set(merged), {"server_transactional", "proxy_transactional"})


class TestCli(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.paths = {n: os.path.join(self.tmp.name, f"{n}.json") for n in ("sles", "micro", "out")}
        for name, data in (("sles", SLES), ("micro", MICRO)):
            with open(self.paths[name], "w", encoding="utf-8") as f:
                json.dump(data, f)

    def args(self):
        return ["--sles", self.paths["sles"], "--micro", self.paths["micro"], "--output", self.paths["out"]]

    def test_output_is_indented_and_sorted(self):
        m.main(self.args())
        with open(self.paths["out"], encoding="utf-8") as f:
            text = f.read()
        self.assertEqual(text, json.dumps(m.merge(SLES, MICRO), indent=2, sort_keys=True))
        self.assertLess(text.index("alpha_minion"), text.index("zeta_minion"))

    def test_sles_and_micro_are_not_swapped(self):
        m.main(self.args())
        with open(self.paths["out"], encoding="utf-8") as f:
            merged = json.load(f)
        self.assertEqual(merged["server_non_transactional"], {"1": "s"})
        self.assertEqual(merged["server_transactional"], {"3": "ms"})

    def test_non_ascii_content_roundtrip(self):
        for name in ("sles", "micro"):
            with open(self.paths[name], "w", encoding="utf-8") as f:
                json.dump({"server": {"1": "café"}}, f, ensure_ascii=False)
        m.main(self.args())
        with open(self.paths["out"], "rb") as f:
            self.assertIn("caf\\u00e9".encode(), f.read())

    def test_missing_argument_exits_with_usage(self):
        for drop in ("--sles", "--micro", "--output"):
            argv = self.args()
            i = argv.index(drop)
            del argv[i:i + 2]
            with self.subTest(missing=drop):
                with contextlib.redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as ctx:
                    m.main(argv)
                self.assertEqual(ctx.exception.code, 2)
                self.assertIn(f"required: {drop}", err.getvalue())

    def test_missing_input_file_raises(self):
        os.remove(self.paths["sles"])
        with self.assertRaises(FileNotFoundError):
            m.main(self.args())
        self.assertFalse(os.path.exists(self.paths["out"]))

    def test_invalid_json_raises_and_writes_nothing(self):
        with open(self.paths["micro"], "w", encoding="utf-8") as f:
            f.write("{nope")
        with self.assertRaises(json.JSONDecodeError):
            m.main(self.args())
        self.assertFalse(os.path.exists(self.paths["out"]))

    def test_help(self):
        with contextlib.redirect_stdout(io.StringIO()) as out, self.assertRaises(SystemExit) as ctx:
            m.main(["--help"])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn("Merge the sles and micro", out.getvalue())

    def test_script_as_program_logs_warning_and_writes(self):
        with open(self.paths["micro"], "w", encoding="utf-8") as f:
            json.dump({**MICRO, "zeta_minion": {"9": "changed"}}, f)
        res = subprocess.run([sys.executable, SCRIPT] + self.args(), capture_output=True, text=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertRegex(res.stderr, r"\d{4}-\d\d-\d\d .* - WARNING - zeta_minion differs")
        with open(self.paths["out"], encoding="utf-8") as f:
            self.assertEqual(json.load(f)["zeta_minion"], {"9": "changed"})


class TestConflicts(unittest.TestCase):
    """merge_with_conflicts says which shared keys differ between the sles and the micro run."""

    def test_the_differing_keys_are_returned_sorted_and_the_micro_one_is_kept(self):
        sles = {"b_minion": {"1": "sles"}, "a_minion": {"1": "sles"}, "same": {"1": "x"}}
        micro = {"b_minion": {"1": "micro"}, "a_minion": {"1": "micro"}, "same": {"1": "x"}}
        with self.assertLogs(level="WARNING"):
            merged, conflicts = m.merge_with_conflicts(sles, micro)
        self.assertEqual(conflicts, ["a_minion", "b_minion"])
        self.assertEqual(merged["a_minion"], {"1": "micro"})

    def test_no_conflict_when_the_runs_agree_or_have_different_keys(self):
        _, conflicts = m.merge_with_conflicts({"a": {"1": "x"}}, {"a": {"1": "x"}, "b": {"2": "y"}})
        self.assertEqual(conflicts, [])


if __name__ == "__main__":
    unittest.main()
