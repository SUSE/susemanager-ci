"""Run prepare_tfvars.py on the real tfvars files of the repository.

The unit tests of prepare_tfvars build their input in a temp folder. These use what the pipelines use: every .tfvars file
under terracumber_config/ goes through the real script (merge, inject, clean, save), and the file it writes must be read
back by python-hcl2 as the same data. A new version of python-hcl2 that reads these files differently (it did, with
version 8: delimiters of the strings, __inline_comments__) fails here, not in a night job.
"""
import os
import subprocess
import sys
import tempfile
import unittest

try:
    import hcl2
except ImportError:  # the requirements of tf_vars_generator are installed by the workflow
    hcl2 = None

SCRIPTS = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(SCRIPTS))
SCRIPT = os.path.join(SCRIPTS, 'tf_vars_generator', 'prepare_tfvars.py')
TFVARS_FOLDER = os.path.join(ROOT, 'terracumber_config')

sys.path.insert(0, os.path.join(SCRIPTS, 'tf_vars_generator'))
import prepare_tfvars  # noqa: E402


def real_tfvars():
    found = []
    for folder, _, names in os.walk(TFVARS_FOLDER):
        found.extend(os.path.join(folder, name) for name in names if name.endswith('.tfvars'))
    return sorted(found)


def load(path):
    """What python-hcl2 reads, as prepare_tfvars understands it"""
    generator = prepare_tfvars.TfvarsGenerator()
    generator.merge_files([path])
    return generator.data


@unittest.skipIf(hcl2 is None, 'python-hcl2 is not installed')
class TestRealTfvars(unittest.TestCase):
    def test_the_repository_has_tfvars_files(self):
        # A moved folder would make every other test here pass with nothing to check
        self.assertGreaterEqual(len(real_tfvars()), 15)

    def test_every_file_is_read(self):
        for path in real_tfvars():
            with self.subTest(os.path.relpath(path, ROOT)):
                self.assertTrue(load(path), 'nothing was read')

    def test_every_file_survives_the_script(self):
        """merge + save with the command line of the pipelines, then read the result again: the same data"""
        for path in real_tfvars():
            with self.subTest(os.path.relpath(path, ROOT)), tempfile.TemporaryDirectory() as tmp:
                output = os.path.join(tmp, 'out.tfvars')
                result = subprocess.run([sys.executable, SCRIPT, '--merge-files', path, '--output', output],
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True,
                                        check=False)
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertEqual(load(output), load(path))

    def test_cleaning_every_environment_keeps_the_infrastructure(self):
        for path in real_tfvars():
            data = load(path)
            if 'ENVIRONMENT_CONFIGURATION' not in data:
                continue
            with self.subTest(os.path.relpath(path, ROOT)):
                generator = prepare_tfvars.TfvarsGenerator()
                generator.merge_files([path])
                generator.clean_resources([])
                kept = generator.data['ENVIRONMENT_CONFIGURATION']
                # What is left is exactly what is not a minion or a client: the controller, the server, the proxy...
                expected = {key for key in data['ENVIRONMENT_CONFIGURATION'] if 'minion' not in key and 'client' not in key}
                self.assertEqual(set(kept), expected)
                self.assertTrue(expected, 'a configuration with nothing but minions: the check proves nothing')
                for key in expected:
                    self.assertEqual(kept[key], data['ENVIRONMENT_CONFIGURATION'][key])


if __name__ == '__main__':
    unittest.main()
