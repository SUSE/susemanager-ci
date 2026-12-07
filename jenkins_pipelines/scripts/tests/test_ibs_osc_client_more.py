"""Tests for IbsOscClient and SmashClient with osc, the file system and HTTP mocked."""

from datetime import date
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import xml.etree.ElementTree as ET

import requests

from json_generator import ibs_osc_client
from json_generator.ibs_osc_client import IBS_API_URL, IbsOscClient
from json_generator.smash_client import SMASH_EMBARGO_ENDPOINT, SmashClient

CLIENT = 'json_generator.ibs_osc_client'


def _attributes_xml(embargo: str | None, name: str = 'EmbargoDate') -> str:
    if embargo is None:
        return '<attributes></attributes>'
    return f'<attributes><attribute namespace="OBS" name="{name}"><value>{embargo}</value></attribute></attributes>'


class _InTempDir:
    """A mixin for a TestCase: the helper is not a test, so it must not sit in a TestCase class itself."""

    def enter_temp_dir(self) -> str:
        old = os.getcwd()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.addCleanup(os.chdir, old)
        os.chdir(tmp.name)
        return os.getcwd()


class OscCommandTest(unittest.TestCase):

    def setUp(self):
        self.client = IbsOscClient()

    def test_init_state(self):
        self.assertEqual(IBS_API_URL, 'https://api.suse.de')
        self.assertEqual(self.client._api_url, 'https://api.suse.de')
        self.assertEqual(self.client._current_date, date.today())
        self.assertEqual(type(self.client._smash_client).__name__, 'SmashClient')
        self.assertIsNot(IbsOscClient()._smash_client, self.client._smash_client)

    @patch(f'{CLIENT}.subprocess.run')
    def test_runs_osc_against_the_ibs_api_through_a_shell(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess([], 0, stdout=b'out', stderr=b'')
        self.assertEqual(self.client._osc_command('meta attribute X'), 'out')
        mock_run.assert_called_once_with(
            ['osc --apiurl https://api.suse.de meta attribute X'],
            shell=True, check=True,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )

    @patch(f'{CLIENT}.subprocess.run')
    def test_output_is_decoded_as_utf8(self, mock_run):
        mock_run.return_value = subprocess.CompletedProcess([], 0, stdout='Zürich €\n'.encode('utf-8'), stderr=b'')
        self.assertEqual(self.client._osc_command('x'), 'Zürich €\n')

    @patch(f'{CLIENT}.subprocess.run')
    def test_a_failing_osc_raises(self, mock_run):
        mock_run.side_effect = subprocess.CalledProcessError(1, 'osc')
        with self.assertRaises(subprocess.CalledProcessError):
            self.client._osc_command('x')


class FindMaintenanceIncidentsTest(unittest.TestCase):

    def setUp(self):
        self.client = IbsOscClient()

    def test_default_query_is_the_open_requests_of_qam_manager(self):
        with patch.object(self.client, '_osc_command', return_value='') as osc:
            self.assertEqual(self.client.find_maintenance_incidents(), set())
        osc.assert_called_once_with('qam open -G qam-manager')

    def test_status_and_group_are_passed_through(self):
        with patch.object(self.client, '_osc_command', return_value='') as osc:
            self.client.find_maintenance_incidents(status='review', group='qam-sle')
        osc.assert_called_once_with('qam review -G qam-sle')

    def test_an_empty_group_leaves_out_the_group_option(self):
        with patch.object(self.client, '_osc_command', return_value='') as osc:
            self.client.find_maintenance_incidents(group='')
        osc.assert_called_once_with('qam open')

    def test_only_review_request_lines_are_parsed_and_ids_are_unique(self):
        output = (
            "ReviewRequest:SUSE:Maintenance:11111:222222  \n"
            "some header line SUSE:Maintenance:99999:1\n"
            "ReviewRequest:SUSE:Maintenance:33333\n"
            "  ReviewRequest:SUSE:Maintenance:11111:222223\n"
            "\n"
        )
        with patch.object(self.client, '_osc_command', return_value=output):
            self.assertEqual(self.client.find_maintenance_incidents(), {'11111', '33333'})

    def test_trailing_whitespace_does_not_end_up_in_the_id(self):
        with patch.object(self.client, '_osc_command', return_value="ReviewRequest:SUSE:Maintenance:44444 \t\n"):
            self.assertEqual(self.client.find_maintenance_incidents(), {'44444'})


class EmbargoTest(unittest.TestCase):

    def setUp(self):
        self.client = IbsOscClient()
        self.client._current_date = date(2026, 6, 15)

    def _check(self, xml: str, **kwargs):
        with patch.object(self.client, '_osc_command', return_value=xml) as osc, \
                patch.object(self.client, '_mi_has_issues_under_embargo', return_value='patchinfo') as pi:
            result = self.client.mi_is_under_embargo('1234', **kwargs)
        return result, osc, pi

    def test_no_deprecation_warning_for_the_attribute_element(self):
        # `if element:` is deprecated since Python 3.12 (the truth value of an Element is whether it has children)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter('error')
            self._check(_attributes_xml('2026-06-20'))
            self._check(_attributes_xml(None))

    def test_the_embargo_attribute_of_the_incident_is_read(self):
        _result, osc, _pi = self._check(_attributes_xml(None))
        osc.assert_called_once_with('meta attribute SUSE:Maintenance:1234')

    def test_no_embargo_attribute(self):
        result, _osc, pi = self._check(_attributes_xml(None))
        self.assertIs(result, False)
        pi.assert_not_called()

    def test_an_attribute_with_another_name_is_not_an_embargo(self):
        result, _osc, pi = self._check(_attributes_xml('2030-01-01', name='Other'))
        self.assertIs(result, False)
        pi.assert_not_called()

    def test_an_embargo_attribute_without_value_is_not_an_embargo(self):
        xml = '<attributes><attribute namespace="OBS" name="EmbargoDate"></attribute></attributes>'
        result, _osc, pi = self._check(xml)
        self.assertIs(result, False)
        pi.assert_not_called()

    def test_embargo_in_the_future(self):
        result, _osc, pi = self._check(_attributes_xml('2026-06-16'))
        self.assertIs(result, True)
        pi.assert_not_called()

    def test_embargo_ending_today_is_still_an_embargo(self):
        result, _osc, pi = self._check(_attributes_xml('2026-06-15'))
        self.assertIs(result, True)
        pi.assert_not_called()

    def test_embargo_with_time_and_zone(self):
        result, _osc, _pi = self._check(_attributes_xml('2026-06-15 10:00 UTC'))
        self.assertIs(result, True)

    def test_a_lifted_embargo_is_double_checked_in_the_patchinfo(self):
        result, _osc, pi = self._check(_attributes_xml('2026-06-14'))
        self.assertEqual(result, 'patchinfo')
        pi.assert_called_once_with('1234')

    def test_a_lifted_embargo_without_patchinfo_check(self):
        result, _osc, pi = self._check(_attributes_xml('2026-06-14'), patchinfo_check=False)
        self.assertIs(result, False)
        pi.assert_not_called()

    def test_the_patchinfo_check_is_on_by_default(self):
        with patch.object(self.client, '_osc_command', return_value=_attributes_xml('2020-01-01')), \
                patch.object(self.client, '_mi_has_issues_under_embargo', return_value=True) as pi:
            self.assertTrue(self.client.mi_is_under_embargo('1'))
        pi.assert_called_once_with('1')

    def test_an_unparsable_embargo_date_is_an_error(self):
        with self.assertRaises(ValueError):
            self._check(_attributes_xml('15.06.2026'))

    def test_the_decision_is_logged(self):
        with self.assertLogs(level='INFO') as logs:
            self._check(_attributes_xml('2026-06-16'))
        text = '\n'.join(logs.output)
        self.assertIn('MI 1234 - checking embargo', text)
        self.assertIn('MI 1234 is under embargo until 2026-06-16. Today is 2026-06-15', text)

    def test_the_lifted_embargo_and_the_double_check_are_logged(self):
        with self.assertLogs(level='INFO') as logs:
            self._check(_attributes_xml('2026-06-14'))
        messages = [r.getMessage() for r in logs.records]
        self.assertIn('\tMI 1234 embargo was lifted after 2026-06-14. Today is 2026-06-15', messages)
        self.assertIn('\tDouble checking _patchinfo file for issues under embargo in SMASH ...', messages)

    def test_no_embargo_is_logged(self):
        with self.assertLogs(level='INFO') as logs:
            self._check(_attributes_xml(None))
        self.assertIn('\tMI 1234 is not under embargo\n', [r.getMessage() for r in logs.records])

    def test_the_date_formats(self):
        self.assertEqual(IbsOscClient._EMBARGO_END_DATE_FORMATS, {'%Y-%m-%d %H:%M %Z', '%Y-%m-%d'})

    def test_parse_embargo_date_values(self):
        self.assertEqual(self.client._parse_embargo_date('2027-02-03'), date(2027, 2, 3))
        self.assertEqual(self.client._parse_embargo_date('2027-02-03 23:59 UTC'), date(2027, 2, 3))

    def test_parse_embargo_date_error_names_the_value(self):
        with self.assertRaises(ValueError) as ctx:
            self.client._parse_embargo_date('tomorrow')
        self.assertEqual(
            str(ctx.exception),
            'Failed to parse OBS:EmbargoDate value tomorrow with all available date formats',
        )

    def test_parse_embargo_date_logs_every_failure(self):
        with self.assertLogs(level='ERROR') as logs:
            with self.assertRaises(ValueError):
                self.client._parse_embargo_date('nonsense')
        self.assertEqual(len(logs.records), 2)
        for record in logs.records:
            self.assertIn('Invalid date format', record.getMessage())
            self.assertIn('OBS:EmbargoDate value nonsense', record.getMessage())


class PatchinfoIssuesTest(unittest.TestCase):

    def setUp(self):
        self.client = IbsOscClient()

    def test_issue_ids_per_tracker(self):
        def parse(xml):
            return self.client._parse_xml_issue(ET.fromstring(xml))
        self.assertEqual(parse('<issue id="12" tracker="bnc"/>'), 'bnc#12')
        self.assertEqual(parse('<issue id="2024-1" tracker="cve"/>'), 'CVE-2024-1')
        self.assertEqual(parse('<issue id="PED-5" tracker="jsc"/>'), 'JSC-PED-5')

    def test_the_issues_of_a_patchinfo_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '_patchinfo'
            path.write_text(
                '<patchinfo><issue id="1" tracker="bnc">a</issue><issue id="2" tracker="bnc">b</issue>'
                '<issue id="2024-5" tracker="cve">c</issue><issue id="1" tracker="bnc">dup</issue>'
                '<other><issue id="9" tracker="bnc"/></other></patchinfo>',
                encoding='utf-8',
            )
            self.assertEqual(
                self.client._get_patchinfo_issues_ids(str(path)),
                {'bnc#1', 'bnc#2', 'CVE-2024-5'},
            )

    def test_a_patchinfo_without_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / '_patchinfo'
            path.write_text('<patchinfo></patchinfo>', encoding='utf-8')
            self.assertEqual(self.client._get_patchinfo_issues_ids(str(path)), set())

    def test_the_intersection_with_smash_decides(self):
        client = self.client
        with patch.object(client, '_checkout_mi_patchinfo', return_value='/tmp/p') as checkout, \
                patch.object(client, '_get_patchinfo_issues_ids', return_value={'bnc#1', 'CVE-1'}) as issues, \
                patch.object(client._smash_client, 'get_embargoed_bugs_ids', return_value={'CVE-1', 'bnc#7'}):
            self.assertIs(client._mi_has_issues_under_embargo('55'), True)
        checkout.assert_called_once_with('55')
        issues.assert_called_once_with('/tmp/p')

    def test_the_patchinfo_verdict_is_logged(self):
        client = self.client
        with patch.object(client, '_checkout_mi_patchinfo', return_value='/tmp/p'), \
                patch.object(client, '_get_patchinfo_issues_ids', return_value={'bnc#1'}), \
                patch.object(client._smash_client, 'get_embargoed_bugs_ids', return_value={'bnc#1'}):
            with self.assertLogs(level='INFO') as logs:
                client._mi_has_issues_under_embargo('55')
        self.assertEqual(
            logs.records[0].getMessage(),
            "\tMI #55 patchinfo contains bugs that are still under embargo in SMASH: {'bnc#1'}\n")
        with patch.object(client, '_checkout_mi_patchinfo', return_value='/tmp/p'), \
                patch.object(client, '_get_patchinfo_issues_ids', return_value={'bnc#1'}), \
                patch.object(client._smash_client, 'get_embargoed_bugs_ids', return_value=set()):
            with self.assertLogs(level='INFO') as logs:
                client._mi_has_issues_under_embargo('55')
        self.assertEqual(logs.records[0].getMessage(), '\tMI #55 patchinfo contains no bug under embargo in SMASH\n')

    def test_no_common_issue_means_no_embargo(self):
        client = self.client
        with patch.object(client, '_checkout_mi_patchinfo', return_value='/tmp/p'), \
                patch.object(client, '_get_patchinfo_issues_ids', return_value={'bnc#1'}), \
                patch.object(client._smash_client, 'get_embargoed_bugs_ids', return_value={'bnc#2'}):
            self.assertIs(client._mi_has_issues_under_embargo('55'), False)

    def test_an_empty_patchinfo_means_no_embargo(self):
        client = self.client
        with patch.object(client, '_checkout_mi_patchinfo', return_value='/tmp/p'), \
                patch.object(client, '_get_patchinfo_issues_ids', return_value=set()), \
                patch.object(client._smash_client, 'get_embargoed_bugs_ids', return_value={'bnc#2'}):
            self.assertIs(client._mi_has_issues_under_embargo('55'), False)


class CheckoutPatchinfoTest(_InTempDir, unittest.TestCase):

    def test_only_the_patchinfo_file_is_kept(self):
        cwd = self.enter_temp_dir()
        client = IbsOscClient()

        def fake_checkout(cmd):
            mi_dir = Path('SUSE:Maintenance:777') / 'patchinfo'
            mi_dir.mkdir(parents=True)
            (mi_dir / '_patchinfo').write_text('<patchinfo/>', encoding='utf-8')
            (mi_dir / 'other.txt').write_text('x', encoding='utf-8')
            return ''

        with patch.object(client, '_osc_command', side_effect=fake_checkout) as osc:
            result = client._checkout_mi_patchinfo('777')

        osc.assert_called_once_with('checkout SUSE:Maintenance:777/patchinfo')
        self.assertEqual(result, os.path.join(cwd, 'MI_777_patchinfo'))
        self.assertEqual(Path(result).read_text(encoding='utf-8'), '<patchinfo/>')
        self.assertEqual(sorted(os.listdir(cwd)), ['MI_777_patchinfo'])

    def test_a_missing_patchinfo_file_is_an_error(self):
        self.enter_temp_dir()
        client = IbsOscClient()
        with patch.object(client, '_osc_command', return_value=''):
            with self.assertRaises(FileNotFoundError):
                client._checkout_mi_patchinfo('777')


class SmashClientTest(unittest.TestCase):

    @staticmethod
    def _response(payload, ok=True):
        res = MagicMock()
        res.ok = ok
        res.json.return_value = payload
        if not ok:
            res.raise_for_status.side_effect = requests.HTTPError('503')
        return res

    def test_endpoint(self):
        self.assertEqual(SMASH_EMBARGO_ENDPOINT, 'https://smash.suse.de/api/embargoed-bugs/')

    @patch('requests.get')
    def test_bugs_and_cves_are_collected(self, mock_get):
        mock_get.return_value = self._response([
            {'bug': {'name': 'bnc#1'}, 'cves': [{'name': 'CVE-1'}, {'name': 'CVE-2'}]},
            {'bug': {'name': 'bnc#2'}},
            {'bug': {'name': 'bnc#3'}, 'cves': []},
            {'bug': {'name': 'bnc#1'}, 'cves': [{'name': 'CVE-2'}]},
        ])
        ids = SmashClient().get_embargoed_bugs_ids()
        self.assertEqual(ids, {'bnc#1', 'bnc#2', 'bnc#3', 'CVE-1', 'CVE-2'})
        # With a timeout: a SMASH that does not answer must not block the pipeline for ever
        mock_get.assert_called_once_with(SMASH_EMBARGO_ENDPOINT, timeout=60)

    @patch('requests.get')
    def test_a_smash_that_does_not_answer_is_an_error_and_is_not_cached(self, mock_get):
        mock_get.side_effect = [requests.exceptions.Timeout('no answer'), self._response([{'bug': {'name': 'bnc#1'}}])]
        client = SmashClient()
        with self.assertRaises(requests.exceptions.Timeout):
            client.get_embargoed_bugs_ids()
        self.assertEqual(client.get_embargoed_bugs_ids(), {'bnc#1'})

    @patch('requests.get')
    def test_the_request_has_a_timeout(self, mock_get):
        # Without a timeout a SMASH that accepts the connection and does not answer blocks the pipeline for ever
        mock_get.return_value = self._response([])
        SmashClient().get_embargoed_bugs_ids()
        self.assertGreater(mock_get.call_args.kwargs.get('timeout', 0), 0)

    @patch('requests.get')
    def test_the_answer_is_cached(self, mock_get):
        mock_get.return_value = self._response([{'bug': {'name': 'bnc#1'}}])
        client = SmashClient()
        first = client.get_embargoed_bugs_ids()
        second = client.get_embargoed_bugs_ids()
        self.assertEqual(first, {'bnc#1'})
        self.assertIs(first, second)
        self.assertEqual(mock_get.call_count, 1)

    @patch('requests.get')
    def test_every_client_has_its_own_cache(self, mock_get):
        mock_get.side_effect = [
            self._response([{'bug': {'name': 'bnc#1'}}]),
            self._response([{'bug': {'name': 'bnc#2'}}]),
        ]
        self.assertEqual(SmashClient().get_embargoed_bugs_ids(), {'bnc#1'})
        self.assertEqual(SmashClient().get_embargoed_bugs_ids(), {'bnc#2'})

    @patch('requests.get')
    def test_an_error_status_raises_and_caches_nothing(self, mock_get):
        mock_get.side_effect = [
            self._response([], ok=False),
            self._response([{'bug': {'name': 'bnc#1'}}]),
        ]
        client = SmashClient()
        with self.assertRaises(requests.HTTPError):
            client.get_embargoed_bugs_ids()
        self.assertEqual(client.get_embargoed_bugs_ids(), {'bnc#1'})

    @patch('requests.get')
    def test_a_connection_error_propagates(self, mock_get):
        mock_get.side_effect = requests.ConnectionError('down')
        with self.assertRaises(requests.ConnectionError):
            SmashClient().get_embargoed_bugs_ids()

    def test_a_new_client_starts_with_an_empty_cache(self):
        self.assertEqual(SmashClient()._embargoed_ids_cache, set())


if __name__ == '__main__':
    unittest.main()
