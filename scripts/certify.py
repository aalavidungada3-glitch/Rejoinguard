"""Certifies a remote adapter:  python -m scripts.certify booking
It adds CERTIFY-... entries, so use a test copy of a real application."""
import os
import sys
from rejoinguard.adapters.certify import Probe, load_samples, save_certificate
from rejoinguard.adapters.http_remote import adapter_from_env
from rejoinguard.db.engine import connect

def main(name: str) -> int:
    adapter = adapter_from_env(name, lambda build: True)
    samples = load_samples(f"apps/{name}/samples.yaml")
    build = adapter.describe()["build"]
    results = Probe(adapter, samples).run()
    for check, result in results.items():
        print(f"{'PASS' if result == 'ok' else 'FAIL'}  {check}  {'' if result == 'ok' else result}")
    if adapter.describe()["build"] != build or set(results.values()) != {"ok"}:
        print("NOT certified")
        return 1
    save_certificate(connect(os.environ["RG_DB"]), samples["application_id"], build, results)
    print(f"Certified {name}, build {build}")
    return 0

if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
