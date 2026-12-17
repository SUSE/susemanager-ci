import contextlib
import io
import json
import os
import runpy
import sys
import tempfile
import unittest
from unittest.mock import patch

current_dir = os.path.dirname(os.path.abspath(__file__))
target_module_path = os.path.abspath(os.path.join(current_dir, '..', 'tf_vars_generator'))
if target_module_path not in sys.path:
    sys.path.insert(0, target_module_path)

import prepare_tfvars

# The file that was imported, not a path built from this folder: mutmut runs the tests on a copy with another layout
SCRIPT = prepare_tfvars.__file__

ENV_FILE = '''\
alice = {
  hypervisor = "hv-alice"
  pool = "pool-alice"
  bridge = "br-alice"
  additional_network = "10.0.0.0/24"
  mac = {
    controller = "aa:00:00:00:00:01"
    server = "aa:00:00:00:00:02"
    proxy = "aa:00:00:00:00:03"
    suse-client = "aa:00:00:00:00:04"
    suse-minion = "aa:00:00:00:00:05"
    suse-sshminion = "aa:00:00:00:00:06"
    rhlike-minion = "aa:00:00:00:00:07"
    deblike-minion = "aa:00:00:00:00:08"
    build-host = "aa:00:00:00:00:09"
    kvm-host = "aa:00:00:00:00:0a"
  }
}

bob = {
  hypervisor = "hv-bob"
  pool = "pool-bob"
  mac = {
    controller = "bb:00:00:00:00:01"
  }
}
'''


class TmpDirCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def write(self, name, content):
        path = os.path.join(self.tmp, name)
        with open(path, 'w') as f:
            f.write(content)
        return path


class TestHclKey(unittest.TestCase):
    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_top_level_is_never_quoted(self):
        self.assertEqual(self.gen.hcl_key("a-b c", top_level=True), "a-b c")

    def test_top_level_converts_to_str(self):
        self.assertEqual(self.gen.hcl_key(12, top_level=True), "12")

    def test_identifier_stays_bare(self):
        for key in ("abc", "_abc", "A1_b2", "a", "_"):
            self.assertEqual(self.gen.hcl_key(key), key)

    def test_non_identifier_gets_quoted(self):
        for key in ("a-b", "1abc", "a b", "a.b", "", "ab!", "!ab", "a/b"):
            self.assertEqual(self.gen.hcl_key(key), f'"{key}"')

    def test_non_str_key_is_converted(self):
        self.assertEqual(self.gen.hcl_key(46932), '"46932"')

    def test_quotes_and_backslashes_are_escaped(self):
        self.assertEqual(self.gen.hcl_key('a"b'), '"a\\"b"')
        self.assertEqual(self.gen.hcl_key('a\\b'), '"a\\\\b"')
        self.assertEqual(self.gen.hcl_key('a\\"b'), '"a\\\\\\"b"')


