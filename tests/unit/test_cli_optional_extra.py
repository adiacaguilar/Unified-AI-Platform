import sys

import pytest

from unified_ai import cli


def test_serve_explains_missing_gateway_extra(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setitem(sys.modules, "uvicorn", None)  # simulate the extra not being installed
    assert cli.main(["serve"]) == 1
    assert "needs the 'gateway' extra" in capsys.readouterr().err
