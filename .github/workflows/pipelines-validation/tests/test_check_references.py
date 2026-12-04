import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import check_references as cr  # noqa: E402


def make(files):
    root = tempfile.mkdtemp()
    for name, text in files.items():
        path = os.path.join(root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(text)
    return root


PIPELINE = 'jenkins_pipelines/environments/common/pipeline.groovy'
HELPER = 'jenkins_pipelines/environments/common/helpers/safe-step.groovy'
TF = 'terracumber_config/tf_files/a.tf'


class TestReferences(unittest.TestCase):
    @staticmethod
    def run_main(root, known, out=None):
        with contextlib.redirect_stdout(out or io.StringIO()):
            return cr.main([root, '--known', known])

    def test_a_valid_repository_has_no_problem(self):
        root = make({PIPELINE: 'def safe = load("jenkins_pipelines/environments/common/helpers/safe-step.groovy")\n',
                     HELPER: 'return this\n', TF: '',
                     'jenkins_pipelines/environments/job': "string(name: 'tf_file', defaultValue: 'susemanager-ci/terracumber_config/tf_files/a.tf')\n"
                                                           "def p = load 'jenkins_pipelines/environments/common/pipeline.groovy'\n"})
        self.assertEqual(cr.check(root), [])

    def test_a_file_that_is_loaded_must_exist(self):
        root = make({PIPELINE: "load('jenkins_pipelines/environments/common/helpers/missing.groovy')\n"})
        self.assertEqual(cr.check(root), [PIPELINE + ': loads jenkins_pipelines/environments/common/helpers/missing.groovy, '
                                                     'which does not exist'])

    def test_a_path_in_the_checkout_of_the_repository_must_exist(self):
        root = make({'jenkins_pipelines/environments/job': "defaultValue: 'susemanager-ci/terracumber_config/tf_files/gone.tf'\n",
                     TF: ''})
        self.assertEqual(cr.check(root), ['jenkins_pipelines/environments/job: refers to '
                                          'susemanager-ci/terracumber_config/tf_files/gone.tf, which does not exist'])

    def test_the_case_of_the_path_counts(self):
        root = make({'jenkins_pipelines/environments/job': "defaultValue: 'susemanager-ci/terracumber_config/tf_files/A.TF'\n",
                     TF: ''})
        self.assertEqual(len(cr.check(root)), 1)

    def test_strings_with_a_value_inside_and_comments_are_not_checked(self):
        root = make({'jenkins_pipelines/environments/job':
                     "def a = 'susemanager-ci/terracumber_config/${name}.tf'\n"
                     "// load('jenkins_pipelines/environments/common/gone.groovy')\n"
                     "/* defaultValue: 'susemanager-ci/terracumber_config/gone.tf' */\n"})
        self.assertEqual(cr.check(root), [])

    def test_a_glob_in_a_string_does_not_hide_a_reference(self):
        # /* and */ inside strings are not a comment: the load between them must still be checked
        root = make({PIPELINE: "sh 'rm -f /tmp/*'\n"
                               "load('jenkins_pipelines/environments/common/helpers/missing.groovy')\n"
                               "archiveArtifacts artifacts: '**/*.json'\n"})
        self.assertEqual(len(cr.check(root)), 1)

    def test_comments_are_removed_around_strings(self):
        text = "a = 'x' // load('gone')\nb = \"\"\"/* not */\"\"\" /* gone */ c = 'http://host/p'\n"
        stripped = cr.strip_comments(text)
        self.assertNotIn('gone', stripped)
        self.assertIn('/* not */', stripped)
        self.assertIn('http://host/p', stripped)

    def test_a_versioned_job_definition_is_a_pipeline(self):
        # The job definitions have dots in their names: they are checked, the documentation and the data are not
        job = 'jenkins_pipelines/environments/manager-5.2-sles-qe-build-validation'
        root = make({job: "load('jenkins_pipelines/environments/common/gone.groovy')\n",
                     'jenkins_pipelines/environments/README.md': 'x', 'jenkins_pipelines/manager_prs/rubocop.sh': 'x'})
        self.assertEqual(cr.candidates(root), [job])
        self.assertEqual(len(cr.check(root)), 1)

    def test_a_path_inside_a_command_is_checked(self):
        root = make({'jenkins_pipelines/environments/job':
                     'def p = "--outputdir ${dir} --tf susemanager-ci/terracumber_config/tf_files/gone.tf --gitfolder ${x}"\n',
                     TF: ''})
        self.assertEqual(cr.check(root), ['jenkins_pipelines/environments/job: refers to '
                                          'susemanager-ci/terracumber_config/tf_files/gone.tf, which does not exist'])

    def test_a_path_inside_a_command_that_exists_or_is_not_complete_is_fine(self):
        root = make({'jenkins_pipelines/environments/job':
                     'def p = "--tf susemanager-ci/terracumber_config/tf_files/a.tf --x susemanager-ci/terracumber_config/tf_files/${f}"\n'
                     'def q = "--tf susemanager-ci/terracumber_config/tf_files/${f}.tf"\n',
                     TF: ''})
        self.assertEqual(cr.check(root), [])

    def test_a_path_after_the_workspace_is_checked(self):
        root = make({'jenkins_pipelines/environments/job':
                     'def a = "${WORKSPACE}/susemanager-ci/jenkins_pipelines/scripts/gone.py"\n'
                     'def b = "$WORKSPACE/susemanager-ci/jenkins_pipelines/scripts/gone2.py"\n'
                     'def c = "python3 ./susemanager-ci/jenkins_pipelines/scripts/gone3.py"\n'
                     'def d = "/other/susemanager-ci/not/checked"\n'})
        self.assertEqual(sorted(p.split(' refers to ')[1].split(',')[0] for p in cr.check(root)),
                         ['susemanager-ci/jenkins_pipelines/scripts/gone.py', 'susemanager-ci/jenkins_pipelines/scripts/gone2.py',
                          'susemanager-ci/jenkins_pipelines/scripts/gone3.py'])

    def test_a_load_with_a_mistyped_extension_is_checked(self):
        root = make({PIPELINE: "load('jenkins_pipelines/environments/common/helpers/safe-step.grooy')\n", HELPER: ''})
        self.assertEqual(len(cr.check(root)), 1)

    def test_a_directory_with_a_slash_or_a_dot_part_exists(self):
        root = make({'jenkins_pipelines/environments/job':
                     'def a = "--dir susemanager-ci/terracumber_config/tf_files/ --x susemanager-ci/terracumber_config/./tf_files/a.tf"\n',
                     TF: ''})
        self.assertEqual(cr.check(root), [])
        self.assertTrue(cr.exists_exactly(root, 'terracumber_config/tf_files/'))
        self.assertFalse(cr.exists_exactly(root, 'terracumber_config/./gone/'))

    def test_the_scripts_and_the_data_are_not_pipelines(self):
        root = make({'jenkins_pipelines/scripts/tool.py': "x = 'susemanager-ci/gone'\n",
                     'jenkins_pipelines/data/list.txt': "load('jenkins_pipelines/gone.groovy')\n"})
        self.assertEqual(cr.check(root), [])

    def test_json_files_must_be_valid(self):
        root = make({'jenkins_pipelines/data/ok.json': json.dumps({'a': 1}), 'jenkins_pipelines/data/bad.json': '{"a": ',
                     'terracumber_config/bad.json': 'not json'})
        problems = cr.check(root)
        self.assertEqual(sorted(p.split(':')[0] for p in problems),
                         ['jenkins_pipelines/data/bad.json', 'terracumber_config/bad.json'])

    def test_known_problems_do_not_fail_and_new_ones_do(self):
        root = make({'jenkins_pipelines/environments/job': "defaultValue: 'susemanager-ci/gone.tf'\n"})
        problem = 'jenkins_pipelines/environments/job: refers to susemanager-ci/gone.tf, which does not exist'
        known = os.path.join(root, 'known.txt')
        with open(known, 'w') as f:
            f.write('# a comment\n\n' + problem + '\n')
        self.assertEqual(self.run_main(root, known), 0)
        # A second problem is new
        with open(os.path.join(root, 'jenkins_pipelines/environments/job2'), 'w') as f:
            f.write("defaultValue: 'susemanager-ci/other.tf'\n")
        self.assertEqual(self.run_main(root, known), 1)
        # Without the list nothing is known
        self.assertEqual(self.run_main(root, os.path.join(root, 'none.txt')), 1)

    def test_a_known_problem_that_is_fixed_is_told(self):
        root = make({'jenkins_pipelines/environments/job': "x = 1\n"})
        known = os.path.join(root, 'known.txt')
        with open(known, 'w') as f:
            f.write('jenkins_pipelines/environments/job: refers to susemanager-ci/gone.tf, which does not exist\n')
        out = io.StringIO()
        self.assertEqual(self.run_main(root, known, out), 0)
        self.assertIn('NOTE', out.getvalue())
        self.assertIn('delete it from known.txt', out.getvalue())

    def test_the_known_problems_of_the_repository_are_written_like_the_problems(self):
        known = cr.read_known(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'known_problems.txt'))
        self.assertTrue(known)
        for line in known:
            self.assertRegex(line, r'^jenkins_pipelines/[^:]+: refers to susemanager-ci/\S+, which does not exist$')


