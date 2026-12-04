import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import shellcheck_report as sr  # noqa: E402

INDEX = {'a.sh': ('jenkins_pipelines/environments/common/pipeline.groovy', 100)}


class TestAnnotation(unittest.TestCase):
    def comment(self, line, level='warning', message='Use cd || exit'):
        return {'file': '/tmp/shell/a.sh', 'line': line, 'level': level, 'code': 2164, 'message': message}

    def test_the_first_line_of_the_script_is_the_line_of_the_step(self):
        # The header has 2 lines: the first line of the script of the step is line 3 of the snippet
        self.assertEqual(sr.annotation(self.comment(3), INDEX),
                         '::warning file=jenkins_pipelines/environments/common/pipeline.groovy,line=100,'
                         'title=shellcheck SC2164::Use cd || exit')

    def test_a_later_line_of_the_script_is_a_later_line_of_the_pipeline(self):
        self.assertIn('line=104,', sr.annotation(self.comment(7), INDEX))

    def test_an_error_is_an_error(self):
        self.assertTrue(sr.annotation(self.comment(3, 'error'), INDEX).startswith('::error '))

    def test_info_is_not_an_error(self):
        self.assertTrue(sr.annotation(self.comment(3, 'info'), INDEX).startswith('::warning '))

    def test_a_message_with_new_lines_is_one_line(self):
        self.assertNotIn('\n', sr.annotation(self.comment(3, message='a\nb'), INDEX))


class TestMain(unittest.TestCase):
    @staticmethod
    def run_main(returncode, stdout='', stderr=''):
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, 'a.sh'), 'w') as f:
            f.write('#!/bin/bash\n')
        with open(os.path.join(folder, 'index.tsv'), 'w') as f:
            f.write('a.sh\tpipeline.groovy\t10\n')
        done = subprocess.CompletedProcess([], returncode, stdout, stderr)
        out = io.StringIO()
        with mock.patch.object(subprocess, 'run', return_value=done), contextlib.redirect_stdout(out):
            return sr.main(['x', folder]), out.getvalue()

    def test_nothing_found(self):
        self.assertEqual(self.run_main(0, '[]')[0], 0)

    def test_a_warning_does_not_fail(self):
        warning = '[{"file": "a.sh", "line": 3, "level": "warning", "code": 2164, "message": "m"}]'
        self.assertEqual(self.run_main(1, warning)[0], 0)

    def test_an_error_fails(self):
        error = '[{"file": "a.sh", "line": 3, "level": "error", "code": 2282, "message": "m"}]'
        self.assertEqual(self.run_main(1, error)[0], 1)

    def test_shellcheck_that_does_not_work_fails(self):
        # An empty output with a status other than 0 and 1 must not be taken for "nothing found"
        code, out = self.run_main(2, '', 'cannot read file')
        self.assertEqual(code, 2)
        self.assertIn('cannot read file', out)


class TestEscapingAndIndex(unittest.TestCase):
    def test_the_message_is_escaped_for_github(self):
        comment = {'file': 'a.sh', 'line': 3, 'level': 'warning', 'code': 1, 'message': '100% sure\r\nnext\nline'}
        self.assertIn('::100%25 sure%0D%0Anext%0Aline', sr.annotation(comment, INDEX))

    def test_the_index_has_the_file_and_the_line_of_each_snippet(self):
        folder = tempfile.mkdtemp()
        with open(os.path.join(folder, 'index.tsv'), 'w') as f:
            f.write('a.sh\tdir with space/pipeline.groovy\t12\nb.sh\tother.groovy\t3\n')
        self.assertEqual(sr.read_index(folder), {'a.sh': ('dir with space/pipeline.groovy', 12), 'b.sh': ('other.groovy', 3)})

    def test_the_first_line_never_goes_before_the_step(self):
        # A comment on the header lines (1 and 2) is placed on the line of the step
        self.assertIn('line=100,', sr.annotation({'file': 'a.sh', 'line': 1, 'level': 'warning', 'code': 1, 'message': 'm'}, INDEX))

    def test_the_title_and_the_code(self):
        line = sr.annotation({'file': 'x/a.sh', 'line': 3, 'level': 'error', 'code': 2282, 'message': 'm'}, INDEX)
        self.assertEqual(line, '::error file=jenkins_pipelines/environments/common/pipeline.groovy,line=100,title=shellcheck SC2282::m')


