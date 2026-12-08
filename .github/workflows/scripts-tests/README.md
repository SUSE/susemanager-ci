# Tests of the scripts

`scripts-tests.yml` runs the tests of `jenkins_pipelines/scripts/tests` and `test-environment-cleaner-validation.yml` those of
`jenkins_pipelines/scripts/test_environment_cleaner/tests`. A pull request runs them when it changes a script, a test, a
`requirements.txt`, `jenkins_pipelines/data/` (`non_MU_channels_tasks_*.json`) or a `.tfvars` file of `terracumber_config/`
(`test_real_tfvars.py` runs `prepare_tfvars.py` on every one of them).

The tests use the real `requests`, `beautifulsoup4` and `python-hcl2` of the `requirements.txt` files, and mock what is outside
(the network, `osc`, `ssh`, `xmlrpc`): a new version from Dependabot that changes what the scripts use fails the tests.

**Every script needs tests.** The jobs measure the coverage (lines and branches) and `check_coverage.py` fails when a file has
less than 90 %, or when a `.py` file is in the scripts and no test imports it. Both `.coveragerc` files say what is measured.
A test may run a script as a subprocess (`test_bv_prepare.py` runs `bv_prepare.py` like the job does): `patch = subprocess` in
`scripts/.coveragerc` measures it too, which is why the jobs run `coverage combine` before the report.

## Run them

```
cd jenkins_pipelines/scripts
pip install -r edit_bci_project/requirements.txt -r tf_vars_generator/requirements.txt requests coverage
coverage run -m unittest discover -s tests -t . && coverage combine && coverage report -m   # the tests of scripts/tests

cd test_environment_cleaner
pip install -r requirements.txt
PYTHONPATH=$(pwd)/test_environment_cleaner_program coverage run -m unittest discover -s tests && coverage report -m
```

## Are the tests any good? Mutation testing

Coverage says what ran, not what is checked. `mutmut` changes the code (`<` to `<=`, `+` to `-`, a string to another...) and
runs the tests: a change that no test notices is a survivor. It rewrites the files, so it runs on a copy: the script at the
root of the copy, with only the tests that import it (the other tests need the other packages). Example for `prepare_tfvars.py`:

```
REPO=$(pwd); S=$REPO/jenkins_pipelines/scripts
mkdir -p /tmp/mut/tests && cd /tmp/mut
cp $S/tf_vars_generator/prepare_tfvars.py .
cp $S/tests/test_prepare_tfvars.py $S/tests/test_tfvars_cleaner.py $S/tests/test_custom_repos_to_tfvars.py tests/
touch tests/__init__.py
cat > pyproject.toml <<'EOF'
[tool.mutmut]
source_paths = ["prepare_tfvars.py"]
pytest_add_cli_args_test_selection = ["tests/"]
pytest_add_cli_args = ["-p", "no:cacheprovider"]
EOF
pip install -r $S/tf_vars_generator/requirements.txt mutmut pytest
mutmut run && mutmut results            # mutmut show <name> shows a survivor
```

Two limits: the tests of `maintenance_json_generator.py` import it as `json_generator.maintenance_json_generator`, so the copy keeps the
`json_generator/` folder and `source_paths` is `json_generator/maintenance_json_generator.py`; and a script that its tests only run as a
subprocess (`bv_prepare.py`) cannot be mutated: mutmut finds no test that imports it (its coverage is measured instead).

For another script copy it and its tests the same way (and `tests/testdata` with `also_copy = ["tests/"]` if the tests read it).
The tests find the script through `sys.path`: the copy at the root is the one that is imported, so the mutants are what runs.

What survives is mostly the wording of logs, `help=` of argparse and `encoding='UTF-8'`: not worth a test. The rest is a test to
write. The scripts were checked this way: 90-100 % of the mutants are killed.

## Known bugs

The tests that show a bug of a script are marked `@unittest.expectedFailure` with a comment: they pass today, and fail when the
bug is fixed, so the mark must go with the fix. Open: the SSH manager of the cleaner accepts every unknown host key
(`AutoAddPolicy`, the CodeQL alerts `py/paramiko-missing-host-key-validation`).