class TestStripComments(unittest.TestCase):
    strip = staticmethod(cr.strip_comments)

    def test_line_comment_at_the_end_of_the_text(self):
        self.assertEqual(self.strip("a = 1 // the end"), "a = 1 ")

    def test_line_comment_ends_with_the_line(self):
        self.assertEqual(self.strip("a // b\nc"), "a \nc")

    def test_block_comments_end_at_the_first_end_marker(self):
        self.assertEqual(self.strip("/* a */ x /* b */ y"), " x  y")

    def test_block_comment_whose_start_and_end_touch(self):
        self.assertEqual(self.strip("/**/ keep"), " keep")
        self.assertEqual(self.strip("/*/ gone */ keep"), " keep")

    def test_text_right_after_a_block_comment_is_kept(self):
        self.assertEqual(self.strip("/* c */keep"), "keep")

    def test_a_block_comment_that_is_not_closed_takes_the_rest(self):
        self.assertEqual(self.strip("a /* b\nc"), "a ")

    def test_comment_markers_inside_strings_are_kept(self):
        for text in ["'a // b'", '"a /* b */ c"', "\"\"\"a\n// b\n\"\"\"", "\'\'\'a /* b */\'\'\'"]:
            self.assertEqual(self.strip(text), text)

    def test_an_escaped_quote_does_not_end_the_string(self):
        self.assertEqual(self.strip("'it\\'s // text' // gone"), "'it\\'s // text' ")

    def test_a_string_that_is_not_closed_ends_with_its_line(self):
        self.assertEqual(self.strip("'open\n// comment\nx"), "'open\n\nx")

    def test_a_triple_quoted_string_goes_over_lines(self):
        self.assertEqual(self.strip("\"\"\"a\n// b\n\"\"\" // gone"), "\"\"\"a\n// b\n\"\"\" ")

    def test_a_string_that_is_not_closed_at_the_end_of_the_text(self):
        self.assertEqual(self.strip("x = 'abc"), "x = 'abc")

    def test_an_escape_skips_one_character_only(self):
        self.assertEqual(self.strip("'\\q' // gone\nx"), "'\\q' \nx")

    def test_a_triple_quoted_string_that_does_not_start_the_text(self):
        self.assertEqual(self.strip("x = \'\'\'a // b\'\'\' // gone"), "x = \'\'\'a // b\'\'\' ")
        self.assertEqual(self.strip("x = \"\"\"a // b\"\"\""), "x = \"\"\"a // b\"\"\"")

    def test_a_triple_quoted_string_over_lines_that_does_not_start_the_text(self):
        text = "x = \'\'\'a\n// b\n\'\'\' // gone"
        self.assertEqual(self.strip(text), "x = \'\'\'a\n// b\n\'\'\' ")

    def test_an_empty_string_is_not_the_start_of_a_triple_one(self):
        self.assertEqual(self.strip("'' // gone\nx"), "'' \nx")


