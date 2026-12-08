"""More tests for maintenance_json_generator: command line, error paths, output and main()."""

import argparse
import io
import json
import logging
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, call, patch

import requests
from urllib3.util.retry import Retry

from json_generator import maintenance_json_generator as mjg
from json_generator.maintenance_json_generator import (
    IBS_MAINTENANCE_URL_PREFIX, IBS_URL_PREFIX, JSON_OUTPUT_FILE_NAME,
    SLFO_OS_MINIONS, nodes_by_version,
)

MOD = 'json_generator.maintenance_json_generator'
TESTDATA = Path(__file__).resolve().parent / 'testdata'
SCRIPT = Path(__file__).resolve().parent.parent / 'json_generator' / 'maintenance_json_generator.py'


class _InTempDir:
    """A mixin for a TestCase: the helper is not a test, so it must not sit in a TestCase class itself."""

    def in_temp_dir(self) -> str:
        old = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        os.chdir(tmp.name)
        return os.getcwd()


class _Base(_InTempDir, unittest.TestCase):
    def setUp(self):
        mjg.create_url.cache_clear()
        mjg.probe_url.cache_clear()
        self.addCleanup(mjg.create_url.cache_clear)
        self.addCleanup(mjg.probe_url.cache_clear)

    def parse(self, *argv):
        stderr = io.StringIO()
        with patch.object(sys, 'stderr', stderr):
            try:
                return mjg.parse_cli_args(list(argv)), stderr.getvalue()
            except SystemExit as exc:
                return exc, stderr.getvalue()


def _resp(status: int) -> MagicMock:
    res = MagicMock()
    res.status_code = status
    return res


class _FakeSession:
    """requests.Session stand-in answering by URL, default 404."""

    def __init__(self, answers=None):
        self.answers = answers or {}
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        answer = self.answers.get(url, 404)
        if isinstance(answer, Exception):
            raise answer
        return _resp(answer)


class SlfoIdTypeTest(unittest.TestCase):

    def test_valid_values_are_returned_unchanged(self):
        for value in ('1', '370', '370,65', ' 12 , 13 ', '370,', '007'):
            self.assertEqual(mjg._slfo_pr_id(value), value)

    def test_invalid_values_are_rejected_naming_the_culprit(self):
        for value, culprit in (('abc', 'abc'), ('0', '0'), ('12,x', 'x'), ('-3', '-3'), ('1.5', '1.5'), ('00', '00')):
            with self.assertRaises(argparse.ArgumentTypeError) as ctx:
                mjg._slfo_pr_id(value)
            self.assertEqual(
                str(ctx.exception),
                f"invalid SLFO PullRequest id: {culprit!r} (must be a positive integer)",
            )

    def test_empty_values_are_rejected_with_the_whole_value(self):
        for value in ('', ' ', ',', ' , ,'):
            with self.assertRaises(argparse.ArgumentTypeError) as ctx:
                mjg._slfo_pr_id(value)
            self.assertEqual(
                str(ctx.exception),
                f"invalid SLFO PullRequest id: {value!r} (must be a positive integer)",
            )


class CleanSlfoIdsTest(unittest.TestCase):

    def test_empty_input(self):
        self.assertEqual(mjg.clean_slfo_pull_request_ids(None), [])
        self.assertEqual(mjg.clean_slfo_pull_request_ids([]), [])

    def test_flatten_dedupe_keep_order(self):
        self.assertEqual(mjg.clean_slfo_pull_request_ids(['65,370', '370', ' 12 ,', '65']), ['65', '370', '12'])

    def test_empty_parts_are_dropped(self):
        self.assertEqual(mjg.clean_slfo_pull_request_ids([',', ' ', '5,,6']), ['5', '6'])


class ParseCliTest(_Base):

    def test_argv_is_used_instead_of_sys_argv(self):
        with patch.object(sys, 'argv', ['x', '-v', '51-sles']):
            args = mjg.parse_cli_args(['-v', '52-micro'])
        self.assertEqual(args.version, '52-micro')

    def test_argv_defaults_to_sys_argv(self):
        with patch.object(sys, 'argv', ['x', '-v', '51-micro', '-e']):
            args = mjg.parse_cli_args()
        self.assertEqual(args.version, '51-micro')
        self.assertTrue(args.embargo_check)

    def test_no_arguments_print_the_help_and_exit_zero(self):
        out = io.StringIO()
        with patch.object(sys, 'stdout', out):
            with self.assertRaises(SystemExit) as ctx:
                mjg.parse_cli_args([])
        self.assertEqual(ctx.exception.code, 0)
        text = out.getvalue()
        for option in ('--version', '--mi_ids', '--file', '--no_embargo', '--slfo-pull-request'):
            self.assertIn(option, text)

    def test_defaults(self):
        args, _ = self.parse('-v', '52-sles')
        self.assertEqual(vars(args), {
            'version': '52-sles', 'mi_ids': None, 'file': None,
            'embargo_check': False, 'slfo_pull_requests': [], 'no_mi_discovery': False,
        })

    def test_mi_ids_without_value_is_an_empty_list(self):
        args, _ = self.parse('-v', '52-sles', '-i')
        self.assertEqual(args.mi_ids, [])

    def test_slfo_ids_are_cleaned(self):
        args, _ = self.parse('-v', '52-micro', '-s', '65,370', '370', '9')
        self.assertEqual(args.slfo_pull_requests, ['65', '370', '9'])

    def test_slfo_is_accepted_for_51_and_52_only(self):
        for version in ('51-sles', '51-micro', '52-sles', '52-micro'):
            args, _ = self.parse('-v', version, '-s', '1')
            self.assertEqual(args.slfo_pull_requests, ['1'], version)
        for version in ('53-sles-beta', '53-micro-beta'):
            exc, err = self.parse('-v', version, '-s', '1')
            self.assertIsInstance(exc, SystemExit)
            self.assertEqual(exc.code, 2)
            self.assertTrue(err.strip().endswith(
                'error: --slfo-pull-request is only supported for 51-* and 52-* versions'), err)

    def test_slfo_is_rejected_for_a_beta_version_that_looks_supported(self):
        fake = {'static': {}, 'dynamic': {}}
        with patch.dict(mjg.nodes_by_version, {'52-sles-beta': fake}):
            exc, err = self.parse('-v', '52-sles-beta', '-s', '1')
            self.assertIsInstance(exc, SystemExit)
            self.assertEqual(exc.code, 2)
            self.assertTrue(err.strip().endswith(
                'error: --slfo-pull-request is not supported for beta versions (beta uses :ToTest automatically)'), err)
            # without a PullRequest the version itself is fine
            args, _ = self.parse('-v', '52-sles-beta')
            self.assertEqual(args.version, '52-sles-beta')

    def test_invalid_slfo_values_exit_with_the_usage_error(self):
        for value in (',', '0', 'x'):
            exc, err = self.parse('-v', '52-sles', '-s', value)
            self.assertIsInstance(exc, SystemExit)
            self.assertEqual(exc.code, 2)
            self.assertIn('invalid SLFO PullRequest id', err)

    def test_slfo_needs_at_least_one_value(self):
        exc, err = self.parse('-v', '52-sles', '-s')
        self.assertEqual(exc.code, 2)
        self.assertIn('expected at least one argument', err)

    def test_the_version_choices_are_the_supported_versions(self):
        exc, err = self.parse('-v', '50-sles')
        self.assertEqual(exc.code, 2)
        for version in nodes_by_version:
            self.assertIn(version, err)

    def test_help_describes_the_script_and_the_pull_request_ids(self):
        out = io.StringIO()
        with patch.object(sys, 'stdout', out):
            with self.assertRaises(SystemExit):
                mjg.parse_cli_args(['--help'])
        text = out.getvalue()
        self.assertIn('This script reads the open qam-manager requests and creates a json file', text)
        self.assertIn('-s ID [ID ...]', text)
        self.assertIn('-i [MI_IDS ...]', text)

    def test_help_exits_zero(self):
        out = io.StringIO()
        with patch.object(sys, 'stdout', out):
            with self.assertRaises(SystemExit) as ctx:
                mjg.parse_cli_args(['-h'])
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn('qam-manager', out.getvalue())


