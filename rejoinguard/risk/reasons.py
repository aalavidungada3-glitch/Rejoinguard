"""Says in words what is unusual about a request, for the reviewer. At most three sentences, and never only a number.

They are facts about the request, in a fixed order of importance. They are not the inner reasons of the model, which
adds up many small differences."""
from rejoinguard.risk.forest import Signals

MOST = 3

def reasons(s: Signals | None, action: str, words: tuple[str, str] | None = None) -> list[str]:
    """words: what one and several requests with this action are called, for example ("new administrator", "new administrators")."""
    if s is None:
        return ["This device has too few earlier requests to compare with."]
    one, many = words or (f'request "{action}"', f'requests "{action}"')
    today = s.same_today + 1                            # with this one
    usual = max(today / s.vs_usual - 1, 0)              # a day, over all systems: turns vs_usual around
    found = []
    if s.undoes_other: found.append("It takes back what another device did in the last 24 hours.")
    if s.new_name: found.append("This user name was never used in a completed request before.")
    if today >= 3 and s.vs_usual >= 1.5: found.append(f"{today} {many} today, usually {amount(usual)}.")
    if s.new_item: found.append("This device never changed this system before.")
    if s.items_today >= 4: found.append(f"This device asked about {s.items_today} different systems today.")
    if s.action_share < 0.05: found.append(f"This device rarely asks for this: {one}.")
    if today >= 3 and s.share_today >= 0.8: found.append(f"{s.share_today:.0%} of today's requests for this system come from this device.")
    return found[:MOST] or ["No single thing stands out, but several small differences together are unusual for this device."]

def amount(usual: float) -> str:
    return "less than 1" if usual < 0.75 else f"about {usual:.0f}"
