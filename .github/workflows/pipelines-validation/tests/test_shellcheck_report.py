import io
import contextlib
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


if __name__ == '__main__':
    unittest.main()