class TestToHcl(unittest.TestCase):
    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_scalars(self):
        self.assertEqual(self.gen.to_hcl(1.5), "1.5")
        self.assertEqual(self.gen.to_hcl(0), "0")
        self.assertEqual(self.gen.to_hcl(""), '""')

    def test_bool_is_not_rendered_as_number(self):
        self.assertEqual(self.gen.to_hcl(True), "true")
        self.assertEqual(self.gen.to_hcl([True, False, 1, 0]), "[true, false, 1, 0]")

    def test_string_escaping(self):
        self.assertEqual(self.gen.to_hcl('a"b'), '"a\\"b"')
        self.assertEqual(self.gen.to_hcl('a\\b'), '"a\\\\b"')
        self.assertEqual(self.gen.to_hcl('\\"'), '"\\\\\\""')

    def test_empty_containers(self):
        self.assertEqual(self.gen.to_hcl([]), "[]")
        self.assertEqual(self.gen.to_hcl({}), "")

    def test_list_of_mixed_values(self):
        self.assertEqual(self.gen.to_hcl(["a", None, 3, True, ["x"]]), '["a", null, 3, true, ["x"]]')

    def test_list_of_one_item_has_no_separator(self):
        self.assertEqual(self.gen.to_hcl(["a"]), '["a"]')

    def test_top_level_keys_are_not_quoted(self):
        self.assertEqual(self.gen.to_hcl({"a-b": 1}), "a-b = 1")

    def test_nested_keys_are_quoted_when_needed(self):
        self.assertEqual(self.gen.to_hcl({"outer": {"a-b": 1, "ok": 2}}),
                         'outer = {\n  "a-b" = 1\n  ok = 2\n}')

    def test_indentation_of_deep_nesting(self):
        data = {"a": {"b": {"c": "v", "d": [1, 2]}, "e": None}, "f": False}
        expected = (
            'a = {\n'
            '  b = {\n'
            '    c = "v"\n'
            '    d = [1, 2]\n'
            '  }\n'
            '  e = null\n'
            '}\n'
            'f = false'
        )
        self.assertEqual(self.gen.to_hcl(data), expected)

    def test_indent_level_parameter(self):
        self.assertEqual(self.gen.to_hcl({"k": "v"}, indent_level=2), '    k = "v"')

    def test_empty_nested_dict(self):
        self.assertEqual(self.gen.to_hcl({"a": {}}), "a = {\n\n}")

    def test_dict_inside_list_is_valid_hcl(self):
        text = self.gen.to_hcl({"l": [{"a": 1}]})
        self.assertEqual(text, "l = [{ a = 1 }]")
        self.assertEqual(prepare_tfvars.hcl2.loads(text)["l"], [{"a": 1}])

    def test_objects_in_lists_are_read_back_whatever_they_hold(self):
        data = {"l": [{"a-b": "x\"y", "n": {"deep": [1, {"k": True}]}, "e": {}}, "plain", [{"z": None}]]}
        text = self.gen.to_hcl(data)
        # (python-hcl2 8 keeps the quotes of keys and strings: the script strips them the same way when it reads a file)
        read = self.gen._normalize_hcl_value(prepare_tfvars.hcl2.loads(text)["l"])
        self.assertEqual(read[0]["a-b"], 'x"y')
        self.assertEqual(read[0]["n"]["deep"][1], {"k": True})
        self.assertEqual(read[0]["e"], {})
        self.assertEqual(read[1:], ["plain", [{"z": None}]])

    def test_an_empty_object_in_a_list_is_written_without_spaces(self):
        self.assertEqual(self.gen.to_hcl({"l": [{}]}), "l = [{}]")
        self.assertEqual(self.gen.to_hcl({"l": [{"a": {}}]}), "l = [{ a = {} }]")

    def test_a_key_that_ends_with_a_new_line_is_quoted_and_escaped(self):
        # A quoted HCL string cannot span lines: the line feed is written as \n
        self.assertEqual(self.gen.hcl_key("abc\n"), '"abc\\n"')
        self.assertEqual(self.gen.hcl_key("abc"), "abc")

    def test_escapes_of_a_file_are_read_as_what_they_mean_and_written_back_the_same(self):
        # python-hcl2 keeps \\n as two characters: merge + save must not turn \\n into \\\\n
        path = os.path.join(tempfile.mkdtemp(), "in.tfvars")
        with open(path, "w") as f:
            f.write('a = "x\\ny\\tz"\nb = "q\\"r\\\\s"\nm = {\n  "k\\nj" = "v"\n}\n')
        self.gen.merge_files([path])
        self.assertEqual(self.gen.data, {"a": "x\ny\tz", "b": 'q"r\\s', "m": {"k\nj": "v"}})
        self.assertEqual(self.gen.to_hcl(self.gen.data), 'a = "x\\ny\\tz"\nb = "q\\"r\\\\s"\nm = {\n  "k\\nj" = "v"\n}')

    def test_line_feeds_carriage_returns_and_tabs_are_escaped_and_read_back(self):
        data = {"top": {"k\ney": "line1\nline2\r\tend", "tab\tkey": "v"}}
        text = self.gen.to_hcl(data)
        self.assertNotIn("\n\n", text.replace("}\n", ""))
        self.assertEqual(self.gen.hcl_string("a\nb\rc\td"), "a\\nb\\rc\\td")
        read = self.gen._normalize_hcl_value(prepare_tfvars.hcl2.loads(text)["top"])
        self.assertEqual(read, {"k\ney": "line1\nline2\r\tend", "tab\tkey": "v"})

    def test_list_values_in_dict_stay_inline(self):
        self.assertEqual(self.gen.to_hcl({"a": ["x", "y"]}), 'a = ["x", "y"]')


class TestUserIsNotARegex(TmpDirCase):
    def test_a_dot_in_the_user_is_a_dot(self):
        gen = prepare_tfvars.TfvarsGenerator()
        path = self.write("env.tf", 'axb = {\n  mac = { server = "aa:aa" }\n}\n')
        with self.assertRaises(ValueError):
            gen.parse_env_reference_file(path, "a.b")
        path = self.write("env2.tf", 'a.b = {\n  mac = { server = "bb:bb" }\n}\n')
        self.assertEqual(gen.parse_env_reference_file(path, "a.b")[0], {"server": "bb:bb"})

    def test_a_user_with_regex_characters_does_not_raise_an_error(self):
        gen = prepare_tfvars.TfvarsGenerator()
        path = self.write("env.tf", 'alice = {\n}\n')
        with self.assertRaises(ValueError):
            gen.parse_env_reference_file(path, "a(b")


