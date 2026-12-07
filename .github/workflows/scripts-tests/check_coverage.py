#!/usr/bin/env python3
"""Fail when a script of jenkins_pipelines/scripts has too little test coverage.

The total of `coverage report --fail-under` hides a new script without tests among the 1200 lines of the others. This
looks at each file of the report of `coverage json`. A script that no test imports is not in that report when it is in a
folder without __init__.py (coverage.py only lists the unexecuted files of packages), so with --root the python files
on disk are listed too, and one that is missing from the report fails.

Usage: check_coverage.py COVERAGE_JSON [--min PERCENT] [--root FOLDER [--exclude-dir NAME ...]]
Exit code 1 when a file has less than PERCENT (default 90) of its statements or of its branches covered, or is not in the report. The names in the report are relative to
the folder where coverage ran, which is the FOLDER given with --root.
"""
import argparse
import json
import os
import sys


def python_files(root, excluded_dirs=()):
    """The .py files under root that have code (an empty __init__.py has none), relative to it"""
    found = []
    for folder, dirs, names in os.walk(root):
        dirs[:] = [d for d in dirs if d not in excluded_dirs and d != '__pycache__']
        for name in names:
            path = os.path.join(folder, name)
            if name.endswith('.py') and os.path.getsize(path) > 0:
                found.append(os.path.relpath(path, root))
    return sorted(found)


def check(report, minimum, expected=()):
    """The lines for the files under the minimum or missing from the report, and the number of files looked at"""
    problems = ['%s: not in the coverage report, no test imports it' % name
                for name in sorted(expected) if name not in report['files']]
    looked_at = 0
    for name, data in sorted(report['files'].items()):
        summary = data['summary']
        if summary['num_statements'] == 0:  # an empty __init__.py
            continue
        looked_at += 1
        # Statements and branches apart: the percentage of coverage.py adds them, and 100 % of the statements hide 1 of 2
        # branches (99 %)
        statements = 100.0 * (summary['num_statements'] - summary['missing_lines']) / summary['num_statements']
        if statements < minimum:
            problems.append('%s: %.1f%% of the statements covered (%d of %d missed), at least %g%% are needed' % (
                name, statements, summary['missing_lines'], summary['num_statements'], minimum))
        branches = summary.get('num_branches', 0)
        if branches:
            covered = 100.0 * summary['covered_branches'] / branches
            if covered < minimum:
                problems.append('%s: %.1f%% of the branches covered (%d of %d missed), at least %g%% are needed' % (
                    name, covered, branches - summary['covered_branches'], branches, minimum))
    return problems, looked_at


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('report', help='the file written by `coverage json`')
    parser.add_argument('--min', type=float, default=90.0, help='minimum coverage of each file, in percent (default 90)')
    parser.add_argument('--root', help='folder where coverage ran: its .py files must all be in the report')
    parser.add_argument('--exclude-dir', action='append', default=[], help='folders of --root that are not scripts (tests)')
    args = parser.parse_args(argv)
    with open(args.report, encoding='utf-8') as f:
        report = json.load(f)
    expected = python_files(args.root, args.exclude_dir) if args.root else ()
    problems, looked_at = check(report, args.min, expected)
    if not looked_at:
        print('FAIL: no file in the coverage report, the check would pass for anything')
        return 1
    for problem in problems:
        print('FAIL ' + problem)
    print('%d files, %d under %g%%' % (looked_at, len(problems), args.min))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
