import contextlib
import io
import json
import os
import tempfile
import unittest

import check_coverage as cc


def report(**files):
    """Files as name=(statements, covered statements) or (statements, covered statements, branches, covered branches)"""
    out = {}
    for name, counts in files.items():
        n, covered = counts[0], counts[1]
        branches, covered_branches = counts[2:] if len(counts) > 2 else (0, 0)
        total = n + branches
        out[name] = {'summary': {'num_statements': n, 'missing_lines': n - covered, 'num_branches': branches,
                                 'covered_branches': covered_branches,
                                 'percent_covered': 100.0 * (covered + covered_branches) / total if total else 100.0}}
    return {'files': out}


class TestCheckCoverage(unittest.TestCase):
    def test_a_file_at_the_minimum_passes(self):
        self.assertEqual(cc.check(report(a=(10, 9)), 90), ([], 1))

    def test_a_file_under_the_minimum_fails_and_is_named(self):
        problems, looked_at = cc.check(report(a=(10, 8), b=(10, 10)), 90)
        self.assertEqual(looked_at, 2)
        self.assertEqual(problems, ['a: 80.0% of the statements covered (2 of 10 missed), at least 90% are needed'])

    def test_the_branches_are_checked_apart_from_the_statements(self):
        # 100 statements all covered and 1 of 2 branches: coverage.py says 99 %, the branches are at 50 %
        data = report(a=(100, 100, 2, 1))
        self.assertAlmostEqual(data['files']['a']['summary']['percent_covered'], 99, delta=0.5)
        self.assertEqual(cc.check(data, 90)[0], ['a: 50.0% of the branches covered (1 of 2 missed), at least 90% are needed'])
        self.assertEqual(cc.check(report(a=(100, 100, 10, 9)), 90)[0], [])
        self.assertEqual(len(cc.check(report(a=(100, 80, 10, 5)), 90)[0]), 2)

    def test_a_script_no_test_imports_fails(self):
        self.assertEqual(len(cc.check(report(new_script=(40, 0)), 90)[0]), 1)

    def test_an_empty_file_is_not_looked_at(self):
        self.assertEqual(cc.check(report(**{'__init__.py': (0, 0)}), 90), ([], 0))

    def test_a_file_on_disk_that_is_not_in_the_report_fails(self):
        problems, _ = cc.check(report(a=(10, 10)), 90, expected=['a', 'b'])
        self.assertEqual(problems, ['b: not in the coverage report, no test imports it'])
        self.assertEqual(cc.check(report(a=(10, 10)), 90, expected=['a'])[0], [])

    def test_python_files_on_disk(self):
        with tempfile.TemporaryDirectory() as tmp:
            for name, text in [('x/tool.py', 'a = 1\n'), ('x/__init__.py', ''), ('x/notes.md', 'x'),
                               ('tests/test_tool.py', 'a = 1\n'), ('x/__pycache__/c.py', 'a = 1\n'), ('top.py', 'a = 1\n')]:
                path = os.path.join(tmp, name)
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, 'w') as f:
                    f.write(text)
            self.assertEqual(cc.python_files(tmp, ['tests']), ['top.py', os.path.join('x', 'tool.py')])
            self.assertEqual(cc.python_files(tmp), [os.path.join('tests', 'test_tool.py'), 'top.py', os.path.join('x', 'tool.py')])

    def test_main_with_a_root_finds_the_script_that_no_test_imports(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, 'tool.py'), 'w') as f:
                f.write('a = 1\n')
            self.assertEqual(self.run_main(report(**{'other.py': (10, 10)}), '--root', tmp)[0], 1)
            code, out = self.run_main(report(**{'tool.py': (10, 10)}), '--root', tmp)
            self.assertEqual((code, out), (0, '1 files, 0 under 90%\n'))

    def run_main(self, data, *extra):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, 'coverage.json')
            with open(path, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                return cc.main([path] + list(extra)), out.getvalue()

    def test_exit_codes_and_output(self):
        self.assertEqual(self.run_main(report(a=(10, 10))), (0, '1 files, 0 under 90%\n'))
        code, out = self.run_main(report(a=(10, 5)))
        self.assertEqual(code, 1)
        self.assertIn('FAIL a: 50.0% of the statements covered', out)
        self.assertEqual(self.run_main(report(a=(10, 5)), '--min', '50')[0], 0)

    def test_a_report_without_files_fails(self):
        self.assertEqual(self.run_main({'files': {}})[0], 1)
        self.assertEqual(self.run_main(report(**{'__init__.py': (0, 0)}))[0], 1)


if __name__ == '__main__':
    unittest.main()