class TestSelection(unittest.TestCase):
    def test_scripts_and_data_are_left_out_whatever_the_extension(self):
        keep = 'jenkins_pipelines/environments/job'
        root = make({keep: 'x', 'jenkins_pipelines/scripts/a.groovy': 'x', 'jenkins_pipelines/scripts/sub/job': 'x',
                     'jenkins_pipelines/data/b.groovy': 'x', 'jenkins_pipelines/data/job': 'x',
                     'jenkins_pipelines/environments/c.groovy': 'x'})
        self.assertEqual(cr.candidates(root), ['jenkins_pipelines/environments/c.groovy', keep])

    def test_a_path_that_is_not_complete_does_not_hide_the_ones_after_it(self):
        root = make({'jenkins_pipelines/environments/job':
                     'def a = "susemanager-ci/terracumber_config/${f}.tf"\n'
                     'def b = "susemanager-ci/terracumber_config/gone.tf"\n', TF: ''})
        self.assertEqual(len(cr.check(root)), 1)

    def test_a_json_file_after_a_valid_one_is_checked(self):
        root = make({'jenkins_pipelines/data/a.json': '{}', 'jenkins_pipelines/data/b.json': '{',
                     'terracumber_config/c.json': '{'})
        self.assertEqual(len(cr.check(root)), 2)