class TestRun(unittest.TestCase):
    def test_shellcheck_is_called_with_the_snippets_and_the_options(self):
        folder = tempfile.mkdtemp()
        for name in ('b.sh', 'a.sh', 'ignored.txt'):
            with open(os.path.join(folder, name), 'w') as f:
                f.write('x')
        with open(os.path.join(folder, 'index.tsv'), 'w') as f:
            f.write('a.sh\tp.groovy\t1\nb.sh\tp.groovy\t2\n')
        done = subprocess.CompletedProcess([], 0, '[]', '')
        with mock.patch.object(subprocess, 'run', return_value=done) as run, contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sr.main(['x', folder]), 0)
        command = run.call_args[0][0]
        self.assertEqual(command, ['shellcheck', '-s', 'bash', '-S', 'warning', '-e', 'SC1090,SC1091', '-f', 'json',
                                   os.path.join(folder, 'a.sh'), os.path.join(folder, 'b.sh')])
        kwargs = run.call_args[1]
        self.assertEqual((kwargs['stdout'], kwargs['stderr'], kwargs['universal_newlines'], kwargs['check']),
                         (subprocess.PIPE, subprocess.PIPE, True, False))
        self.assertEqual(out.getvalue(), 'shellcheck: 2 shell scripts, 0 errors, 0 warnings\n')

    def test_counts_and_plurals_in_the_summary(self):
        warning = {'file': 'a.sh', 'line': 3, 'level': 'warning', 'code': 1, 'message': 'm'}
        error = dict(warning, level='error')
        code, out = TestMain.run_main(1, json.dumps([warning, warning, warning, error]))
        self.assertEqual(code, 1)
        self.assertEqual(out.splitlines()[-1], 'shellcheck: 1 shell scripts, 1 error, 3 warnings')
        code, out = TestMain.run_main(1, json.dumps([warning]))
        self.assertEqual(out.splitlines()[-1], 'shellcheck: 1 shell scripts, 0 errors, 1 warning')

    def test_each_finding_is_printed_as_an_annotation(self):
        warning = {'file': 'a.sh', 'line': 3, 'level': 'warning', 'code': 2164, 'message': 'm'}
        out = TestMain.run_main(1, json.dumps([warning]))[1].splitlines()
        self.assertEqual(out[0], '::warning file=pipeline.groovy,line=10,title=shellcheck SC2164::m')

    def test_two_errors_are_counted(self):
        error = {'file': 'a.sh', 'line': 3, 'level': 'error', 'code': 1, 'message': 'm'}
        self.assertEqual(TestMain.run_main(1, json.dumps([error, error]))[1].splitlines()[-1],
                         'shellcheck: 1 shell scripts, 2 errors, 0 warnings')

    def test_no_output_is_no_finding(self):
        self.assertEqual(TestMain.run_main(0, '')[0], 0)

    def test_the_failure_of_shellcheck_is_told_with_its_status_and_its_message(self):
        code, out = TestMain.run_main(3, '', 'some  problem ')
        self.assertEqual((code, out), (2, 'shellcheck failed with exit status 3: some  problem\n'))
        code, out = TestMain.run_main(4, 'only stdout', '')
        self.assertEqual(out, 'shellcheck failed with exit status 4: only stdout\n')

    def test_a_folder_without_snippets(self):
        folder = tempfile.mkdtemp()
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(sr.main(['x', folder]), 0)
        self.assertEqual(out.getvalue(), 'no shell to check in %s\n' % folder)


if __name__ == '__main__':
    unittest.main()
