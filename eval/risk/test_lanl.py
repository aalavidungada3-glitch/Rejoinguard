"""Module 2.3. The lines are invented, in the format of the LANL files. The real data is not needed."""
import gzip
from datetime import timedelta
from eval.risk.events import check
from eval.risk.features import table
from eval.risk.lanl import START, read

STOLEN = "151,U9@DOM1,C17,C5\n"
AUTH = "".join(f"{10 * i},U{i % 8 + 1}@DOM1,U{i % 8 + 1}@DOM1,C{i},C100,Kerberos,Network,LogOn,Success\n" for i in range(1, 13)) + """\
150,U9@DOM1,U9@DOM1,C1,C5,NTLM,Network,LogOn,Success
151,U9@DOM1,U9@DOM1,C17,C5,NTLM,Network,LogOn,Success
152,U9@DOM1,U9@DOM1,C17,C6,NTLM,Interactive,LogOn,Fail
153,U9@DOM1,U9@DOM1,C17,C6,?,?,LogOff,Success
154,C7$@DOM1,C7$@DOM1,C7,C8,Kerberos,Network,LogOn,Success
155,SYSTEM@C7,SYSTEM@C7,C7,C7,Negotiate,Service,LogOn,Success
"""

def load(folder, share=1.0, seed=0):
    (folder / "red.txt").write_text(STOLEN)
    (folder / "auth.txt").write_text(AUTH)
    return read(folder / "auth.txt", folder / "red.txt", share, seed)

def test_mapping(tmp_path):
    e = load(tmp_path)[-1]
    assert e == (START + timedelta(seconds=152), "U9@DOM1", "Interactive", "C6", None, "REJECTED", False, None)

def test_only_logons_of_people(tmp_path):
    events = load(tmp_path)
    assert len(events) == 15 and all(e.device.startswith("U") for e in events)

def test_only_the_marked_login_is_an_attack(tmp_path):
    assert [(e.at - START).seconds for e in load(tmp_path) if e.is_attack] == [151]     # not the owner's own at 150

def test_attacked_users_are_always_kept(tmp_path):
    assert {e.device for e in load(tmp_path, share=0)} == {"U9@DOM1"}

def test_the_sample_repeats(tmp_path):
    some = [{e.device for e in load(tmp_path, share=0.5, seed=s)} for s in (1, 1, 2, 3, 4)]
    assert some[0] == some[1] and len({frozenset(s) for s in some}) > 1
    assert all(len(s) < 9 for s in some[:1])

def test_reads_gzip(tmp_path):
    plain = load(tmp_path)
    for name in ("auth", "red"):
        (tmp_path / f"{name}.txt.gz").write_bytes(gzip.compress((tmp_path / f"{name}.txt").read_bytes()))
    assert read(tmp_path / "auth.txt.gz", tmp_path / "red.txt.gz", 1.0) == plain

def test_the_signals_accept_it(tmp_path):
    events = load(tmp_path)
    check(events)
    assert len(table(events)) == len(events)
