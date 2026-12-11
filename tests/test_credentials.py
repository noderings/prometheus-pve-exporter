"""Tests for the API token credential checks (stdlib unittest, no network)."""

import unittest
from unittest import mock

from proxmoxer.core import ResourceException

from pve_exporter.collector import CollectorsOptions, collect_pve
from pve_exporter.collector.credentials import (
    DEFAULT_REQUIRED_PRIVILEGES,
    CredentialChecker,
    CredentialCollector,
    parse_required_privileges,
)

ALL_PRIVS = {p: 1 for p in DEFAULT_REQUIRED_PRIVILEGES}


class _Endpoint:
    def __init__(self, result=None, error=None):
        self._result = result
        self._error = error

    def get(self, **_kwargs):
        if self._error is not None:
            raise self._error
        return self._result


class _Access:
    def __init__(self, permissions):
        self.permissions = permissions


class FakePVE:
    """Just the endpoints the credential checker calls."""

    def __init__(self, version=None, version_error=None, permissions=None, permissions_error=None):
        self.version = _Endpoint(version or {'version': '8.2.4'}, version_error)
        self.access = _Access(_Endpoint(permissions or {}, permissions_error))


def _http_error(code):
    return ResourceException(code, 'error', 'denied')


def _run(pve, required=None):
    return CredentialChecker(pve, required).run()


def _samples(checker):
    out = {}
    for family in CredentialCollector(checker).collect():
        for sample in family.samples:
            out.setdefault(family.name, []).append((sample.labels, sample.value))
    return out


class CredentialCheckerTest(unittest.TestCase):

    def test_token_with_all_privileges_on_root(self):
        checker = _run(FakePVE(permissions={'/': ALL_PRIVS}))
        self.assertEqual((checker.token.value, checker.token.reason), (1.0, 'ok'))
        self.assertEqual((checker.privileges.value, checker.privileges.reason), (1.0, 'ok'))
        self.assertEqual(checker.missing, [])

    def test_privileges_granted_per_path_family(self):
        vm_and_sys = {p: 1 for p in DEFAULT_REQUIRED_PRIVILEGES
                      if p.startswith(('VM.', 'Sys.'))}
        storage = {p: 1 for p in DEFAULT_REQUIRED_PRIVILEGES if p.startswith('Datastore.')}
        checker = _run(FakePVE(permissions={
            '/vms': vm_and_sys,
            '/nodes': {'Sys.Audit': 1},
            '/storage/local-lvm': storage,
            '/sdn/zones/localnetwork': {'SDN.Use': 1},
        }))
        self.assertEqual(checker.missing, [])
        self.assertEqual(checker.privileges.value, 1.0)

    def test_missing_privileges_are_listed(self):
        perms = dict(ALL_PRIVS)
        del perms['SDN.Use']
        del perms['VM.Console']
        checker = _run(FakePVE(permissions={'/': perms}))
        self.assertEqual((checker.privileges.value, checker.privileges.reason), (0.0, 'missing'))
        self.assertEqual(checker.missing, ['SDN.Use', 'VM.Console'])

        samples = _samples(checker)
        missing = sorted(l['privilege'] for l, _ in samples['pve_credential_missing_privilege'])
        self.assertEqual(missing, ['SDN.Use', 'VM.Console'])

    def test_privileges_granted_through_a_pool(self):
        perms = dict(ALL_PRIVS)
        del perms['VM.Allocate']
        checker = _run(FakePVE(permissions={'/': perms, '/pool/noderings': {'VM.Allocate': 1}}))
        self.assertEqual(checker.missing, [])

    def test_privilege_on_unrelated_path_does_not_count(self):
        perms = dict(ALL_PRIVS)
        del perms['VM.Allocate']
        checker = _run(FakePVE(permissions={'/': perms, '/storage/local': {'VM.Allocate': 1}}))
        self.assertEqual(checker.missing, ['VM.Allocate'])

    def test_sdn_use_not_required_before_pve8(self):
        perms = dict(ALL_PRIVS)
        del perms['SDN.Use']
        checker = _run(FakePVE(version={'version': '7.4-3'}, permissions={'/': perms}))
        self.assertEqual(checker.missing, [])

    def test_rejected_token(self):
        checker = _run(FakePVE(version_error=_http_error(401)))
        self.assertTrue(checker.token_rejected)
        self.assertEqual((checker.token.value, checker.token.reason), (0.0, 'unauthorized'))
        self.assertEqual((checker.privileges.value, checker.privileges.reason),
                         (-1.0, 'token_failed'))

    def test_unreachable_is_unknown(self):
        checker = _run(FakePVE(version_error=ConnectionError('refused')))
        self.assertFalse(checker.token_rejected)
        self.assertEqual((checker.token.value, checker.token.reason), (-1.0, 'network_error'))

    def test_permissions_call_failing_is_unknown(self):
        checker = _run(FakePVE(permissions_error=_http_error(500)))
        self.assertEqual(checker.token.value, 1.0)
        self.assertEqual((checker.privileges.value, checker.privileges.reason),
                         (-1.0, 'http_error'))

    def test_custom_required_privileges(self):
        self.assertEqual(parse_required_privileges(' VM.Audit, Sys.Audit ,'),
                         ['VM.Audit', 'Sys.Audit'])
        self.assertEqual(parse_required_privileges(''), list(DEFAULT_REQUIRED_PRIVILEGES))
        checker = _run(FakePVE(permissions={'/': {'VM.Audit': 1}}), ['VM.Audit'])
        self.assertEqual(checker.privileges.value, 1.0)

    def test_series_labels(self):
        samples = _samples(_run(FakePVE(permissions={'/': ALL_PRIVS})))
        checks = {l['check']: (l['reason'], v) for l, v in samples['pve_credential_check']}
        self.assertEqual(checks, {'api_token': ('ok', 1.0), 'privileges': ('ok', 1.0)})


def _options(credentials):
    return CollectorsOptions(
        status=False, version=False, subscription=False, node=False, cluster=False,
        resources=False, backup_info=False, config=False, replication=False,
        credentials=credentials, required_privileges=None)


class CollectPveTest(unittest.TestCase):

    def test_rejected_token_still_reports_credentials(self):
        fake = FakePVE(version_error=_http_error(401))
        with mock.patch('pve_exporter.collector.ProxmoxAPI', return_value=fake):
            output = collect_pve({}, 'pve.example', True, True, _options(True)).decode()
        self.assertIn('pve_credential_check{check="api_token",reason="unauthorized"} 0.0', output)

    def test_credentials_off_by_default(self):
        self.assertFalse(CollectorsOptions(*([False] * 9)).credentials)
        with mock.patch('pve_exporter.collector.ProxmoxAPI', return_value=FakePVE()):
            output = collect_pve({}, 'pve.example', True, True, _options(False)).decode()
        self.assertNotIn('pve_credential_check', output)

    def test_healthy_token_in_scrape(self):
        fake = FakePVE(permissions={'/': ALL_PRIVS})
        with mock.patch('pve_exporter.collector.ProxmoxAPI', return_value=fake):
            output = collect_pve({}, 'pve.example', True, True, _options(True)).decode()
        self.assertIn('pve_credential_check{check="privileges",reason="ok"} 1.0', output)


if __name__ == '__main__':
    unittest.main()