class TestParseEnvReferenceFile(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.gen = prepare_tfvars.TfvarsGenerator()
        self.path = self.write("env.tf", ENV_FILE)

    def test_full_user(self):
        macs, core = self.gen.parse_env_reference_file(self.path, "alice")
        self.assertEqual(macs, {
            "controller": "aa:00:00:00:00:01",
            "server": "aa:00:00:00:00:02",
            "proxy": "aa:00:00:00:00:03",
            "suse-client": "aa:00:00:00:00:04",
            "suse-minion": "aa:00:00:00:00:05",
            "suse-sshminion": "aa:00:00:00:00:06",
            "rhlike-minion": "aa:00:00:00:00:07",
            "deblike-minion": "aa:00:00:00:00:08",
            "build-host": "aa:00:00:00:00:09",
            "kvm-host": "aa:00:00:00:00:0a",
        })
        self.assertEqual(core, {
            "hypervisor": "hv-alice",
            "pool": "pool-alice",
            "bridge": "br-alice",
            "additional_network": "10.0.0.0/24",
        })

    def test_other_user_is_isolated_and_missing_keys_are_absent(self):
        macs, core = self.gen.parse_env_reference_file(self.path, "bob")
        self.assertEqual(macs, {"controller": "bb:00:00:00:00:01"})
        self.assertEqual(core, {"hypervisor": "hv-bob", "pool": "pool-bob"})

    def test_unknown_user(self):
        with self.assertRaises(ValueError) as ctx:
            self.gen.parse_env_reference_file(self.path, "carol")
        self.assertEqual(str(ctx.exception), f"User 'carol' not found in {self.path}")

    def test_user_must_start_a_line(self):
        path = self.write("e2.tf", 'x_alice = {\n pool = "p"\n}\n')
        with self.assertRaises(ValueError):
            self.gen.parse_env_reference_file(path, "alice")

    def test_user_must_be_complete_name(self):
        path = self.write("e3.tf", 'alice2 = {\n pool = "p"\n}\n')
        with self.assertRaises(ValueError):
            self.gen.parse_env_reference_file(path, "alice")

    def test_indented_user_and_loose_spacing(self):
        path = self.write("e4.tf", '   alice  =  {\n pool = "p1"\n}\n')
        _, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(core, {"pool": "p1"})

    def test_user_on_non_first_line(self):
        path = self.write("e5.tf", 'other = {\n pool = "p0"\n}\nalice = {\n pool = "p1"\n}\n')
        _, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(core, {"pool": "p1"})

    def test_block_ends_at_matching_brace(self):
        # keys after the block of the user belong to somebody else
        path = self.write("e6.tf", 'alice = {\n pool = "p1"\n mac = {\n  a = "m"\n }\n}\nbridge = "late"\n')
        macs, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(core, {"pool": "p1"})
        self.assertEqual(macs, {"a": "m"})

    def test_nested_braces_do_not_end_block_early(self):
        path = self.write(
            "e7.tf",
            'alice = {\n mac = {\n  a = "m1"\n }\n extra = {\n  x = 1\n }\n bridge = "br"\n}\n')
        macs, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(macs, {"a": "m1"})
        self.assertEqual(core, {"bridge": "br"})

    def test_unterminated_block_reads_to_end(self):
        path = self.write("e8.tf", 'alice = {\n pool = "p1"\n')
        _, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(core, {"pool": "p1"})

    def test_no_mac_block(self):
        path = self.write("e9.tf", 'alice = {\n pool = "p1"\n}\n')
        macs, _ = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(macs, {})

    def test_mac_entries_may_share_a_line(self):
        path = self.write("e10.tf", 'alice = {\n mac = { a = "1" b-c = "2" }\n}\n')
        macs, _ = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(macs, {"a": "1", "b-c": "2"})

    def test_mac_without_spaces(self):
        path = self.write("e11.tf", 'alice={\nmac={\na="1"\n}\npool="p"\n}\n')
        macs, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(macs, {"a": "1"})
        self.assertEqual(core, {"pool": "p"})

    def test_empty_value_is_ignored(self):
        path = self.write("e12.tf", 'alice = {\n pool = ""\n bridge = "b"\n}\n')
        _, core = self.gen.parse_env_reference_file(path, "alice")
        self.assertEqual(core, {"bridge": "b"})

    def test_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            self.gen.parse_env_reference_file(os.path.join(self.tmp, "nope"), "alice")


class TestGenerateBaseConfig(unittest.TestCase):
    MACS = {
        "controller": "c", "server": "s", "proxy": "p",
        "suse-client": "m1", "suse-minion": "m2", "suse-sshminion": "m3",
        "rhlike-minion": "m4", "deblike-minion": "m5", "build-host": "m6", "kvm-host": "m7",
    }
    CORE = {"pool": "pl", "bridge": "br", "additional_network": "an", "hypervisor": "hv"}

    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_all_slots_and_fixed_parts(self):
        params = {
            "base_os": "sles", "product_version": "5.2-nightly",
            "minion1": "t1", "minion2": "t2", "minion3": "t3", "minion4": "t4",
            "minion5": "t5", "minion6": "t6", "minion7": "t7",
        }
        self.gen.generate_base_config("alice", self.MACS, self.CORE, params)
        self.assertEqual(self.gen.data, {
            "ENVIRONMENT_CONFIGURATION": {
                "controller": {"mac": "c", "name": "controller"},
                "server_containerized": {"mac": "s", "name": "server", "image": "sles"},
                "proxy_containerized": {"mac": "p", "name": "proxy", "image": "sles"},
                "product_version": "5.2-nightly",
                "name_prefix": "alice-",
                "t1": {"mac": "m1", "name": "minion1"},
                "t2": {"mac": "m2", "name": "minion2"},
                "t3": {"mac": "m3", "name": "minion3"},
                "t4": {"mac": "m4", "name": "minion4"},
                "t5": {"mac": "m5", "name": "minion5"},
                "t6": {"mac": "m6", "name": "minion6"},
                "t7": {"mac": "m7", "name": "minion7"},
            },
            "LOCATION": "prg2",
            "BASE_CONFIGURATIONS": {"base_core": {
                "pool": "pl", "bridge": "br", "additional_network": "an", "hypervisor": "hv"}},
        })

    def test_defaults_when_params_are_absent(self):
        self.gen.generate_base_config("u", self.MACS, self.CORE, {})
        env = self.gen.data["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(env["server_containerized"]["image"], "slmicro61o")
        self.assertEqual(env["proxy_containerized"]["image"], "slmicro61o")
        self.assertEqual(env["product_version"], "5.1-released")
        self.assertEqual(set(env), {"controller", "server_containerized", "proxy_containerized",
                                    "product_version", "name_prefix"})

    def test_missing_macs_and_core_info(self):
        self.gen.generate_base_config("u", {}, {}, {"minion1": "t1"})
        env = self.gen.data["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(env["controller"]["mac"], "MISSING")
        self.assertEqual(env["server_containerized"]["mac"], "MISSING")
        self.assertEqual(env["proxy_containerized"]["mac"], "MISSING")
        self.assertEqual(env["t1"], {"mac": "MISSING_MAC", "name": "minion1"})
        self.assertEqual(self.gen.data["BASE_CONFIGURATIONS"]["base_core"],
                         {"pool": "MISSING", "bridge": "MISSING",
                          "additional_network": "MISSING", "hypervisor": "MISSING"})

    def test_unset_minion_values_are_skipped(self):
        params = {"minion1": "", "minion2": "   ", "minion3": "null", "minion4": None,
                  "minion5": "keep"}
        self.gen.generate_base_config("u", self.MACS, self.CORE, params)
        env = self.gen.data["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(set(env) - {"controller", "server_containerized", "proxy_containerized",
                                     "product_version", "name_prefix"}, {"keep"})

    def test_minion_value_is_used_verbatim(self):
        self.gen.generate_base_config("u", self.MACS, self.CORE, {"minion1": " x "})
        self.assertIn(" x ", self.gen.data["ENVIRONMENT_CONFIGURATION"])

    def test_overwrites_previous_data(self):
        self.gen.data["LOCATION"] = "old"
        self.gen.generate_base_config("u", self.MACS, self.CORE, {})
        self.assertEqual(self.gen.data["LOCATION"], "prg2")


class TestNormalizeHclValue(unittest.TestCase):
    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_plain_string_is_untouched(self):
        self.assertEqual(self.gen._normalize_hcl_value("foo"), "foo")

    def test_quoted_string_is_unwrapped(self):
        self.assertEqual(self.gen._normalize_hcl_value('"foo"'), "foo")

    def test_empty_quoted_string(self):
        self.assertEqual(self.gen._normalize_hcl_value('""'), "")

    def test_single_quote_character_is_untouched(self):
        self.assertEqual(self.gen._normalize_hcl_value('"'), '"')

    def test_only_one_side_quoted_is_untouched(self):
        self.assertEqual(self.gen._normalize_hcl_value('"foo'), '"foo')
        self.assertEqual(self.gen._normalize_hcl_value('foo"'), 'foo"')

    def test_only_outer_quotes_are_removed(self):
        self.assertEqual(self.gen._normalize_hcl_value('""foo""'), '"foo"')

    def test_escapes_are_resolved(self):
        self.assertEqual(self.gen._normalize_hcl_value(r'"a\"b"'), 'a"b')
        self.assertEqual(self.gen._normalize_hcl_value(r'"a\\b"'), 'a\\b')

    def test_escaped_backslash_before_quote(self):
        self.assertEqual(self.gen._normalize_hcl_value(r'"a\\\"b"'), 'a\\"b')

    def test_dict_keys_and_values(self):
        self.assertEqual(self.gen._normalize_hcl_value({'"k"': '"v"', 'p': '"x"'}),
                         {"k": "v", "p": "x"})

    def test_nested_structures(self):
        value = {"a": ['"x"', {'"y"': ['"z"']}]}
        self.assertEqual(self.gen._normalize_hcl_value(value), {"a": ["x", {"y": ["z"]}]})

    def test_other_types_pass_through(self):
        for v in (1, 2.5, True, None):
            self.assertIs(self.gen._normalize_hcl_value(v), v)

    def test_list(self):
        self.assertEqual(self.gen._normalize_hcl_value(['"a"', "b", 3]), ["a", "b", 3])


class TestMergeFiles(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_deep_merge_overrides_single_fields_and_skips_unknown_resources(self):
        base = self.write("base.tfvars", '''
ENVIRONMENT_CONFIGURATION = {
  server = { mac = "aa", memory = 1 }
  name_prefix = "nightly-"
}
BASE_CONFIGURATIONS = { base_core = { pool = "ssd", images = ["x"] } }
''')
        overlay = self.write("overlay.tfvars", '''
ENVIRONMENT_CONFIGURATION = {
  server = { mac = "bb" }
  other_minion = { mac = "cc" }
  name_prefix = "me-"
}
BASE_CONFIGURATIONS = { base_core = { pool = "mine" } }
''')
        self.gen.merge_files([base, overlay], deep=True)
        self.assertEqual(self.gen.data['ENVIRONMENT_CONFIGURATION'],
                         {'server': {'mac': 'bb', 'memory': 1}, 'name_prefix': 'me-'})
        self.assertEqual(self.gen.data['BASE_CONFIGURATIONS'], {'base_core': {'pool': 'mine', 'images': ['x']}})

    def test_scalars_maps_and_lists_from_real_hcl(self):
        path = self.write("a.tfvars", '''
# comment
LOCATION = "fr" # trailing
FLAG = true
COUNT = 3
NAMES = ["a", "b"]
MAP = {
  key = "value"
  "46932" = "x"
}
''')
        self.gen.merge_files([path])
        self.assertEqual(self.gen.data, {
            "LOCATION": "fr", "FLAG": True, "COUNT": 3, "NAMES": ["a", "b"],
            "MAP": {"key": "value", "46932": "x"},
        })

    def test_comment_metadata_keys_are_dropped(self):
        path = self.write("a.tfvars", '# hi\nA = "1"\n')
        self.gen.merge_files([path])
        self.assertEqual(list(self.gen.data), ["A"])

    def test_dunder_keys_skipped_but_single_underscore_kept(self):
        content = {"__x__": 1, "_y": 2, "z": 3}
        with patch("prepare_tfvars.hcl2.load", return_value=content):
            self.gen.merge_files([self.write("a", "")])
        self.assertEqual(self.gen.data, {"_y": 2, "z": 3})

    def test_single_dict_in_list_is_unwrapped(self):
        with patch("prepare_tfvars.hcl2.load", return_value={"K": [{'"a"': '"b"'}]}):
            self.gen.merge_files([self.write("a", "")])
        self.assertEqual(self.gen.data, {"K": {"a": "b"}})

    def test_other_lists_are_kept(self):
        content = {"A": [{"a": 1}, {"b": 2}], "B": ["x"], "C": [], "D": [[1]]}
        with patch("prepare_tfvars.hcl2.load", return_value=content):
            self.gen.merge_files([self.write("a", "")])
        self.assertEqual(self.gen.data, content)

    def test_environment_configuration_is_merged_into_existing(self):
        self.gen.data["ENVIRONMENT_CONFIGURATION"] = {"keep": 1, "over": "old"}
        path = self.write("a.tfvars", 'ENVIRONMENT_CONFIGURATION = {\n over = "new"\n added = "x"\n}\n')
        self.gen.merge_files([path])
        self.assertEqual(self.gen.data["ENVIRONMENT_CONFIGURATION"],
                         {"keep": 1, "over": "new", "added": "x"})

    def test_environment_configuration_is_set_when_absent(self):
        path = self.write("a.tfvars", 'ENVIRONMENT_CONFIGURATION = {\n a = "x"\n}\n')
        self.gen.merge_files([path])
        self.assertEqual(self.gen.data, {"ENVIRONMENT_CONFIGURATION": {"a": "x"}})

    def test_other_existing_keys_are_replaced_not_merged(self):
        self.gen.data["BASE"] = {"old": 1}
        path = self.write("a.tfvars", 'BASE = {\n new = 2\n}\n')
        self.gen.merge_files([path])
        self.assertEqual(self.gen.data["BASE"], {"new": 2})

    def test_later_files_win(self):
        p1 = self.write("1.tfvars", 'A = "1"\nB = "1"\n')
        p2 = self.write("2.tfvars", 'B = "2"\n')
        self.gen.merge_files([p1, p2])
        self.assertEqual(self.gen.data, {"A": "1", "B": "2"})

    def test_empty_entries_are_skipped(self):
        p1 = self.write("1.tfvars", 'A = "1"\n')
        self.gen.merge_files([None, "", p1])
        self.assertEqual(self.gen.data, {"A": "1"})

    def test_no_files(self):
        self.gen.merge_files([])
        self.assertEqual(self.gen.data, {})

    def test_missing_file_exits_with_1(self):
        with self.assertRaises(SystemExit) as ctx, self.assertLogs(prepare_tfvars.logger, "ERROR") as logs:
            self.gen.merge_files([os.path.join(self.tmp, "missing.tfvars")])
        self.assertEqual(ctx.exception.code, 1)
        self.assertIn("Failed to merge", logs.output[0])
        self.assertIn("missing.tfvars", logs.output[0])

    def test_invalid_hcl_exits_with_1(self):
        path = self.write("bad.tfvars", 'A = = = "\n')
        with self.assertRaises(SystemExit) as ctx, self.assertLogs(prepare_tfvars.logger, "ERROR"):
            self.gen.merge_files([path])
        self.assertEqual(ctx.exception.code, 1)

    def test_error_in_second_file_keeps_first_merged(self):
        p1 = self.write("1.tfvars", 'A = "1"\n')
        with self.assertRaises(SystemExit), self.assertLogs(prepare_tfvars.logger, "ERROR"):
            self.gen.merge_files([p1, os.path.join(self.tmp, "missing")])
        self.assertEqual(self.gen.data, {"A": "1"})


class TestInjectVariables(unittest.TestCase):
    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()

    def test_none_and_empty(self):
        self.gen.inject_variables(None)
        self.gen.inject_variables({})
        self.assertEqual(self.gen.data, {})

    def test_none_values_are_skipped_but_falsy_ones_kept(self):
        self.gen.inject_variables({"a": None, "b": "", "c": 0, "d": False, "e": "x"})
        self.assertEqual(self.gen.data, {"b": "", "c": 0, "d": False, "e": "x"})

    def test_overwrites_existing(self):
        self.gen.data["a"] = "old"
        self.gen.data["b"] = "keep"
        self.gen.inject_variables({"a": "new"})
        self.assertEqual(self.gen.data, {"a": "new", "b": "keep"})


class TestCleanResources(unittest.TestCase):
    def setUp(self):
        self.gen = prepare_tfvars.TfvarsGenerator()
        self.gen.data["ENVIRONMENT_CONFIGURATION"] = {
            "controller": 1, "server_containerized": 2, "name_prefix": "p",
            "proxy_containerized": 3, "sles_minion": 4, "suse_client": 5,
            "terminal_a": 6, "sles_buildhost": 7, "dhcp_dns": 8, "monitoring_server": 9,
            "product_version": "x",
        }

    def env(self):
        return self.gen.data["ENVIRONMENT_CONFIGURATION"]

    def test_without_environment_configuration_nothing_happens(self):
        gen = prepare_tfvars.TfvarsGenerator()
        gen.data["OTHER"] = 1
        gen.clean_resources(["x"], delete_all_unused=True)
        self.assertEqual(gen.data, {"OTHER": 1})

    def test_default_drops_minions_and_clients_only(self):
        self.gen.clean_resources([])
        self.assertEqual(set(self.env()), {
            "controller", "server_containerized", "name_prefix", "proxy_containerized",
            "terminal_a", "sles_buildhost", "dhcp_dns", "monitoring_server", "product_version"})

    def test_values_are_preserved(self):
        self.gen.clean_resources([])
        self.assertEqual(self.env()["controller"], 1)
        self.assertEqual(self.env()["product_version"], "x")

    def test_delete_all_drops_each_infrastructure_kind(self):
        self.gen.clean_resources([], delete_all_unused=True)
        self.assertEqual(set(self.env()), {"controller", "server_containerized",
                                           "name_prefix", "product_version"})

    def test_each_delete_all_exclusion_matches_by_substring(self):
        for name in ("terminal", "buildhost", "proxy", "dhcp_dns", "monitoring_server"):
            with self.subTest(name=name):
                self.gen.data["ENVIRONMENT_CONFIGURATION"] = {"pre_" + name + "_post": 1, "controller": 2}
                self.gen.clean_resources([], delete_all_unused=True)
                self.assertEqual(set(self.env()), {"controller"})
                self.gen.data["ENVIRONMENT_CONFIGURATION"] = {"pre_" + name + "_post": 1}
                self.gen.clean_resources([], delete_all_unused=False)
                self.assertEqual(set(self.env()), {"pre_" + name + "_post"})

    def test_base_exclusions_match_by_substring(self):
        self.gen.data["ENVIRONMENT_CONFIGURATION"] = {"xminionx": 1, "xclientx": 2, "other": 3}
        self.gen.clean_resources([])
        self.assertEqual(set(self.env()), {"other"})

    def test_keep_list_rescues_resources(self):
        self.gen.clean_resources(["sles_minion", "proxy_containerized"], delete_all_unused=True)
        self.assertEqual(set(self.env()), {"controller", "server_containerized", "name_prefix",
                                           "product_version", "sles_minion", "proxy_containerized"})

    def test_keep_list_unknown_names_are_not_created(self):
        self.gen.clean_resources(["does_not_exist"])
        self.assertNotIn("does_not_exist", self.env())

    def test_keep_list_may_be_any_iterable(self):
        self.gen.clean_resources(iter(["suse_client"]))
        self.assertIn("suse_client", self.env())

    def test_logs_retained_keys(self):
        with self.assertLogs(prepare_tfvars.logger, "INFO") as logs:
            self.gen.data["ENVIRONMENT_CONFIGURATION"] = {"controller": 1, "minion": 2}
            self.gen.clean_resources([])
        self.assertTrue(any("Retaining resources" in m and "controller" in m and "minion" not in m
                            for m in logs.output))


class TestSave(TmpDirCase):
    def setUp(self):
        super().setUp()
        self.gen = prepare_tfvars.TfvarsGenerator()

    def read(self, path):
        with open(path) as f:
            return f.read()

    def test_empty_data_writes_single_newline(self):
        out = os.path.join(self.tmp, "o.tfvars")
        self.gen.save(out)
        self.assertEqual(self.read(out), "\n")

    def test_blank_line_after_closing_brace_before_next_key(self):
        out = os.path.join(self.tmp, "o.tfvars")
        self.gen.data = {"A": {"x": 1}, "B": "v", "C": {"y": {"z": 2}}, "D": 1}
        self.gen.save(out)
        self.assertEqual(self.read(out),
                         'A = {\n  x = 1\n}\n\nB = "v"\n'
                         'C = {\n  y = {\n    z = 2\n  }\n}\n\nD = 1\n')

    def test_no_blank_line_before_non_word_characters(self):
        out = os.path.join(self.tmp, "o.tfvars")
        self.gen.data = {"A": {"x": {"y": 1}}}
        self.gen.save(out)
        self.assertEqual(self.read(out), 'A = {\n  x = {\n    y = 1\n  }\n}\n')

    def test_overwrites_existing_file(self):
        out = self.write("o.tfvars", "old content that is long\n" * 10)
        self.gen.data = {"A": 1}
        self.gen.save(out)
        self.assertEqual(self.read(out), "A = 1\n")

    def test_unwritable_path_raises(self):
        with self.assertRaises(OSError):
            self.gen.save(os.path.join(self.tmp, "no_dir", "o.tfvars"))

    def test_roundtrip_through_hcl2(self):
        import hcl2
        out = os.path.join(self.tmp, "o.tfvars")
        self.gen.data = {"A": "x\"y\\z", "B": {"k-1": "v", "n": 3}, "C": [1, 2], "D": True}
        self.gen.save(out)
        with open(out) as f:
            loaded = hcl2.load(f)
        merged = prepare_tfvars.TfvarsGenerator()
        merged.merge_files([out])
        self.assertEqual(merged.data, self.gen.data)
        self.assertIn("A", loaded)


class TestMain(TmpDirCase):
    """Runs the script as __main__, in process, with a patched argv."""

    def run_main(self, *args, expect_exit=None):
        argv = ["prepare_tfvars.py", *args]
        out = io.StringIO()
        code = None
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(io.StringIO()):
            try:
                runpy.run_path(SCRIPT, run_name="__main__")
            except SystemExit as e:
                code = e.code
        if expect_exit is not None:
            self.assertEqual(code, expect_exit, out.getvalue())
        return code, out.getvalue()

    def output_path(self):
        return os.path.join(self.tmp, "out.tfvars")

    def result(self):
        import hcl2
        gen = prepare_tfvars.TfvarsGenerator()
        gen.merge_files([self.output_path()])
        return gen.data

    def raw(self):
        with open(self.output_path()) as f:
            return f.read()

    def personal(self, *extra, user="alice"):
        env = self.write("env.tf", ENV_FILE)
        return self.run_main("--output", self.output_path(), "--env-file", env, "--user", user,
                             "--product-version", "5.2-released", "--base-os", "slmicro61o",
                             *extra)

    # --- argparse ---
    def test_output_is_required(self):
        code, _ = self.run_main()
        self.assertEqual(code, 2)

    def test_unknown_argument_is_rejected(self):
        code, _ = self.run_main("--output", self.output_path(), "--bogus")
        self.assertEqual(code, 2)

    def test_minimal_run_writes_empty_file(self):
        self.run_main("--output", self.output_path(), expect_exit=None)
        self.assertEqual(self.raw(), "\n")

    # --- personal BV ---
    def test_personal_bv(self):
        code, _ = self.personal("--minion1", "sles_minion", "--minion7", "kvm")
        self.assertIsNone(code)
        data = self.result()
        env = data["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(env["controller"], {"mac": "aa:00:00:00:00:01", "name": "controller"})
        self.assertEqual(env["server_containerized"],
                         {"mac": "aa:00:00:00:00:02", "name": "server", "image": "slmicro61o"})
        self.assertEqual(env["product_version"], "5.2-released")
        self.assertEqual(env["name_prefix"], "alice-")
        self.assertEqual(env["sles_minion"], {"mac": "aa:00:00:00:00:04", "name": "minion1"})
        self.assertEqual(env["kvm"], {"mac": "aa:00:00:00:00:0a", "name": "minion7"})
        self.assertEqual(data["LOCATION"], "prg2")
        self.assertEqual(data["BASE_CONFIGURATIONS"]["base_core"]["hypervisor"], "hv-alice")

    def test_personal_bv_all_seven_slots(self):
        args = []
        for i in range(1, 8):
            args += [f"--minion{i}", f"t{i}"]
        self.personal(*args)
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        for i in range(1, 8):
            self.assertEqual(env[f"t{i}"]["name"], f"minion{i}")

    def test_env_file_without_user_is_ignored(self):
        env = self.write("env.tf", ENV_FILE)
        self.run_main("--output", self.output_path(), "--env-file", env)
        self.assertEqual(self.raw(), "\n")

    def test_user_without_env_file_is_ignored(self):
        self.run_main("--output", self.output_path(), "--user", "alice", "--minion1", "x")
        self.assertEqual(self.raw(), "\n")

    def test_unknown_user_raises(self):
        with self.assertRaises(ValueError):
            self.personal(user="nobody")

    def test_duplicate_minions_exit_1(self):
        code, out = self.personal("--minion1", "same", "--minion5", "same")
        self.assertEqual(code, 1)
        self.assertIn("Error: Duplicate same", out)
        self.assertFalse(os.path.exists(self.output_path()))

    def test_duplicate_detected_in_last_slot(self):
        code, _ = self.personal("--minion6", "same", "--minion7", "same")
        self.assertEqual(code, 1)

    def test_duplicate_null_and_blank_are_fine(self):
        code, _ = self.personal("--minion1", "null", "--minion2", "null",
                                "--minion3", " ", "--minion4", " ")
        self.assertIsNone(code)
        self.assertTrue(os.path.exists(self.output_path()))

    def test_distinct_minions_are_fine(self):
        code, _ = self.personal("--minion1", "a", "--minion2", "b")
        self.assertIsNone(code)

    def test_duplicate_check_happens_only_with_env_file_and_user(self):
        code, _ = self.run_main("--output", self.output_path(), "--minion1", "x", "--minion2", "x")
        self.assertIsNone(code)

    # --- retail ---
    def test_deploy_retail_sets_defaults(self):
        code, out = self.personal("--deploy-retail")
        self.assertIsNone(code)
        self.assertIn("[INFO] Deploy Retail enabled. Setting defaults.", out)
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(env["sles15sp7_minion"], {"mac": "aa:00:00:00:00:04", "name": "minion1"})
        self.assertEqual(env["sles15sp7_buildhost"], {"mac": "aa:00:00:00:00:05", "name": "minion2"})

    def test_deploy_retail_keeps_other_minions(self):
        self.personal("--deploy-retail", "--minion3", "other")
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertIn("other", env)
        self.assertIn("sles15sp7_minion", env)

    def test_deploy_retail_conflicts_with_minion1(self):
        code, out = self.personal("--deploy-retail", "--minion1", "x")
        self.assertEqual(code, 1)
        self.assertIn("[ERROR] Retail Conflict", out)
        self.assertFalse(os.path.exists(self.output_path()))

    def test_deploy_retail_conflicts_with_minion2(self):
        code, out = self.personal("--deploy-retail", "--minion2", "x")
        self.assertEqual(code, 1)
        self.assertIn("[ERROR] Retail Conflict", out)

    def test_deploy_retail_ignores_blank_minions(self):
        code, _ = self.personal("--deploy-retail", "--minion1", "  ", "--minion2", "  ")
        self.assertIsNone(code)
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertIn("sles15sp7_minion", env)

    def test_deploy_retail_does_not_conflict_with_minion3(self):
        code, _ = self.personal("--deploy-retail", "--minion3", "x")
        self.assertIsNone(code)

    def test_deploy_retail_without_personal_bv_does_nothing(self):
        code, out = self.run_main("--output", self.output_path(), "--deploy-retail", "--minion1", "x")
        self.assertIsNone(code)
        self.assertNotIn("Deploy Retail", out)

    # --- merge / inject ---
    def test_merge_files(self):
        p1 = self.write("a.tfvars", 'LOCATION = "fr"\nX = "1"\n')
        p2 = self.write("b.tfvars", 'Y = "2"\n')
        self.run_main("--output", self.output_path(), "--merge-files", p1, p2)
        self.assertEqual(self.result(), {"LOCATION": "fr", "X": "1", "Y": "2"})

    def test_merge_overrides_personal_location(self):
        p1 = self.write("a.tfvars", 'LOCATION = "fr"\n')
        self.personal("--merge-files", p1)
        self.assertEqual(self.result()["LOCATION"], "fr")

    def test_merge_missing_file_exit_1(self):
        code, _ = self.run_main("--output", self.output_path(), "--merge-files",
                                os.path.join(self.tmp, "missing"))
        self.assertEqual(code, 1)

    def test_merge_files_empty_option(self):
        code, _ = self.run_main("--output", self.output_path(), "--merge-files")
        self.assertIsNone(code)

    def test_inject(self):
        self.run_main("--output", self.output_path(), "--inject", "A=1", "--inject", "B=x=y",
                      "--inject", "NOEQ", "--inject", "C=")
        self.assertEqual(self.result(), {"A": "1", "B": "x=y", "C": ""})

    def test_inject_overrides_merged(self):
        p1 = self.write("a.tfvars", 'A = "old"\n')
        self.run_main("--output", self.output_path(), "--merge-files", p1, "--inject", "A=new")
        self.assertEqual(self.result(), {"A": "new"})

    def test_inject_value_is_string(self):
        self.run_main("--output", self.output_path(), "--inject", "N=5")
        self.assertEqual(self.raw(), 'N = "5"\n')

    # --- custom repositories ---
    def test_custom_repositories(self):
        repos = self.write("repos.json", json.dumps({
            "server": ["http://s/1"], "proxy_transactional": ["http://p/t"],
            "proxy_non_transactional": ["http://p/n"], "ignored": ["x"]}))
        self.run_main("--output", self.output_path(), "--custom-repositories-json", repos)
        self.assertEqual(self.result(), {
            "SERVER_ADDITIONAL_REPOS": ["http://s/1"],
            "PROXY_ADDITIONAL_REPOS_TRANSACTIONAL": ["http://p/t"],
            "PROXY_ADDITIONAL_REPOS_NON_TRANSACTIONAL": ["http://p/n"],
        })

    def test_custom_repositories_win_over_inject(self):
        repos = self.write("repos.json", json.dumps({"server": ["u"]}))
        self.run_main("--output", self.output_path(), "--inject", "SERVER_ADDITIONAL_REPOS=old",
                      "--inject", "OTHER=1", "--custom-repositories-json", repos)
        self.assertEqual(self.result(), {"SERVER_ADDITIONAL_REPOS": ["u"], "OTHER": "1"})

    def test_custom_repositories_invalid_json_exit_1(self):
        repos = self.write("repos.json", "{not json")
        code, out = self.run_main("--output", self.output_path(), "--custom-repositories-json", repos)
        self.assertEqual(code, 1)
        self.assertIn("[ERROR]: Failed to parse custom repositories JSON file at " + repos, out)
        self.assertFalse(os.path.exists(self.output_path()))

    def test_custom_repositories_missing_file_exit_1(self):
        code, out = self.run_main("--output", self.output_path(), "--custom-repositories-json",
                                  os.path.join(self.tmp, "none.json"))
        self.assertEqual(code, 1)
        self.assertIn("Failed to parse custom repositories JSON", out)

    def test_custom_repositories_empty_string_is_ignored(self):
        code, _ = self.run_main("--output", self.output_path(), "--custom-repositories-json", "")
        self.assertIsNone(code)
        self.assertEqual(self.raw(), "\n")

    # --- cleaning ---
    def test_clean_with_keep_and_blank_entries(self):
        p1 = self.write("a.tfvars", '''
ENVIRONMENT_CONFIGURATION = {
  controller = { mac = "m" }
  sles_minion = { mac = "m" }
  other_minion = { mac = "m" }
  proxy_containerized = { mac = "m" }
}
''')
        self.run_main("--output", self.output_path(), "--merge-files", p1, "--clean",
                      "--keep-resources", "sles_minion", "", "  ")
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(set(env), {"controller", "sles_minion", "proxy_containerized"})

    def test_clean_delete_all(self):
        p1 = self.write("a.tfvars", '''
ENVIRONMENT_CONFIGURATION = {
  controller = { mac = "m" }
  proxy_containerized = { mac = "m" }
  sles_minion = { mac = "m" }
}
''')
        self.run_main("--output", self.output_path(), "--merge-files", p1, "--clean", "--delete-all",
                      "--keep-resources", "sles_minion")
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(set(env), {"controller", "sles_minion"})

    def test_no_clean_without_flag(self):
        p1 = self.write("a.tfvars", 'ENVIRONMENT_CONFIGURATION = {\n sles_minion = { mac = "m" }\n}\n')
        self.run_main("--output", self.output_path(), "--merge-files", p1, "--delete-all",
                      "--keep-resources", "x")
        self.assertIn("sles_minion", self.result()["ENVIRONMENT_CONFIGURATION"])

    def test_clean_removes_personal_minions(self):
        self.personal("--minion1", "sles_minion", "--clean")
        env = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertNotIn("sles_minion", env)
        self.assertIn("controller", env)

    def test_clean_keeps_requested_personal_minion(self):
        self.personal("--minion1", "sles_minion", "--clean", "--keep-resources", "sles_minion")
        self.assertIn("sles_minion", self.result()["ENVIRONMENT_CONFIGURATION"])

    def test_clean_without_environment_configuration_is_harmless(self):
        code, _ = self.run_main("--output", self.output_path(), "--inject", "A=1", "--clean")
        self.assertIsNone(code)
        self.assertEqual(self.result(), {"A": "1"})

    # --- output ---
    def test_output_format_of_personal_bv(self):
        self.personal("--minion1", "sles_minion")
        raw = self.raw()
        self.assertTrue(raw.startswith("ENVIRONMENT_CONFIGURATION = {\n  controller = {\n"))
        self.assertIn('\n}\n\nLOCATION = "prg2"\n', raw)
        self.assertTrue(raw.endswith("\n}\n"))

    def test_unwritable_output_raises(self):
        with self.assertRaises(OSError):
            self.run_main("--output", os.path.join(self.tmp, "nodir", "o"))

    # argparse always gives product_version / base_os (None when omitted): the defaults of generate_base_config
    # (5.1-released / slmicro61o) must still apply, not product_version = null and image = null.
    def test_defaults_apply_when_options_omitted(self):
        env = self.write("env.tf", ENV_FILE)
        self.run_main("--output", self.output_path(), "--env-file", env, "--user", "alice")
        cfg = self.result()["ENVIRONMENT_CONFIGURATION"]
        self.assertEqual(cfg["product_version"], "5.1-released")
        self.assertEqual(cfg["server_containerized"]["image"], "slmicro61o")


if __name__ == "__main__":
    unittest.main()
