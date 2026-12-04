#!/usr/bin/env python3
"""Run shellcheck on the shell of the sh steps written by validate_groovy.groovy (--shell-dir), and report the results
on the files and the lines of the pipelines, as annotations of GitHub (they are plain lines when run by hand).

An error of shellcheck fails, a warning is an annotation: the pipelines have warnings that were always there (a cd
without || exit, which the -e of the sh step of Jenkins covers) and are no reason to refuse a pull request.

Usage: shellcheck_report.py SHELL_DIR      Exit code 1 when shellcheck has an error.
"""
import json
import os
import subprocess
import sys

# The lines that validate_groovy.groovy writes before the shell of the step: #!/bin/bash and the export of GROOVYVALUE
HEADER_LINES = 2
# Files that cannot be followed from here (the credentials of the worker...)
EXCLUDED = 'SC1090,SC1091'


def read_index(shell_dir):
    index = {}
    with open(os.path.join(shell_dir, 'index.tsv'), encoding='utf-8') as f:
        for line in f:
            snippet, source, number = line.rstrip('\n').split('\t')
            index[snippet] = (source, int(number))
    return index


def annotation(comment, index):
    """The line of GitHub for a comment of shellcheck, on the line of the pipeline that has it"""
    source, first = index[os.path.basename(comment['file'])]
    # The first line of the string is the line of the sh step, or the one after the opening quotes
    line = first + max(comment['line'] - HEADER_LINES - 1, 0)
    level = 'error' if comment['level'] == 'error' else 'warning'
    message = comment['message'].replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')
    return '::%s file=%s,line=%d,title=shellcheck SC%d::%s' % (level, source, line, comment['code'], message)


def main(argv):
    shell_dir = argv[1]
    snippets = sorted(f for f in os.listdir(shell_dir) if f.endswith('.sh'))
    if not snippets:
        print('no shell to check in %s' % shell_dir)
        return 0
    index = read_index(shell_dir)
    result = subprocess.run(['shellcheck', '-s', 'bash', '-S', 'warning', '-e', EXCLUDED, '-f', 'json'] +
                            [os.path.join(shell_dir, s) for s in snippets],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=False)
    # 0: nothing found, 1: something found. Another status is shellcheck that did not work (a file it cannot read, a bad
    # option): its empty output would be taken for "nothing found".
    if result.returncode not in (0, 1):
        print('shellcheck failed with exit status %d: %s' % (result.returncode, result.stderr.strip() or result.stdout.strip()))
        return 2
    comments = json.loads(result.stdout or '[]')
    errors = warnings = 0
    for comment in comments:
        print(annotation(comment, index))
        if comment['level'] == 'error':
            errors += 1
        else:
            warnings += 1
    print('shellcheck: %d shell scripts, %d error%s, %d warning%s' % (
        len(snippets), errors, '' if errors == 1 else 's', warnings, '' if warnings == 1 else 's'))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
