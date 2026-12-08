"""Command line flags."""

from __future__ import annotations

import pytest

from gitesh import cli
from gitesh.info import VERSION


def test_no_flags() -> None:
    args = cli.build_parser().parse_args([])
    assert not args.install_desktop
    assert not args.uninstall_desktop


def test_version(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--version"])

    assert exit_info.value.code == 0
    assert VERSION in capsys.readouterr().out


def test_desktop_flags_exclusive() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--install-desktop", "--uninstall-desktop"])

    assert exit_info.value.code == 2


def test_unknown_flag() -> None:
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["--nope"])

    assert exit_info.value.code == 2