class TestMain(unittest.TestCase):
    def run_main(self, root, known_lines, *extra):
        known = os.path.join(root, 'known.txt')
        with open(known, 'w') as f:
            f.write(known_lines)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cr.main([root, '--known', known] + list(extra))
        return code, out.getvalue().splitlines()

    def test_output_lines_and_plurals(self):
        root = make({'jenkins_pipelines/environments/job': "'susemanager-ci/gone.tf'\n'susemanager-ci/gone2.tf'\n"})
        problem = 'jenkins_pipelines/environments/job: refers to susemanager-ci/gone.tf, which does not exist'
        code, lines = self.run_main(root, problem + '\n')
        self.assertEqual(code, 1)
        self.assertEqual(lines, ['FAIL jenkins_pipelines/environments/job: refers to susemanager-ci/gone2.tf, which does not exist',
                                 '1 new problem, 1 known'])
        code, lines = self.run_main(root, '')
        self.assertEqual(lines[-1], '2 new problems, 0 known')
        code, lines = self.run_main(make({'jenkins_pipelines/environments/job': 'x'}), '')
        self.assertEqual((code, lines), (0, ['0 new problems, 0 known']))

    def test_note_for_a_fixed_problem(self):
        root = make({'jenkins_pipelines/environments/job': 'x'})
        _, lines = self.run_main(root, 'old problem\n')
        self.assertEqual(lines, ['NOTE old problem: fixed, delete it from known.txt', '0 new problems, 0 known'])

    def test_the_root_is_the_current_folder_by_default(self):
        root = make({'jenkins_pipelines/environments/job': "'susemanager-ci/gone.tf'\n"})
        before = os.getcwd()
        os.chdir(root)
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cr.main(['--known', os.path.join(root, 'none.txt')])
        finally:
            os.chdir(before)
        self.assertEqual(code, 1)

    def test_known_problems_ignore_blank_lines_and_comments_and_spaces(self):
        root = make({})
        known = os.path.join(root, 'k.txt')
        with open(known, 'w') as f:
            f.write('# c\n\n  a problem  \n   \n#x\n')
        self.assertEqual(cr.read_known(known), {'a problem'})
        self.assertEqual(cr.read_known(os.path.join(root, 'missing.txt')), set())
        self.assertEqual(cr.read_known(None), set())


if __name__ == '__main__':
    unittest.main()
