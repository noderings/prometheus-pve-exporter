"""
Credential checks for the Proxmox VE API token the exporter runs with.

Exposes:

    # HELP pve_credential_check API token check: 1 ok, 0 failed, -1 unknown
    # TYPE pve_credential_check gauge
    pve_credential_check{check="api_token",reason="ok"} 1.0
    pve_credential_check{check="privileges",reason="missing"} 0.0
    # HELP pve_credential_missing_privilege A required privilege the token lacks
    # TYPE pve_credential_missing_privilege gauge
    pve_credential_missing_privilege{privilege="SDN.Use"} 1.0

The token secret never appears in labels or logs.
"""
# pylint: disable=too-few-public-methods

import logging

from prometheus_client.core import GaugeMetricFamily

LOG = logging.getLogger(__name__)

CHECK_API_TOKEN = 'api_token'
CHECK_PRIVILEGES = 'privileges'

OK = 1.0
FAIL = 0.0
UNKNOWN = -1.0

# Privileges NodeRings needs (docs: Get started (Proxmox) -> Proxmox API user and token).
DEFAULT_REQUIRED_PRIVILEGES = (
    'VM.Allocate', 'VM.Clone', 'VM.Audit', 'VM.PowerMgmt',
    'VM.Backup', 'VM.Snapshot', 'VM.Snapshot.Rollback',
    'VM.Config.Network', 'VM.Config.Options', 'VM.Config.CPU', 'VM.Config.Memory',
    'VM.Config.Disk', 'VM.Config.Cloudinit', 'VM.Config.CDROM', 'VM.Config.HWType',
    'VM.Console',
    'Datastore.Allocate', 'Datastore.AllocateSpace', 'Datastore.AllocateTemplate',
    'Datastore.Audit',
    'Sys.Audit',
    'SDN.Use',
)

# A privilege counts as granted when it is held on "/" or anywhere under the
# path family that the operator uses it on. Providers grant storage per
# storage id, SDN per zone, and VMs or storage through resource pools, so "/"
# alone would give false failures.
_PATH_FAMILIES = {
    'VM.': ('/vms', '/pool'),
    'Datastore.': ('/storage', '/pool'),
    'SDN.': ('/sdn',),
    'Sys.': ('/nodes',),
}


def parse_required_privileges(raw):
    """Parse a comma separated privilege list; empty means the defaults."""
    if raw is None:
        return list(DEFAULT_REQUIRED_PRIVILEGES)
    privs = [p.strip() for p in str(raw).split(',') if p.strip()]
    return privs or list(DEFAULT_REQUIRED_PRIVILEGES)


def _status_code(error):
    code = getattr(error, 'status_code', None)
    try:
        return int(code) if code is not None else None
    except (TypeError, ValueError):
        return None


def _granted(privilege, permissions):
    """True when the privilege is set on '/' or under its path family."""
    def has(path_privs):
        return bool(path_privs) and bool(path_privs.get(privilege))

    if has(permissions.get('/')):
        return True
    prefixes = next((p for k, p in _PATH_FAMILIES.items() if privilege.startswith(k)), ())
    for path, privs in permissions.items():
        if any(path == pre or path.startswith(pre + '/') for pre in prefixes) and has(privs):
            return True
    return False


def _major_version(version):
    try:
        return int(str(version.get('version', '')).split('.', maxsplit=1)[0])
    except (AttributeError, ValueError):
        return None


class CredentialResult:
    """Outcome of one check."""

    def __init__(self, check, value, reason):
        self.check = check
        self.value = value
        self.reason = reason

    def __repr__(self):
        return f"CredentialResult({self.check!r}, {self.value!r}, {self.reason!r})"


class CredentialChecker:
    """
    Runs the API token checks once and keeps the results, so collect_pve can
    decide whether the rest of the scrape can run.
    """

    def __init__(self, pve, required_privileges=None):
        self._pve = pve
        self._required = list(required_privileges or DEFAULT_REQUIRED_PRIVILEGES)
        self.token = None
        self.privileges = None
        self.missing = []

    def run(self):
        """Run both checks. Never raises."""
        version = None
        try:
            version = self._pve.version.get()
            self.token = CredentialResult(CHECK_API_TOKEN, OK, 'ok')
        except Exception as error:  # pylint: disable=broad-except
            self.token = self._classify(CHECK_API_TOKEN, error)

        if self.token.value != OK:
            self.privileges = CredentialResult(CHECK_PRIVILEGES, UNKNOWN, 'token_failed')
            return self

        required = list(self._required)
        major = _major_version(version)
        if major is not None and major < 8 and 'SDN.Use' in required:
            # SDN.Use does not exist before Proxmox VE 8.
            required.remove('SDN.Use')

        try:
            permissions = self._pve.access.permissions.get() or {}
        except Exception as error:  # pylint: disable=broad-except
            result = self._classify(CHECK_PRIVILEGES, error)
            # The token was just accepted; a failure here is not a verdict.
            self.privileges = CredentialResult(CHECK_PRIVILEGES, UNKNOWN, result.reason)
            return self

        self.missing = sorted(p for p in required if not _granted(p, permissions))
        if self.missing:
            self.privileges = CredentialResult(CHECK_PRIVILEGES, FAIL, 'missing')
            LOG.warning("Proxmox API token lacks privileges: %s", ", ".join(self.missing))
        else:
            self.privileges = CredentialResult(CHECK_PRIVILEGES, OK, 'ok')
        return self

    @property
    def token_rejected(self):
        """True when Proxmox definitely refused the token."""
        return self.token is not None and self.token.value == FAIL

    @staticmethod
    def _classify(check, error):
        code = _status_code(error)
        if code == 401:
            return CredentialResult(check, FAIL, 'unauthorized')
        if code == 403:
            return CredentialResult(check, FAIL, 'forbidden')
        if code == 429:
            return CredentialResult(check, UNKNOWN, 'rate_limited')
        if code is not None:
            return CredentialResult(check, UNKNOWN, 'http_error')
        LOG.warning("Proxmox credential check could not reach the API: %s", type(error).__name__)
        return CredentialResult(check, UNKNOWN, 'network_error')


class CredentialCollector:
    """Prometheus collector for a CredentialChecker that has already run."""

    def __init__(self, checker):
        self._checker = checker

    def collect(self):  # pylint: disable=missing-docstring
        checks = GaugeMetricFamily(
            'pve_credential_check',
            'API token check: 1 ok, 0 failed, -1 unknown (check=api_token|privileges)',
            labels=['check', 'reason'])
        for result in (self._checker.token, self._checker.privileges):
            if result is not None:
                checks.add_metric([result.check, result.reason], result.value)
        yield checks

        missing = GaugeMetricFamily(
            'pve_credential_missing_privilege',
            'A privilege NodeRings needs that the API token does not have',
            labels=['privilege'])
        for privilege in self._checker.missing:
            missing.add_metric([privilege], 1)
        yield missing
