_apps: dict[str, tuple] = {}

def register(application_id: str, policy, adapter) -> None:
    _apps[application_id] = (policy, adapter)

def known(application_id: str) -> bool:
    return application_id in _apps

def lookup(application_id: str) -> tuple:
    if application_id not in _apps:
        raise LookupError("unknown application")
    return _apps[application_id]
