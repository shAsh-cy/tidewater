import pytest

from tidewater.cli.main import main


def test_no_arguments_exits_zero() -> None:
    assert main([]) == 0


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as info:
        main(["--version"])
    assert info.value.code == 0
    assert "tidewater" in capsys.readouterr().out
