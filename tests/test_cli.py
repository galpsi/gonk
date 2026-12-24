import pytest

from gonk import __version__
from gonk.cli import main


def test_version_flag(capsys: pytest.CaptureFixture[str]) -> None:
    """--version prints the version and exits successfully."""
    with pytest.raises(SystemExit) as exc:
        main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.strip() == f"gonk {__version__}"


def test_no_args_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    """Running gonk without arguments prints the help."""
    assert main([]) == 0
    assert "usage: gonk" in capsys.readouterr().out
