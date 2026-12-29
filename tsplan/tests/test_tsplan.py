"""tsplan tests on made-up API answers. No network: get() is replaced."""
import os, sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import tsplan as tp


def block(name, start, end, plan, wait=False):
    return dict(Id=None if wait else "g-" + name, Name=None if wait else name, WaitPeriod=wait,
                StartTime=f"2026-11-25T{start}:00.1234567-06:00", EndTime=f"2026-11-{end}:20.7654321-06:00",
                ExposurePlan=[dict(FilterName=f, Exposure=x, Count=n) for f, x, n in plan])


BLOCKS = [
    block("", "13:00", "25T18:30", [], wait=True),
    block("Veil Panel 4", "18:30", "25T19:30", [("O", 600.0, 1), ("R", 60.0, 1), ("O", 600.0, 2), ("R", 60.0, 1)]),
    block("NGC 2264", "19:30", "26T01:30", [("H", 600.0, 30)]),
    block("Veil Panel 4", "01:30", "26T02:00", [("O", 600.0, 3)]),
]
PROFILES = [dict(Id="aaa", Name="Old", Active=False), dict(Id="bbb", Name="Default", Active=True)]


def test_totals_sums_repeated_filters_in_order():
    assert tp.totals(BLOCKS[1]["ExposurePlan"]) == [("O", 600.0, 3), ("R", 60.0, 2)]


def test_pick_profile():
    assert tp.pick_profile(PROFILES) == "bbb"
    assert tp.pick_profile(PROFILES, "old") == "aaa"
    assert tp.pick_profile(PROFILES, "AAA") == "aaa"
    assert tp.pick_profile([dict(Id="x", Name="Only", Active=False)]) == "x"
    with pytest.raises(SystemExit):
        tp.pick_profile(PROFILES, "missing")
    with pytest.raises(SystemExit):
        tp.pick_profile([dict(Id="x", Name="A", Active=False), dict(Id="y", Name="B", Active=False)])


def test_hours_across_midnight():
    assert tp.hours("2026-11-25T19:30:00.12-06:00", "2026-11-26T01:30:00.9-06:00") == pytest.approx(6.0)


def test_report_lines_and_per_target_totals():
    out = tp.report(BLOCKS)
    assert out[0] == "2026-11-25"
    assert any(l.startswith("13:00  18:30") and "(wait)" in l for l in out)
    assert any(l.startswith("18:30  19:30") and "O 3x600s, R 2x60s" in l for l in out)
    summary = out[out.index("") + 1:]
    veil = [l for l in summary if l.startswith("Veil Panel 4")][0]
    assert "O 6x600s, R 2x60s" in veil and " 1.03 " in veil      # 6 x 600 + 2 x 60 = 3720 s
    assert [l for l in summary if l.startswith("NGC 2264")][0].split()[2] == "5.00"


def test_report_empty():
    assert "no plan" in tp.report([])[0]


def test_main_builds_urls_and_prints(monkeypatch, capsys):
    seen = []

    def fake_get(base, path, timeout):
        seen.append(base + path)
        return PROFILES if path == "/profiles" else BLOCKS

    monkeypatch.setattr(tp, "get", fake_get)
    assert tp.main(["--host", "rig", "--port", "9000", "--start", "2026-11-26T13:00"]) == 0
    assert seen == ["http://rig:9000/ts/v0/profiles",
                    "http://rig:9000/ts/v0/profiles/bbb/preview?startTime=2026-11-26T13%3A00"]
    assert "NGC 2264" in capsys.readouterr().out


def test_main_unreachable(monkeypatch):
    def fake_get(base, path, timeout):
        raise OSError("refused")

    monkeypatch.setattr(tp, "get", fake_get)
    with pytest.raises(SystemExit) as e:
        tp.main(["--host", "rig"])
    assert "Enable" in str(e.value) or "enabled" in str(e.value)