class MiIdsTest(_Base):

    def test_clean_mi_ids_single_comma_separated_value(self):
        self.assertEqual(mjg.clean_mi_ids(['1,2, 3 ,4']), {'1', '2', '3', '4'})

    def test_clean_mi_ids_several_values_with_trailing_commas(self):
        self.assertEqual(mjg.clean_mi_ids(['1,', '2,', '3']), {'1', '2', '3'})

    def test_clean_mi_ids_single_value(self):
        self.assertEqual(mjg.clean_mi_ids(['12']), {'12'})

    def test_clean_mi_ids_returns_a_set(self):
        self.assertIsInstance(mjg.clean_mi_ids(['1', '1']), set)
        self.assertEqual(mjg.clean_mi_ids(['1', '1']), {'1'})

    def test_read_mi_ids_from_file_splits_on_any_whitespace(self):
        self.assertEqual(mjg.read_mi_ids_from_file(TESTDATA / 'mjg_mi_ids_spaced.txt'), ['4001', '4002', '4003'])
        self.assertEqual(mjg.read_mi_ids_from_file(str(TESTDATA / 'mjg_mi_ids_spaced.txt')), ['4001', '4002', '4003'])

    def test_mi_id_file_is_read_as_utf8_text(self):
        real_open = open
        with patch('builtins.open', side_effect=real_open) as opened:
            mjg.read_mi_ids_from_file(TESTDATA / 'mjg_mi_ids_spaced.txt')
        opened.assert_called_once_with(TESTDATA / 'mjg_mi_ids_spaced.txt', 'r', encoding='utf-8')

    def test_read_mi_ids_from_a_missing_file(self):
        with self.assertRaises(FileNotFoundError):
            mjg.read_mi_ids_from_file(TESTDATA / 'mjg_does_not_exist.txt')

    def test_merge_mi_ids_combines_arguments_and_file(self):
        args = argparse.Namespace(mi_ids=['1,2'], file=str(TESTDATA / 'mjg_mi_ids_spaced.txt'))
        self.assertEqual(mjg.merge_mi_ids(args), {'1', '2', '4001', '4002', '4003'})

    def test_merge_mi_ids_file_only(self):
        args = argparse.Namespace(mi_ids=None, file=str(TESTDATA / 'mjg_mi_ids_spaced.txt'))
        self.assertEqual(mjg.merge_mi_ids(args), {'4001', '4002', '4003'})

    def test_merge_mi_ids_arguments_only(self):
        args = argparse.Namespace(mi_ids=['7', '8'], file=None)
        self.assertEqual(mjg.merge_mi_ids(args), {'7', '8'})

    def test_merge_mi_ids_nothing(self):
        self.assertEqual(mjg.merge_mi_ids(argparse.Namespace(mi_ids=None, file=None)), set())
        self.assertEqual(mjg.merge_mi_ids(argparse.Namespace(mi_ids=[], file='')), set())


