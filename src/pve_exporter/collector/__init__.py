"""
Prometheus collecters for Proxmox VE cluster.
"""

import collections
from proxmoxer import ProxmoxAPI

from prometheus_client import CollectorRegistry, generate_latest

from pve_exporter.collector.cluster import (
    StatusCollector,
    ClusterResourcesCollector,
    ClusterNodeCollector,
    VersionCollector,
    ClusterInfoCollector,
    BackupInfoCollector
)
from pve_exporter.collector.credentials import (
    CredentialChecker,
    CredentialCollector,
)
from pve_exporter.collector.node import (
    NodeConfigCollector,
    NodeReplicationCollector,
    SubscriptionCollector
)

CollectorsOptions = collections.namedtuple('CollectorsOptions', [
    'status',
    'version',
    'subscription',
    'node',
    'cluster',
    'resources',
    'backup_info',
    'config',
    'replication',
    'credentials',
    'required_privileges',
], defaults=(False, None))


def collect_pve(config, host, cluster, node, options: CollectorsOptions):
    """Scrape a host and return prometheus text format for it"""

    pve = ProxmoxAPI(host, **config)

    registry = CollectorRegistry()
    if cluster and options.credentials:
        checker = CredentialChecker(pve, options.required_privileges).run()
        registry.register(CredentialCollector(checker))
        if checker.token_rejected:
            # Every other collector would fail on the same rejected token and
            # turn the scrape into an HTTP 500. Report the credential result
            # alone so the reason is visible.
            return generate_latest(registry)
    if cluster and options.status:
        registry.register(StatusCollector(pve))
    if cluster and options.resources:
        registry.register(ClusterResourcesCollector(pve))
    if cluster and options.node:
        registry.register(ClusterNodeCollector(pve))
    if cluster and options.cluster:
        registry.register(ClusterInfoCollector(pve))
    if cluster and options.version:
        registry.register(VersionCollector(pve))
    if cluster and options.backup_info:
        registry.register(BackupInfoCollector(pve))
    if node and options.subscription:
        registry.register(SubscriptionCollector(pve))
    if node and options.config:
        registry.register(NodeConfigCollector(pve))
    if node and options.replication:
        registry.register(NodeReplicationCollector(pve))

    return generate_latest(registry)
