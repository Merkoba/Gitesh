"""Linux desktop entry: Exec quoting, the entry text, the launch command, install and uninstall."""

from __future__ import annotations

from pathlib import Path

import pytest

from gitesh import desktop


def test_quote_plain_arg() -> None:
    assert desktop.quote_exec_arg("/usr/bin/gitesh") == "/usr/bin/gitesh"


def test_quote_arg_with_spaces() -> None:
    assert desktop.quote_exec_arg("/my apps/gitesh") == '"/my apps/gitesh"'


def test_quote_escapes_special_chars() -> None:
    # $ becomes \$ for the Exec rules, then the string escaping doubles the backslash.
    assert desktop.quote_exec_arg("/a$b") == '"/a\\\\$b"'
    assert desktop.quote_exec_arg('/a"b') == '"/a\\\\"b"'


def test_quote_percent() -> None:
    assert desktop.quote_exec_arg("/100%/gitesh") == "/100%%/gitesh"


def test_quote_empty_arg() -> None:
    assert desktop.quote_exec_arg("") == '""'


def test_build_entry() -> None:
    text = desktop.build_desktop_entry(
        ["/usr/bin/python3", "/src dir/main.py"], "/i/gitesh.png"
    )

    lines = text.splitlines()
    assert lines[0] == "[Desktop Entry]"
    assert 'Exec=/usr/bin/python3 "/src dir/main.py"' in lines
    assert "Icon=/i/gitesh.png" in lines
    assert "StartupWMClass=Gitesh" in lines
    assert text.endswith("\n")


def test_build_entry_icon_name() -> None:
    # Distro packages (packaging/arch/PKGBUILD) use the plain command and an icon name.
    text = desktop.build_desktop_entry(["gitesh"], "gitesh")
    assert "Exec=gitesh\n" in text
    assert "Icon=gitesh\n" in text


def test_launch_command_installed_script() -> None:
    assert desktop.launch_command("/home/u/.local/bin/gitesh", "/usr/bin/python3") == [
        "/home/u/.local/bin/gitesh",
    ]


def test_launch_command_source_tree() -> None:
    assert desktop.launch_command("/src/gitesh/main.py", "/usr/bin/python3") == [
        "/usr/bin/python3",
        "/src/gitesh/main.py",
    ]


def test_launch_command_keeps_symlinks(tmp_path: Path) -> None:
    target = tmp_path / "venv" / "gitesh"
    target.parent.mkdir()
    target.touch()
    link = tmp_path / "gitesh"
    link.symlink_to(target)
    assert desktop.launch_command(str(link), "python3") == [str(link)]


def test_is_nix_store() -> None:
    assert desktop.is_nix_store(["/nix/store/abc-python/bin/python3", "/src/main.py"])
    assert not desktop.is_nix_store(["/home/u/.local/bin/gitesh"])


def test_install_and_uninstall(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.setattr("sys.argv", ["/opt/bin/gitesh"])
    entry = desktop.install_desktop_entry()
    icon = tmp_path / "gitesh" / "gitesh.png"
    assert entry == tmp_path / "applications" / "gitesh.desktop"
    assert icon.is_file()
    text = entry.read_text()
    assert "Exec=/opt/bin/gitesh\n" in text
    assert f"Icon={icon}\n" in text
    assert desktop.uninstall_desktop_entry() == [entry, icon]
    assert not entry.exists()
    assert not icon.parent.exists()
    assert desktop.uninstall_desktop_entry() == []
