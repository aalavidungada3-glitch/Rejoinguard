"""The only place that knows which applications are connected, and how."""
import logging
import os
from functools import partial
from pathlib import Path
from rejoinguard import registry
from rejoinguard.adapters.access import AccessAdapter
from rejoinguard.adapters.certify import is_certified
from rejoinguard.adapters.http_remote import adapter_from_env
from rejoinguard.adapters.manifest import ManifestAdapter, ManifestPolicy, load_manifest
from rejoinguard.adapters.textile import TextileAdapter
from rejoinguard.db.engine import connect
from rejoinguard.policies.access import AccessPolicy
from rejoinguard.policies.counter import StockPolicy
from rejoinguard.policies.unique import UniquePolicy

def register_apps(folder: str = "apps", decide_only: bool = False) -> None:
    """decide_only: load the rules without any access to the applications. The API uses this."""
    added = set()
    def add(application_id, policy, make_adapter):
        if application_id in added:     # otherwise the second one would silently replace the first
            raise ValueError(f"two applications are called {application_id}")
        added.add(application_id)
        registry.register(application_id, policy, None if decide_only else make_adapter())

    # 1. written by hand, in the same process
    add("access", AccessPolicy(), lambda: AccessAdapter(connect(os.environ["ACCESS_DB"])))
    add("textile-wms", StockPolicy(review_above=400),
        lambda: TextileAdapter(connect(os.environ["TEXTILE_DB"])))
    # 2. a separate service, used only while its build is certified
    add("booking", UniquePolicy(),
        lambda: adapter_from_env("booking", partial(is_certified, connect(os.environ["RG_DB"]), "booking")))
    # 3. plug and play: every apps/<name>/manifest.yaml
    for path in sorted(Path(folder).glob("*/manifest.yaml")):
        m = load_manifest(path)
        add(m.application_id, ManifestPolicy(m),
            lambda m=m: checked(ManifestAdapter(connect(os.environ[m.database_env]), m)))

def checked(adapter: ManifestAdapter) -> ManifestAdapter:
    """Says at the start, not at the first request, whether the application is ready. A problem in one
    application does not stop the others. The adapter refuses to work until its check passes."""
    log, name = logging.getLogger("bootstrap"), adapter.manifest.application_id
    try:
        adapter.check()
        log.info("application %s is ready", name)
    except Exception as e:
        log.error("application %s is NOT READY: %s", name, e)
    return adapter
