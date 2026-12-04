#!/usr/bin/env python3
"""Check what the pipelines and the job definitions of jenkins_pipelines refer to, without Jenkins.

- every file that is loaded (load 'jenkins_pipelines/.../x.groovy') exists;
- every path in a string that starts with susemanager-ci/ (the checkout of this repository in the workspace of
  a job: tf_file, deployment_tfvars...) exists, with the same case, as the workers are Linux;
- the json files of jenkins_pipelines/data and terracumber_config are valid.

The problems that were already there are in known_problems.txt, one per line as they are printed: they do not fail,
and a new one does. Delete a line when its problem is fixed.

Usage: check_references.py [REPOSITORY_ROOT] [--known FILE]      Exit code 1 when there is a new problem.
"""
import argparse
import json
import os
import re
import sys

# Any static path, not only .groovy: a mistyped extension (.grooy) is a file that does not exist
LOAD_RE = re.compile(r"""\bload\s*\(?\s*["'](jenkins_pipelines/[^"'$]+)["']""")
# A path of the checkout, alone in a string or inside a command (--tf susemanager-ci/terracumber_config/x.tf --gitfolder ...).
# Alone, or after ${WORKSPACE}/ or ./ (the workspace is the folder where the checkout is). One that is followed by a ${...}
# is not complete: it is skipped.
PATH_RE = re.compile(r"""(?:(?<![\w./-])|(?<=\$\{WORKSPACE\}/)|(?<=\$WORKSPACE/)|(?<=[^\w.]\./))(susemanager-ci/[^\s"'`$(){};|<>&,\\]+)""")
DATA_FOLDERS = ('jenkins_pipelines/data', 'terracumber_config')
# Files of jenkins_pipelines that are not pipelines nor job definitions. The names of the job definitions have dots
# (manager-5.2-sles-qe-build-validation), so the pipelines are everything else, not "the files without a dot".
# validate.sh has the same list.
NOT_PIPELINES = ('.md', '.sh', '.json', '.txt', '.yml', '.yaml', '.py')


def walk(root, folder):
    """The files under a folder of the repository, relative to its root"""
    for directory, _, names in os.walk(os.path.join(root, folder)):
        for name in names:
            yield os.path.relpath(os.path.join(directory, name), root)


def candidates(root):
    """The pipelines and the job definitions: the .groovy files and the files that are not documentation or data"""
    return sorted(f for f in walk(root, 'jenkins_pipelines')
                  if not f.startswith(('jenkins_pipelines/scripts/', 'jenkins_pipelines/data/'))
                  and not f.endswith(NOT_PIPELINES))


def exists_exactly(root, relative):
    """The path exists, and every part of it has the case it is written with (a Mac or a Windows would not tell)"""
    current = root
    # 'dir/' and 'dir/./x' are the same as 'dir' and 'dir/x'
    for part in (p for p in relative.split('/') if p not in ('', '.')):
        if part not in os.listdir(current):
            return False
        current = os.path.join(current, part)
    return True


def strip_comments(text):
    """The text without the comments of Groovy. A /* or a // inside a string (a glob like '**/*.json', a url) is not a
    comment: the strings are skipped, with the quotes ' " and the triple ones. A single-line string ends at the end of
    the line, so a quote that this does not understand (a regex) hurts one line only."""
    out = []
    i, n = 0, len(text)
    while i < n:
        two = text[i:i + 2]
        if two == '//':
            while i < n and text[i] != '\n':
                i += 1
        elif two == '/*':
            end = text.find('*/', i + 2)
            i = n if end < 0 else end + 2
        elif text[i] in '\'"':
            quote = text[i]
            triple = text.startswith(quote * 3, i)
            closing = quote * 3 if triple else quote
            j = i + len(closing)
            while j < n:
                if text[j] == '\\':
                    j += 2
                elif text.startswith(closing, j):
                    j += len(closing)
                    break
                elif text[j] == '\n' and not triple:
                    break
                else:
                    j += 1
            out.append(text[i:j])
            i = j
        else:
            out.append(text[i])
            i += 1
    return ''.join(out)


def check(root):
    """The problems, as lines"""
    problems = []
    for name in candidates(root):
        with open(os.path.join(root, name), encoding='utf-8') as f:
            text = strip_comments(f.read())
        for target in LOAD_RE.findall(text):
            if not exists_exactly(root, target):
                problems.append('%s: loads %s, which does not exist' % (name, target))
        for match in PATH_RE.finditer(text):
            target = match.group(1)
            # Followed by ${...}: the end of the path is not known
            if text[match.end():match.end() + 1] == '$':
                continue
            if not exists_exactly(root, target[len('susemanager-ci/'):]):
                problems.append('%s: refers to %s, which does not exist' % (name, target))
    for folder in DATA_FOLDERS:
        for name in sorted(walk(root, folder)):
            if name.endswith('.json'):
                try:
                    with open(os.path.join(root, name), encoding='utf-8') as f:
                        json.load(f)
                except ValueError as error:
                    problems.append('%s: is not valid json (%s)' % (name, error))
    return problems


def read_known(path):
    if not path or not os.path.isfile(path):
        return set()
    with open(path, encoding='utf-8') as f:
        return {line.strip() for line in f if line.strip() and not line.startswith('#')}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    parser.add_argument('root', nargs='?', default='.', help='root of the repository')
    parser.add_argument('--known', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'known_problems.txt'),
                        help='file with the problems that were already there (default: known_problems.txt)')
    args = parser.parse_args(argv)
    problems = check(args.root)
    known = read_known(args.known)
    new = [p for p in problems if p not in known]
    for problem in new:
        print('FAIL ' + problem)
    fixed = sorted(known - set(problems))
    for line in fixed:
        print('NOTE %s: fixed, delete it from %s' % (line, os.path.basename(args.known)))
    print('%d new problem%s, %d known' % (len(new), '' if len(new) == 1 else 's', len(problems) - len(new)))
    return 1 if new else 0


if __name__ == '__main__':
    sys.exit(main())
