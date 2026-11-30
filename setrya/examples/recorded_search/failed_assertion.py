"""An intentionally failing example, run only when selected explicitly."""

from pathlib import Path
import shlex

from setrya.adapter import SearchResult

DRILL = Path(__file__).resolve().parents[1] / "recorded-search" / "drill.toml"


def test_keeps_report_after_native_assertion(tmp_path, setrya_record):
    report = tmp_path / "refund-assertion.json"
    with setrya_record(DRILL, report=report) as recorder:
        recorder.seeded()

        def stale_search(probe):
            return SearchResult(("refund@A",), route=probe.rules.route, scope=probe.rules.scope)

        result = recorder.search("refund-window", stale_search)
        print(f"Replay after pytest exits: python -m setrya replay {shlex.quote(str(report))}")
        assert "refund@B" in result.passages, "expected the updated refund passage"
