import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "services"))
import breaker


def run(b, *checks):
    return [b.update(up) for up in checks]


def test_trips_on_a_failed_check():
    b = breaker.Breaker()
    assert run(b, True, False) == [100, 0] and b.state == "open"


def test_returns_traffic_in_steps():
    b = breaker.Breaker()
    b.update(False)
    shares = run(b, *[True] * 13)
    assert shares == [0, 0] + [10] * 5 + [50] * 5 + [100] and b.state == "closed"


def test_failure_while_recovering_opens_again():
    b = breaker.Breaker()
    run(b, False, True, True, True)
    assert b.state == "recovering"
    assert b.update(False) == 0 and b.state == "open"


def test_share_is_written_in_one_step(tmp_path):
    path = str(tmp_path / "share")
    breaker.write(path, 10)
    breaker.write(path, 0)
    assert open(path).read() == "0"
    assert not os.path.exists(path + ".tmp")