class HttpSessionTest(_Base):

    def test_session_is_configured_for_retries(self):
        session = mjg.build_session()
        for prefix in ('http://', 'https://'):
            retry = session.get_adapter(prefix + 'host/').max_retries
            self.assertIsInstance(retry, Retry)
            self.assertEqual(retry.total, 2)
            self.assertEqual(retry.connect, 2)
            self.assertEqual(retry.read, 2)
            self.assertEqual(retry.backoff_factor, 0.5)
            self.assertEqual(set(retry.status_forcelist), {408, 429, *range(500, 600)})
            self.assertEqual(set(retry.allowed_methods), {'GET'})

    def test_constants(self):
        self.assertEqual(mjg.REQUEST_ATTEMPTS, 3)
        self.assertEqual((mjg.REQUEST_CONNECT_TIMEOUT, mjg.REQUEST_READ_TIMEOUT), (5, 15))
        self.assertEqual((mjg.PROBE_CONNECT_TIMEOUT, mjg.PROBE_READ_TIMEOUT), (5, 10))
        self.assertEqual(mjg.DEFAULT_MAX_WORKERS, 20)
        self.assertEqual(mjg.JSON_OUTPUT_FILE_NAME, 'custom_repositories.json')
        self.assertEqual(mjg.IBS_MAINTENANCE_URL_PREFIX, 'http://download.suse.de/ibs/SUSE:/Maintenance:/')
        self.assertEqual(mjg.IBS_URL_PREFIX, 'http://download.suse.de/ibs/SUSE:')
        self.assertEqual(mjg.SLE16_CLIENT_TOOLS_REPO_NAME, 'sles16_client_tools')

    def test_get_session_reuses_the_session_of_a_thread(self):
        with patch.object(mjg, '_SESSIONS', new=type(mjg._SESSIONS)()):
            first = mjg.get_session()
            self.assertIsInstance(first, requests.Session)
            self.assertIs(mjg.get_session(), first)

    def test_setup_logging_configures_info_level_and_format(self):
        with patch(f'{MOD}.logging.basicConfig') as basic:
            mjg.setup_logging()
        basic.assert_called_once_with(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
        self.assertEqual(logging.getLogger('urllib3.connectionpool').level, logging.ERROR)


class CreateUrlTest(_Base):

    def _create(self, status, mi='1234', suffix='/repo/'):
        session = _FakeSession({f'{IBS_MAINTENANCE_URL_PREFIX}{mi}{suffix}': status})
        with patch(f'{MOD}.get_session', return_value=session):
            return mjg.create_url(mi, suffix), session

    def test_success_statuses_return_the_url(self):
        for status in (200, 204, 299):
            mjg.create_url.cache_clear()
            url, session = self._create(status)
            self.assertEqual(url, 'http://download.suse.de/ibs/SUSE:/Maintenance:/1234/repo/', status)
            self.assertEqual(session.calls[0][1], {'timeout': (5, 15)})

    def test_404_means_absent(self):
        url, _ = self._create(404)
        self.assertEqual(url, '')

    def test_other_statuses_raise_with_the_response(self):
        for status in (100, 199, 300, 301, 403, 500, 503):
            mjg.create_url.cache_clear()
            with self.assertRaises(requests.HTTPError) as ctx:
                self._create(status)
            self.assertEqual(str(ctx.exception), f'HTTP {status}')
            self.assertEqual(ctx.exception.response.status_code, status)

    def test_connection_errors_propagate(self):
        with self.assertRaises(requests.ConnectionError):
            self._create(requests.ConnectionError('x'))

    def test_results_are_cached_per_id_and_suffix(self):
        session = _FakeSession({f'{IBS_MAINTENANCE_URL_PREFIX}1/a/': 200})
        with patch(f'{MOD}.get_session', return_value=session):
            mjg.create_url('1', '/a/')
            mjg.create_url('1', '/a/')
            mjg.create_url('1', '/b/')
            mjg.create_url('2', '/a/')
        self.assertEqual(len(session.calls), 3)


class ProbeUrlTest(_Base):
    URL = 'http://x/y/'

    def _probe(self, *answers, url=URL):
        with patch(f'{MOD}.requests.get', side_effect=list(answers)) as get:
            return mjg.probe_url(url), get

    def test_timeouts_and_url_are_passed_to_requests(self):
        _, get = self._probe(_resp(200))
        get.assert_called_once_with(self.URL, timeout=(5, 10))

    def test_success_range(self):
        for status in (200, 250, 299):
            mjg.probe_url.cache_clear()
            result, get = self._probe(_resp(status))
            self.assertIs(result, True, status)
            self.assertEqual(get.call_count, 1)

    def test_404_is_definitive(self):
        result, get = self._probe(_resp(404))
        self.assertIs(result, False)
        self.assertEqual(get.call_count, 1)

    def test_statuses_that_are_not_retried(self):
        for status in (100, 199, 300, 302, 400, 401, 403, 410, 499, 600):
            mjg.probe_url.cache_clear()
            with self.assertLogs(level='WARNING') as logs:
                result, get = self._probe(_resp(status))
            self.assertIsNone(result, status)
            self.assertEqual(get.call_count, 1, status)
            self.assertIn(f'Error checking {self.URL}: HTTP {status}', logs.output[0])

    def test_retried_statuses_give_up_after_three_requests(self):
        for status in (408, 429, 500, 502, 503, 599):
            mjg.probe_url.cache_clear()
            with self.assertLogs(level='WARNING') as logs:
                result, get = self._probe(*[_resp(status)] * 3)
            self.assertIsNone(result, status)
            self.assertEqual(get.call_count, 3, status)
            self.assertEqual(len(logs.records), 3)
            self.assertIn(f'(attempt 3 of 3): HTTP {status}', logs.output[2])

    def test_a_retried_status_followed_by_an_answer(self):
        result, get = self._probe(_resp(503), _resp(200))
        self.assertIs(result, True)
        self.assertEqual(get.call_count, 2)
        mjg.probe_url.cache_clear()
        result, get = self._probe(_resp(429), _resp(503), _resp(404))
        self.assertIs(result, False)
        self.assertEqual(get.call_count, 3)

    def test_request_exceptions_are_retried(self):
        with self.assertLogs(level='WARNING') as logs:
            result, get = self._probe(requests.ConnectionError('boom'), requests.Timeout('slow'), _resp(200))
        self.assertIs(result, True)
        self.assertEqual(get.call_count, 3)
        self.assertIn(f'Error checking {self.URL} (attempt 1 of 3): boom', logs.output[0])
        self.assertIn(f'Error checking {self.URL} (attempt 2 of 3): slow', logs.output[1])

    def test_request_exceptions_that_never_stop_give_none(self):
        with self.assertLogs(level='WARNING'):
            result, get = self._probe(*[requests.ConnectionError('boom')] * 3)
        self.assertIsNone(result)
        self.assertEqual(get.call_count, 3)

    def test_other_exceptions_are_not_swallowed(self):
        with self.assertRaises(KeyError):
            self._probe(KeyError('bug'))

    def test_answers_are_cached(self):
        with patch(f'{MOD}.requests.get', return_value=_resp(200)) as get:
            mjg.probe_url(self.URL)
            mjg.probe_url(self.URL)
            mjg.probe_url('http://other/')
        self.assertEqual(get.call_count, 2)


class UrlExistsTest(_Base):

    def test_published_and_absent_are_returned(self):
        with patch(f'{MOD}.probe_url', return_value=True) as probe:
            self.assertIs(mjg.url_exists('u'), True)
        probe.assert_called_once_with('u')
        with patch(f'{MOD}.probe_url', return_value=False):
            self.assertIs(mjg.url_exists('u'), False)

    def test_unreachable_ibs_stops_the_run(self):
        with patch(f'{MOD}.probe_url', return_value=None):
            with self.assertRaises(SystemExit) as ctx:
                mjg.url_exists('http://x/')
        self.assertEqual(ctx.exception.code, 'IBS could not be reached to check http://x/')


class OutputTest(_Base):

    def test_json_file_content(self):
        cwd = self.in_temp_dir()
        repos = {'server': {'b': 'u2', 'a': 'u1'}, 'proxy': {'1234': 'u3'}}
        mjg.validate_and_store_results({'1234'}, repos)
        text = Path(cwd, 'custom_repositories.json').read_text(encoding='utf-8')
        self.assertEqual(text, json.dumps(repos, indent=2, sort_keys=True))
        self.assertTrue(text.startswith('{\n  "proxy"'))

    def test_output_file_is_written_as_utf8_text(self):
        self.in_temp_dir()
        real_open = open
        with patch('builtins.open', side_effect=real_open) as opened:
            mjg.validate_and_store_results(set(), {'n': {'a': 'u'}})
        opened.assert_called_once_with('custom_repositories.json', 'w', encoding='utf-8')

    def test_output_file_name_can_be_chosen(self):
        cwd = self.in_temp_dir()
        mjg.validate_and_store_results(set(), {'n': {'a': 'u'}}, 'other.json')
        self.assertEqual(os.listdir(cwd), ['other.json'])

    def test_empty_result_stops_the_run_and_writes_nothing(self):
        cwd = self.in_temp_dir()
        for repos in ({}, None):
            with self.assertRaises(SystemExit) as ctx:
                mjg.validate_and_store_results({'1'}, repos)
            self.assertEqual(ctx.exception.code, 'Empty custom_repositories dictionary, something went wrong')
        self.assertEqual(os.listdir(cwd), [])

    def test_missing_ids_are_warned_about_but_the_file_is_written(self):
        cwd = self.in_temp_dir()
        with self.assertLogs(level='WARNING') as logs:
            mjg.validate_and_store_results({'1', '2', '10'}, {'n': {'2': 'u', '2_1': 'v'}})
        self.assertEqual(len(logs.records), 1)
        self.assertEqual(
            logs.records[0].getMessage(),
            "MI IDs ['1', '10'] have no repository in the final JSON, "
            "perhaps they are not for the version you are running the script for.",
        )
        self.assertTrue(os.path.exists(Path(cwd, 'custom_repositories.json')))

    def test_no_warning_when_every_id_is_found(self):
        self.in_temp_dir()
        with self.assertNoLogs(level='WARNING'):
            mjg.validate_and_store_results({'1', '2'}, {'a': {'1': 'u'}, 'b': {'2': 'v'}})

    def test_ids_found_under_a_suffixed_key_do_not_count(self):
        self.in_temp_dir()
        with self.assertLogs(level='WARNING') as logs:
            mjg.validate_and_store_results({'5'}, {'n': {'5_1': 'u'}})
        self.assertIn("['5']", logs.output[0])

    def test_abort_on_unanswered_checks(self):
        mjg.abort_on_unanswered_checks([])
        with self.assertLogs(level='ERROR') as logs:
            with self.assertRaises(SystemExit) as ctx:
                mjg.abort_on_unanswered_checks([('1/a/', 'e1'), ('2/b/', 'e2')], 'f.json')
        self.assertEqual(
            ctx.exception.code,
            '2 of the repository checks never completed, so f.json was not written. Re-run once IBS is reachable.',
        )
        self.assertEqual([r.getMessage() for r in logs.records], ['No answer for 1/a/: e1', 'No answer for 2/b/: e2'])

    def test_abort_names_the_default_output_file(self):
        with self.assertLogs(level='ERROR'):
            with self.assertRaises(SystemExit) as ctx:
                mjg.abort_on_unanswered_checks([('x', 'e')])
        self.assertIn('1 of the repository checks never completed, so custom_repositories.json was not written', ctx.exception.code)


class VersionHelpersTest(unittest.TestCase):

    def test_get_version_nodes(self):
        for version, nodes in nodes_by_version.items():
            self.assertIs(mjg.get_version_nodes(version), nodes)

    def test_get_version_nodes_unknown(self):
        with self.assertRaises(ValueError) as ctx:
            mjg.get_version_nodes('50-sles')
        self.assertEqual(
            str(ctx.exception),
            'No nodes for version 50-sles - supported versions: ' + ', '.join(nodes_by_version),
        )

    def test_supports_slfo_pull_request(self):
        for version, expected in (
            ('51-sles', True), ('51-micro', True), ('52-sles', True), ('52-micro', True),
            ('53-sles-beta', False), ('53-micro-beta', False), ('50-sles', False), ('x51', False),
        ):
            self.assertIs(mjg.supports_slfo_pull_request(version), expected, version)

    def test_is_micro_variant(self):
        self.assertTrue(mjg.is_micro_variant('52-micro'))
        self.assertFalse(mjg.is_micro_variant('52-sles'))
        self.assertFalse(mjg.is_micro_variant('53-micro-beta'))
        self.assertFalse(mjg.is_micro_variant('micro-52'))

    def test_mlm_product_version(self):
        self.assertEqual(mjg.mlm_product_version('51-sles'), '5.1')
        self.assertEqual(mjg.mlm_product_version('52-micro'), '5.2')
        self.assertEqual(mjg.mlm_product_version('53-micro-beta'), '5.3')
        self.assertEqual(mjg.mlm_product_version('510-sles'), '5.10')

    def test_init_custom_repositories(self):
        self.assertEqual(mjg.init_custom_repositories(), {})
        self.assertEqual(mjg.init_custom_repositories({}), {})
        static = {
            'n1': {'rel': 'x/y/', 'abs': 'http://h/p/', 'secure': 'https://h/p/'},
            'n2': {},
        }
        self.assertEqual(mjg.init_custom_repositories(static), {
            'n1': {
                'rel': 'http://download.suse.de/ibs/SUSE:/Maintenance:/x/y/',
                'abs': 'http://h/p/', 'secure': 'https://h/p/',
            },
            'n2': {},
        })
        self.assertEqual(static['n1']['rel'], 'x/y/')

    def test_update_custom_repositories_numbers_collisions_per_node(self):
        repos = {}
        for url in ('a', 'b', 'c'):
            mjg.update_custom_repositories(repos, 'n', '7', url)
        mjg.update_custom_repositories(repos, 'other', '7', 'z')
        self.assertEqual(repos, {'n': {'7': 'a', '7_1': 'b', '7_2': 'c'}, 'other': {'7': 'z'}})

    def test_update_custom_repositories_keeps_existing_content(self):
        repos = {'n': {'keep': 'k'}}
        mjg.update_custom_repositories(repos, 'n', '1', 'u')
        self.assertEqual(repos, {'n': {'keep': 'k', '1': 'u'}})


class SlfoUrlTest(unittest.TestCase):

    def test_client_tool_url(self):
        self.assertEqual(
            mjg.slfo_pullrequest_client_tool_url('370'),
            'http://download.suse.de/ibs/SUSE:/SLFO:/Products:/MultiLinuxManagerTools:/PullRequest:/370:/SLES/product/repo/Multi-Linux-ManagerTools-SLE-16-x86_64/',
        )
        self.assertTrue(mjg.slfo_pullrequest_client_tool_url('1', arch='s390x').endswith('SLE-16-s390x/'))
        self.assertTrue(mjg.slfo_pullrequest_client_tool_url('1', 'ppc64le').endswith('SLE-16-ppc64le/'))

    def test_os_url(self):
        self.assertEqual(
            mjg.slfo_pullrequest_os_url('9672', '1.0'),
            'http://download.suse.de/ibs/SUSE:/SLFO:/1.0:/PullRequest:/9672/standard/',
        )

    def test_repo_keys(self):
        self.assertEqual(mjg.slfo_pullrequest_repo_key('1', 'sles160', 'x86_64'), 'slfo_pr_1_sles160_x86_64')
        self.assertEqual(mjg.mlm_packages_pullrequest_repo_key('65', 'server_uyuni_tools'), 'slfo_pr_65_server_uyuni_tools')

    def test_mlm_packages_url(self):
        self.assertEqual(
            mjg.mlm_packages_pullrequest_url('65', '5.2', 'Repo-5.2-x86_64'),
            'http://download.suse.de/ibs/SUSE:/SLFO:/Products:/Multi-Linux-Manager:/5.2:/Packages:/PullRequest:/65:/SL-Micro/product/repo/Repo-5.2-x86_64/',
        )

    def test_slfo_os_minions_table(self):
        self.assertEqual(list(SLFO_OS_MINIONS), ['1.0', '1.1', '1.2', '1.3'])
        self.assertEqual(SLFO_OS_MINIONS['1.0'], (('slmicro60_minion', 'x86_64'),))
        self.assertEqual(SLFO_OS_MINIONS['1.1'], (('slmicro61_minion', 'x86_64'),))
        self.assertEqual([n for n, _ in SLFO_OS_MINIONS['1.2']], ['sles160_minion', 'slesforsap160_minion', 'slmicro62_minion'])
        self.assertEqual(
            SLFO_OS_MINIONS['1.3'],
            (('sles161_minion', 'x86_64'), ('slesforsap161_minion', 'x86_64'),
             ('opensuse161arm_minion', 'aarch64'), ('opensuse161ppc_minion', 'ppc64le')),
        )


class ApplyPullRequestTest(_Base):

    def test_client_tools_replace_the_totest_repo_on_every_sle16_minion(self):
        repos = {
            'sles160_minion': {'sles16_client_tools': 'old', 'keep': 'k'},
            'opensuse161ppc_minion': {'sles16_client_tools': 'old'},
            'debian13_minion': {'x': 'y'},
        }
        mjg.apply_slfo_pullrequest_client_tools(repos, '370')
        base = IBS_URL_PREFIX + '/SLFO:/Products:/MultiLinuxManagerTools:/PullRequest:/370:/SLES/product/repo/Multi-Linux-ManagerTools-SLE-16-'
        self.assertEqual(repos['sles160_minion'], {'keep': 'k', 'slfo_pr_370_sles160_x86_64': base + 'x86_64/'})
        self.assertEqual(repos['opensuse161ppc_minion'], {'slfo_pr_370_opensuse161ppc_ppc64le': base + 'ppc64le/'})
        self.assertEqual(repos['opensuse161arm_minion'], {'slfo_pr_370_opensuse161arm_aarch64': base + 'aarch64/'})
        self.assertEqual(repos['slmicro62_minion'], {'slfo_pr_370_slmicro62_x86_64': base + 'x86_64/'})
        for node in ('sles161_minion', 'slesforsap160_minion', 'slesforsap161_minion'):
            self.assertEqual(len(repos[node]), 1, node)
            self.assertTrue(next(iter(repos[node].values())).endswith('x86_64/'), node)
        self.assertEqual(repos['debian13_minion'], {'x': 'y'})
        self.assertEqual(len([n for n in repos if n.endswith('_minion')]), 8)

    def test_two_pull_requests_add_two_repos(self):
        repos = {}
        mjg.apply_slfo_pullrequest_client_tools(repos, '1')
        mjg.apply_slfo_pullrequest_client_tools(repos, '2')
        self.assertEqual(sorted(repos['sles160_minion']), ['slfo_pr_1_sles160_x86_64', 'slfo_pr_2_sles160_x86_64'])

    def test_os_pull_request_replaces_the_static_salt_repo(self):
        for ver, nodes in SLFO_OS_MINIONS.items():
            repos = {node: {f"{node.removesuffix('_minion')}_salt": 'old', 'keep': 'k'} for node, _ in nodes}
            mjg.apply_slfo_pullrequest_os(repos, '55', ver)
            url = f'{IBS_URL_PREFIX}/SLFO:/{ver}:/PullRequest:/55/standard/'
            self.assertEqual(sorted(repos), sorted(n for n, _ in nodes))
            for node, arch in nodes:
                short = node.removesuffix('_minion')
                self.assertEqual(repos[node], {'keep': 'k', f'slfo_pr_55_{short}_{arch}': url}, node)

    def test_os_pull_request_for_an_unknown_slfo_version_does_nothing(self):
        repos = {}
        mjg.apply_slfo_pullrequest_os(repos, '55', '9.9')
        self.assertEqual(repos, {})

    def test_mlm_packages_replace_the_totest_repos(self):
        repos = {
            'server': {'server_uyuni_tools': 'old', 'keep': 'k'},
            'proxy': {'proxy_uyuni_tools': 'old', 'retail_uyuni_tools': 'old', 'slmicro6_client_tools': 'c'},
        }
        with patch(f'{MOD}.url_exists', return_value=True) as exists:
            mjg.apply_mlm_packages_pullrequest(repos, '65', '52-micro')
        base = IBS_URL_PREFIX + '/SLFO:/Products:/Multi-Linux-Manager:/5.2:/Packages:/PullRequest:/65:/SL-Micro/product/repo/'
        self.assertEqual(repos['server'], {'keep': 'k', 'slfo_pr_65_server_uyuni_tools': base + 'Multi-Linux-Manager-Server-5.2-x86_64/'})
        self.assertEqual(repos['proxy'], {
            'slmicro6_client_tools': 'c',
            'slfo_pr_65_proxy_uyuni_tools': base + 'Multi-Linux-Manager-Proxy-5.2-x86_64/',
            'slfo_pr_65_retail_uyuni_tools': base + 'Multi-Linux-Manager-Retail-Branch-Server-5.2-x86_64/',
        })
        self.assertEqual(exists.call_args_list, [
            call(base + 'Multi-Linux-Manager-Server-5.2-x86_64/'),
            call(base + 'Multi-Linux-Manager-Proxy-5.2-x86_64/'),
            call(base + 'Multi-Linux-Manager-Retail-Branch-Server-5.2-x86_64/'),
        ])

    def test_mlm_packages_work_on_nodes_without_static_repos(self):
        repos = {}
        with patch(f'{MOD}.url_exists', return_value=True):
            mjg.apply_mlm_packages_pullrequest(repos, '65', '51-micro')
        self.assertEqual(sorted(repos['proxy']), ['slfo_pr_65_proxy_uyuni_tools', 'slfo_pr_65_retail_uyuni_tools'])
        self.assertIn('/5.1:/Packages:', repos['server']['slfo_pr_65_server_uyuni_tools'])

    def test_mlm_packages_missing_repo_stops_the_run(self):
        repos = {'server': {'server_uyuni_tools': 'old'}}
        with patch(f'{MOD}.url_exists', side_effect=lambda url: 'Proxy-5.2' not in url):
            with self.assertRaises(SystemExit) as ctx:
                mjg.apply_mlm_packages_pullrequest(repos, '65', '52-micro')
        url = mjg.mlm_packages_pullrequest_url('65', '5.2', 'Multi-Linux-Manager-Proxy-5.2-x86_64')
        self.assertEqual(
            ctx.exception.code,
            f'SLFO PullRequest 65 does not publish Multi-Linux-Manager-Proxy-5.2-x86_64, expected at {url}',
        )


class ClassifyTest(_Base):

    def _classify(self, published_fragments, ids, version='52-micro'):
        with patch(f'{MOD}.url_exists', side_effect=lambda url: any(f in url for f in published_fragments)) as exists:
            return mjg.classify_slfo_pull_requests(ids, version), exists

    def test_every_family_is_present_even_if_empty(self):
        families, _ = self._classify([], [])
        self.assertEqual(
            families,
            {'client_tools': [], 'mlm_packages': [], 'slfo_1.0': [], 'slfo_1.1': [], 'slfo_1.2': [], 'slfo_1.3': []},
        )

    def test_ids_are_sorted_in_order_and_probes_use_the_product_version(self):
        families, exists = self._classify(
            ['/PullRequest:/1:/SLES/', '/PullRequest:/2:/SL-Micro/', '/SLFO:/1.3:/PullRequest:/3/'], ['1', '2', '3'])
        self.assertEqual(families['client_tools'], ['1'])
        self.assertEqual(families['mlm_packages'], ['2'])
        self.assertEqual(families['slfo_1.3'], ['3'])
        probed = [c.args[0] for c in exists.call_args_list]
        self.assertEqual(len(probed), 18)
        self.assertEqual(probed[:6], [
            mjg.slfo_pullrequest_client_tool_url('1'),
            mjg.mlm_packages_pullrequest_url('1', '5.2', 'Multi-Linux-Manager-Server-5.2-x86_64'),
            mjg.slfo_pullrequest_os_url('1', '1.0'),
            mjg.slfo_pullrequest_os_url('1', '1.1'),
            mjg.slfo_pullrequest_os_url('1', '1.2'),
            mjg.slfo_pullrequest_os_url('1', '1.3'),
        ])

    def test_product_version_follows_the_run_version(self):
        _, exists = self._classify(['/PullRequest:/1:/SLES/'], ['1'], version='51-sles')
        self.assertTrue(any('/5.1:/Packages:' in c.args[0] and 'Server-5.1-x86_64' in c.args[0] for c in exists.call_args_list))

    def test_unknown_id_stops_the_run_listing_the_probes(self):
        with self.assertRaises(SystemExit) as ctx:
            self._classify([], ['4242'])
        text = ctx.exception.code
        self.assertTrue(text.startswith('SLFO PullRequest id 4242 was not found on IBS. Probed:\n  '))
        self.assertIn(mjg.slfo_pullrequest_client_tool_url('4242') + '\n  ', text)
        self.assertTrue(text.endswith(mjg.slfo_pullrequest_os_url('4242', '1.3')))
        self.assertEqual(text.count('\n  '), 6)

    def test_ambiguous_id_stops_the_run(self):
        with self.assertRaises(SystemExit) as ctx:
            self._classify(['/PullRequest:/9:/SLES/', '/SLFO:/1.2:/PullRequest:/9/'], ['9'])
        self.assertEqual(
            ctx.exception.code,
            'SLFO PullRequest id 9 exists in more than one project (client_tools, slfo_1.2), cannot tell which one you mean',
        )

    def test_resolution_is_logged(self):
        with self.assertLogs(level='INFO') as logs:
            self._classify(['/SLFO:/1.0:/PullRequest:/7/'], ['7'])
        self.assertIn('SLFO PullRequest 7 resolved as slfo_1.0', [r.getMessage() for r in logs.records])


class ApplyAllPullRequestsTest(_Base):

    def _families(self, **kw):
        base = {'client_tools': [], 'mlm_packages': [], 'slfo_1.0': [], 'slfo_1.1': [], 'slfo_1.2': [], 'slfo_1.3': []}
        base.update(kw)
        return base

    def test_each_family_is_applied(self):
        repos = {}
        fam = self._families(client_tools=['1', '2'], mlm_packages=['3'], **{'slfo_1.0': ['4'], 'slfo_1.3': ['5', '6']})
        with patch(f'{MOD}.classify_slfo_pull_requests', return_value=fam) as classify, \
                patch(f'{MOD}.apply_slfo_pullrequest_client_tools') as tools, \
                patch(f'{MOD}.apply_mlm_packages_pullrequest') as packages, \
                patch(f'{MOD}.apply_slfo_pullrequest_os') as os_:
            mjg.apply_slfo_pull_requests(repos, ['1', '2', '3', '4', '5', '6'], '52-micro')
        classify.assert_called_once_with(['1', '2', '3', '4', '5', '6'], '52-micro')
        self.assertEqual(tools.call_args_list, [call(repos, '1'), call(repos, '2')])
        self.assertEqual(packages.call_args_list, [call(repos, '3', '52-micro')])
        self.assertEqual(os_.call_args_list, [call(repos, '4', '1.0'), call(repos, '5', '1.3'), call(repos, '6', '1.3')])

    def test_packages_pull_requests_are_skipped_on_the_sles_variant(self):
        fam = self._families(mlm_packages=['3'])
        with patch(f'{MOD}.classify_slfo_pull_requests', return_value=fam), \
                patch(f'{MOD}.apply_mlm_packages_pullrequest') as packages:
            with self.assertLogs(level='INFO') as logs:
                mjg.apply_slfo_pull_requests({}, ['3'], '52-sles')
        packages.assert_not_called()
        self.assertIn('SLFO PullRequest 3 only applies to the micro variant, skipping it for 52-sles',
                      [r.getMessage() for r in logs.records])

    def test_skipping_one_packages_id_does_not_skip_the_others(self):
        fam = self._families(mlm_packages=['3', '4'], client_tools=['1'])
        with patch(f'{MOD}.classify_slfo_pull_requests', return_value=fam), \
                patch(f'{MOD}.apply_slfo_pullrequest_client_tools') as tools, \
                patch(f'{MOD}.apply_mlm_packages_pullrequest'):
            mjg.apply_slfo_pull_requests({}, ['1', '3', '4'], '51-sles')
        tools.assert_called_once()

    def test_every_skipped_packages_id_is_reported(self):
        fam = self._families(mlm_packages=['3', '4'])
        with patch(f'{MOD}.classify_slfo_pull_requests', return_value=fam), \
                self.assertLogs(level='INFO') as logs:
            mjg.apply_slfo_pull_requests({}, ['3', '4'], '51-sles')
        messages = [r.getMessage() for r in logs.records]
        self.assertIn('SLFO PullRequest 3 only applies to the micro variant, skipping it for 51-sles', messages)
        self.assertIn('SLFO PullRequest 4 only applies to the micro variant, skipping it for 51-sles', messages)


class WarnUnresolvedTest(_Base):
    TOTEST = 'http://h/ToTest/product/repo/a/'

    def _run(self, repos, published):
        with patch(f'{MOD}.probe_url', side_effect=lambda u: published) as probe:
            with self.assertLogs(level='WARNING') as logs:
                logging.getLogger().warning('sentinel')
                mjg.warn_on_unresolved_uyuni_tools_repos(repos)
        return probe, [r.getMessage() for r in logs.records if r.getMessage() != 'sentinel']

    def test_published_repos_are_silent(self):
        probe, messages = self._run({'server': {'server_uyuni_tools': self.TOTEST}}, True)
        self.assertEqual(messages, [])
        probe.assert_called_once_with(self.TOTEST)

    def test_absent_repo_is_reported(self):
        _, messages = self._run({'proxy': {'proxy_uyuni_tools': self.TOTEST}}, False)
        self.assertEqual(messages, [f'proxy: proxy_uyuni_tools does not exist on IBS: {self.TOTEST}'])

    def test_unanswered_probe_is_reported(self):
        _, messages = self._run({'server': {'server_uyuni_tools': self.TOTEST}}, None)
        self.assertEqual(messages, [f'server: server_uyuni_tools could not be checked on IBS: {self.TOTEST}'])

    def test_only_totest_uyuni_tools_repos_of_server_and_proxy_are_probed(self):
        repos = {
            'server': {'server_uyuni_tools': 'http://h/PullRequest/x/', 'other': self.TOTEST,
                       'server_uyuni_tools_x': self.TOTEST},
            'proxy': {'slmicro6_client_tools': self.TOTEST},
            'sles160_minion': {'foo_uyuni_tools': self.TOTEST},
        }
        with patch(f'{MOD}.probe_url') as probe, patch(f'{MOD}.url_exists') as exists:
            mjg.warn_on_unresolved_uyuni_tools_repos(repos)
        probe.assert_not_called()
        exists.assert_not_called()

    def test_missing_nodes_are_fine(self):
        mjg.warn_on_unresolved_uyuni_tools_repos({})

    def test_a_repo_that_does_not_match_does_not_stop_the_scan(self):
        repos = {'server': {'other': self.TOTEST, 'a_uyuni_tools': 'http://h/PullRequest/', 'server_uyuni_tools': self.TOTEST}}
        probe, _ = self._run(repos, True)
        probe.assert_called_once_with(self.TOTEST)

    def test_both_nodes_are_checked(self):
        repos = {'server': {'server_uyuni_tools': self.TOTEST}, 'proxy': {'retail_uyuni_tools': self.TOTEST + 'r/'}}
        probe, _ = self._run(repos, True)
        self.assertEqual(probe.call_count, 2)

    def test_an_unanswered_probe_never_ends_the_run(self):
        with patch(f'{MOD}.probe_url', return_value=None):
            with self.assertLogs(level='WARNING'):
                mjg.warn_on_unresolved_uyuni_tools_repos({'server': {'server_uyuni_tools': self.TOTEST}})


class FindValidReposTest(_Base):
    """find_valid_repos against a stand-in IBS."""

    def _run(self, mi_ids, version, answers, *, slfo=None, **kwargs):
        cwd = self.in_temp_dir()
        session = _FakeSession(answers)
        with patch(f'{MOD}.get_session', return_value=session), \
                patch(f'{MOD}.probe_url', return_value=True):
            mjg.find_valid_repos(mi_ids, version, slfo, **kwargs)
        result = json.loads(Path(cwd, 'custom_repositories.json').read_text(encoding='utf-8'))
        return result, session

    def _url(self, mi, suffix):
        return f'{IBS_MAINTENANCE_URL_PREFIX}{mi}{suffix}'

    def test_found_repositories_end_up_in_the_json_with_the_static_ones(self):
        deb = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        ubu = '/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-24.04_x86_64/'
        result, session = self._run(
            {'1234', '5678'}, '52-micro',
            {self._url('1234', deb): 200, self._url('5678', ubu): 200, self._url('5678', deb): 404})
        self.assertEqual(result['debian13_minion'], {'1234': self._url('1234', deb)})
        self.assertEqual(result['ubuntu2404_minion'], {'5678': self._url('5678', ubu)})
        static, dynamic = mjg.get_version_nodes('52-micro')['static'], mjg.get_version_nodes('52-micro')['dynamic']
        for node in static:
            self.assertIn(node, result)
        self.assertIn('server_uyuni_tools', result['server'])
        self.assertNotIn('raspios13_minion', result)
        self.assertEqual(len(session.calls), 2 * len({s for v in dynamic.values() for s in v}))

    def test_found_repos_of_two_incidents_for_one_node_are_both_kept(self):
        suffix = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        result, _ = self._run({'1', '2'}, '51-micro', {self._url('1', suffix): 200, self._url('2', suffix): 204})
        self.assertEqual(result['debian13_minion'], {'1': self._url('1', suffix), '2': self._url('2', suffix)})

    def test_one_incident_found_for_two_repos_of_one_node_gets_a_suffixed_key(self):
        a = '/SUSE_Updates_MultiLinuxManagerTools_SLE-15_x86_64/'
        b = '/SUSE_Updates_SLE-Module-Systems-Management_15-SP4_x86_64/'
        result, _ = self._run({'9'}, '51-micro', {self._url('9', a): 200, self._url('9', b): 200})
        self.assertEqual(sorted(result['sles15sp4_minion']), ['9', '9_1'])
        self.assertEqual(sorted(result['sles15sp4_minion'].values()), sorted([self._url('9', a), self._url('9', b)]))

    def test_static_repos_alone_are_enough(self):
        result, session = self._run(set(), '52-micro', {})
        self.assertEqual(session.calls, [])
        self.assertEqual(result, json.loads(json.dumps(
            {n: r for n, r in mjg.get_version_nodes('52-micro')['static'].items()})))

    def test_nothing_checked_nothing_found_for_sles_without_static_repos(self):
        cwd = self.in_temp_dir()
        with patch.dict(mjg.nodes_by_version, {'51-sles': {'static': {}, 'dynamic': {}}}):
            with self.assertRaises(SystemExit):
                mjg.find_valid_repos(set(), '51-sles')
        self.assertEqual(os.listdir(cwd), [])

    def test_unknown_version(self):
        with self.assertRaises(ValueError):
            mjg.find_valid_repos({'1'}, '50-sles')

    def test_requests_use_the_check_timeouts(self):
        _, session = self._run({'1'}, '51-sles', {})
        self.assertTrue(session.calls)
        for _url, kwargs in session.calls:
            self.assertEqual(kwargs, {'timeout': (5, 15)})

    def test_progress_is_logged(self):
        suffix = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        with self.assertLogs(level='INFO') as logs:
            self._run({'1'}, '51-micro', {self._url('1', suffix): 200}, max_workers=3)
        messages = [r.getMessage() for r in logs.records]
        total = sum(len(v) for v in mjg.get_version_nodes('51-micro')['dynamic'].values())
        self.assertIn(f'Checking {total} repository URLs in parallel (max_workers=3)', messages)
        self.assertIn(f'Found 1 valid repositories out of {total} checked', messages)

    def test_found_count_adds_up(self):
        a = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        b = '/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-24.04_x86_64/'
        c = '/SUSE_Updates_MultiLinuxManagerTools_Ubuntu-22.04_x86_64/'
        with self.assertLogs(level='INFO') as logs:
            self._run({'1'}, '51-micro', {self._url('1', a): 200, self._url('1', b): 200, self._url('1', c): 200})
        total = sum(len(v) for v in mjg.get_version_nodes('51-micro')['dynamic'].values())
        self.assertIn(f'Found 3 valid repositories out of {total} checked', [r.getMessage() for r in logs.records])

    def test_a_version_without_static_or_dynamic_nodes_is_tolerated(self):
        cwd = self.in_temp_dir()
        with patch.dict(mjg.nodes_by_version, {'51-sles': {'dynamic': {}}}):
            with self.assertRaises(SystemExit):  # nothing at all to write
                mjg.find_valid_repos(set(), '51-sles')
        with patch.dict(mjg.nodes_by_version, {'51-sles': {'static': {'n': {'a': 'http://x/'}}}}), \
                patch(f'{MOD}.get_session', return_value=_FakeSession()):
            mjg.find_valid_repos({'1'}, '51-sles')
        self.assertEqual(json.loads(Path(cwd, 'custom_repositories.json').read_text()), {'n': {'a': 'http://x/'}})

    def test_default_worker_count(self):
        with patch(f'{MOD}.ThreadPoolExecutor', wraps=mjg.ThreadPoolExecutor) as pool:
            self._run({'1'}, '51-micro', {})
        pool.assert_called_once_with(max_workers=20)

    def test_worker_count_is_passed_through(self):
        with patch(f'{MOD}.ThreadPoolExecutor', wraps=mjg.ThreadPoolExecutor) as pool:
            self._run({'1'}, '51-micro', {}, max_workers=2)
        pool.assert_called_once_with(max_workers=2)

    def test_one_failed_check_aborts_without_writing(self):
        cwd = self.in_temp_dir()
        suffix = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        session = _FakeSession({self._url('1', suffix): 500})
        with patch(f'{MOD}.get_session', return_value=session), self.assertLogs(level='ERROR') as logs:
            with self.assertRaises(SystemExit) as ctx:
                mjg.find_valid_repos({'1'}, '52-micro')
        self.assertIn('1 of the repository checks never completed', ctx.exception.code)
        self.assertEqual(os.listdir(cwd), [])
        self.assertEqual(logs.records[0].getMessage(), f'No answer for 1{suffix}: HTTP 500')

    def test_the_unanswered_checks_are_all_reported(self):
        self.in_temp_dir()
        with patch(f'{MOD}.get_session', return_value=_FakeSession({})), \
                patch(f'{MOD}.create_url', side_effect=requests.ConnectionError('boom')), \
                self.assertLogs(level='ERROR') as logs:
            with self.assertRaises(SystemExit) as ctx:
                mjg.find_valid_repos({'1', '2'}, '52-sles')
        total = 2 * sum(len(v) for v in mjg.get_version_nodes('52-sles')['dynamic'].values())
        self.assertEqual(len(logs.records), total)
        self.assertTrue(ctx.exception.code.startswith(f'{total} of the repository checks'))

    def test_slfo_pull_requests_are_applied_after_the_checks(self):
        self.in_temp_dir()
        order = []
        with patch(f'{MOD}.create_url', side_effect=lambda *a: order.append('check') or ''), \
                patch(f'{MOD}.apply_slfo_pull_requests', side_effect=lambda *a: order.append('apply')) as apply, \
                patch(f'{MOD}.warn_on_unresolved_uyuni_tools_repos', side_effect=lambda *a: order.append('warn')), \
                patch(f'{MOD}.validate_and_store_results', side_effect=lambda *a: order.append('store')) as store:
            mjg.find_valid_repos({'1'}, '52-micro', ['370'])
        self.assertEqual(order[-3:], ['apply', 'warn', 'store'])
        repos = apply.call_args.args[0]
        self.assertEqual(apply.call_args.args[1:], (['370'], '52-micro'))
        self.assertIs(store.call_args.args[1], repos)
        self.assertEqual(store.call_args.args[0], {'1'})

    def test_no_slfo_pull_requests_no_application(self):
        self.in_temp_dir()
        with patch(f'{MOD}.apply_slfo_pull_requests') as apply, \
                patch(f'{MOD}.get_session', return_value=_FakeSession()), \
                patch(f'{MOD}.probe_url', return_value=True):
            mjg.find_valid_repos({'1'}, '52-micro', [])
            mjg.find_valid_repos({'1'}, '52-micro', None)
        apply.assert_not_called()

    def test_slfo_pull_requests_are_refused_for_53_beta(self):
        for version in ('53-sles-beta', '53-micro-beta'):
            with patch(f'{MOD}.get_session', return_value=_FakeSession()), \
                    patch(f'{MOD}.probe_url', return_value=True):
                with self.assertRaises(ValueError) as ctx:
                    mjg.find_valid_repos({'1'}, version, ['370'])
            self.assertEqual(
                str(ctx.exception),
                f"SLFO PullRequest id is only supported for 51-* and 52-* versions (got '{version}')",
            )

    def test_slfo_pull_requests_are_refused_for_a_beta_version_that_looks_supported(self):
        with patch.dict(mjg.nodes_by_version, {'52-sles-beta': {'static': {}, 'dynamic': {}}}), \
                patch(f'{MOD}.apply_slfo_pull_requests') as apply:
            with self.assertRaises(ValueError) as ctx:
                mjg.find_valid_repos({'1'}, '52-sles-beta', ['370'])
        self.assertEqual(
            str(ctx.exception),
            "SLFO PullRequest id is not supported for beta versions (got '52-sles-beta'); beta uses :ToTest automatically",
        )
        apply.assert_not_called()

    def test_unresolved_totest_repos_are_warned_about(self):
        self.in_temp_dir()
        with patch(f'{MOD}.get_session', return_value=_FakeSession()), \
                patch(f'{MOD}.probe_url', return_value=False), \
                self.assertLogs(level='WARNING') as logs:
            mjg.find_valid_repos({'1'}, '52-micro')
        messages = [r.getMessage() for r in logs.records]
        self.assertTrue(any(m.startswith('server: server_uyuni_tools does not exist on IBS') for m in messages))


class MainTest(_Base):

    def _main(self, argv, *, found=None, embargoed=(), osc_ids=None):
        osc = MagicMock()
        osc.find_maintenance_incidents.return_value = osc_ids if osc_ids is not None else {'900', '901'}
        osc.mi_is_under_embargo.side_effect = lambda mi: mi in embargoed
        with patch.object(sys, 'argv', ['maintenance_json_generator.py', *argv]), \
                patch(f'{MOD}.IbsOscClient', return_value=osc) as client_cls, \
                patch(f'{MOD}.find_valid_repos') as find, \
                patch(f'{MOD}.setup_logging') as setup:
            mjg.main()
        return osc, find, setup, client_cls

    def test_logging_is_set_up_and_one_client_is_created(self):
        _osc, _find, setup, client_cls = self._main(['-v', '52-sles', '-i', '1'])
        setup.assert_called_once_with()
        client_cls.assert_called_once_with()

    def test_ids_from_the_command_line_are_used_without_asking_osc(self):
        osc, find, _setup, _c = self._main(['-v', '52-sles', '-i', '1,2'])
        osc.find_maintenance_incidents.assert_not_called()
        osc.mi_is_under_embargo.assert_not_called()
        find.assert_called_once_with({'1', '2'}, '52-sles', [])

    def test_ids_from_a_file_are_used(self):
        osc, find, _s, _c = self._main(['-v', '51-micro', '-f', str(TESTDATA / 'mjg_mi_ids_spaced.txt')])
        osc.find_maintenance_incidents.assert_not_called()
        find.assert_called_once_with({'4001', '4002', '4003'}, '51-micro', [])

    def test_without_ids_the_open_incidents_are_looked_up(self):
        osc, find, _s, _c = self._main(['-v', '52-sles'], osc_ids={'7', '8'})
        osc.find_maintenance_incidents.assert_called_once_with()
        find.assert_called_once_with({'7', '8'}, '52-sles', [])

    def test_the_embargo_check_drops_the_incidents_under_embargo(self):
        osc, find, _s, _c = self._main(['-v', '52-sles', '-i', '1', '2', '3', '-e'], embargoed={'2'})
        self.assertEqual(sorted(c.args[0] for c in osc.mi_is_under_embargo.call_args_list), ['1', '2', '3'])
        find.assert_called_once_with({'1', '3'}, '52-sles', [])

    def test_the_embargo_check_also_applies_to_looked_up_incidents(self):
        _osc, find, _s, _c = self._main(['-v', '52-sles', '--no_embargo'], embargoed={'900'}, osc_ids={'900', '901'})
        find.assert_called_once_with({'901'}, '52-sles', [])

    def test_everything_under_embargo_leaves_an_empty_set(self):
        _osc, find, _s, _c = self._main(['-v', '52-sles', '-i', '1', '-e'], embargoed={'1'})
        find.assert_called_once_with(set(), '52-sles', [])

    def test_slfo_pull_requests_are_passed_on_and_logged(self):
        with self.assertLogs(level='INFO') as logs:
            _osc, find, _s, _c = self._main(['-v', '52-micro', '-i', '1', '-s', '370,65'])
        find.assert_called_once_with({'1'}, '52-micro', ['370', '65'])
        self.assertIn("SLFO PullRequest ids: ['370', '65']", [r.getMessage() for r in logs.records])

    def test_the_final_messages_name_the_output_file(self):
        with self.assertLogs(level='INFO') as logs:
            self._main(['-v', '52-sles', '-i', '1'])
        messages = [r.getMessage() for r in logs.records]
        self.assertIn('MI IDs: {\'1\'}', messages)
        self.assertIn('JSON file generated successfully: custom_repositories.json', messages)
        self.assertIn('You can open it with: cat custom_repositories.json', messages)
        self.assertNotIn('Remove MIs under embargo', messages)

    def test_the_embargo_step_is_logged(self):
        with self.assertLogs(level='INFO') as logs:
            self._main(['-v', '52-sles', '-i', '1', '-e'])
        self.assertIn('Remove MIs under embargo', [r.getMessage() for r in logs.records])

    def test_53_beta_versions_warn_about_placeholders(self):
        for version in ('53-sles-beta', '53-micro-beta'):
            with self.assertLogs(level='WARNING') as logs:
                self._main(['-v', version, '-i', '1'])
            messages = [r.getMessage() for r in logs.records]
            self.assertEqual(len(messages), 5)
            self.assertEqual(messages[0], '=' * 80)
            self.assertEqual(messages[4], '=' * 80)
            self.assertEqual(messages[1], 'WARNING: 53-*-beta versions are PLACEHOLDERS and not yet ready for production!')
            self.assertEqual(messages[2], 'URLs in v53_nodes.py need to be updated when 5.3 beta project is created.')
            self.assertEqual(messages[3], 'The generated JSON may contain incorrect or non-existent repository URLs.')

    def test_stable_versions_do_not_warn(self):
        for version in ('51-sles', '51-micro', '52-sles', '52-micro'):
            with self.assertNoLogs(level='WARNING'):
                self._main(['-v', version, '-i', '1'])

    def test_a_command_line_error_stops_before_anything_happens(self):
        osc = MagicMock()
        with patch.object(sys, 'argv', ['x', '-v', '99']), \
                patch(f'{MOD}.IbsOscClient', return_value=osc), \
                patch(f'{MOD}.find_valid_repos') as find, \
                patch.object(sys, 'stderr', io.StringIO()):
            with self.assertRaises(SystemExit) as ctx:
                mjg.main()
        self.assertEqual(ctx.exception.code, 2)
        find.assert_not_called()

    def test_end_to_end_with_a_stand_in_ibs(self):
        cwd = self.in_temp_dir()
        suffix = '/SUSE_Updates_MultiLinuxManagerTools_Debian-13_x86_64/'
        session = _FakeSession({f'{IBS_MAINTENANCE_URL_PREFIX}777{suffix}': 200})
        osc = MagicMock()
        with patch.object(sys, 'argv', ['x', '-v', '51-micro', '-i', '777']), \
                patch(f'{MOD}.IbsOscClient', return_value=osc), \
                patch(f'{MOD}.get_session', return_value=session), \
                patch(f'{MOD}.probe_url', return_value=True):
            mjg.main()
        result = json.loads(Path(cwd, JSON_OUTPUT_FILE_NAME).read_text(encoding='utf-8'))
        self.assertEqual(result['debian13_minion'], {'777': f'{IBS_MAINTENANCE_URL_PREFIX}777{suffix}'})
        self.assertIn('slmicro60_minion', result)

    def test_end_to_end_a_run_without_any_matching_repository_still_writes_the_static_ones(self):
        cwd = self.in_temp_dir()
        with patch.object(sys, 'argv', ['x', '-v', '52-micro', '-i', '1']), \
                patch(f'{MOD}.IbsOscClient', return_value=MagicMock()), \
                patch(f'{MOD}.get_session', return_value=_FakeSession()), \
                patch(f'{MOD}.probe_url', return_value=True), \
                self.assertLogs(level='WARNING') as logs:
            mjg.main()
        self.assertTrue(os.path.exists(Path(cwd, JSON_OUTPUT_FILE_NAME)))
        self.assertTrue(any("MI IDs ['1'] have no repository" in r.getMessage() for r in logs.records))


class ScriptEntryPointTest(_Base):

    def test_running_the_script_without_arguments_prints_the_usage(self):
        out = io.StringIO()
        with patch.object(sys, 'argv', [str(SCRIPT)]), patch.object(sys, 'stdout', out), \
                patch('ibs_osc_client.IbsOscClient') as client_cls:
            with self.assertRaises(SystemExit) as ctx:
                runpy.run_path(str(SCRIPT), run_name='__main__')
        self.assertEqual(ctx.exception.code, 0)
        self.assertIn('usage:', out.getvalue())
        client_cls.assert_not_called()

    def test_importing_the_script_does_not_run_it(self):
        with patch.object(sys, 'argv', [str(SCRIPT)]), \
                patch('ibs_osc_client.IbsOscClient') as client_cls:
            runpy.run_path(str(SCRIPT), run_name='not_main')
        client_cls.assert_not_called()


if __name__ == '__main__':
    unittest.main()
