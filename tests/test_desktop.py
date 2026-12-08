"""Linux desktop entry: Exec quoting, the entry text, the launch command, install and uninstall."""

from __future__ import annotations

from pathlib import Path

import pytest

from gitesh import desktop, system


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


def test_launch_command_installed_script(tmp_path: Path) -> None:
    script = tmp_path / "bin" / "gitesh"
    assert desktop.launch_command(str(script), "python3") == [str(script)]


def test_launch_command_source_tree(tmp_path: Path) -> None:
    script = tmp_path / "main.py"
    assert desktop.launch_command(str(script), "python3") == ["python3", str(script)]


def test_launch_command_module_in_checkout(tmp_path: Path) -> None:
    # `python -m gitesh` from a checkout: run its main.py, gitesh/__main__.py can't run as a file.
    (tmp_path / "main.py").touch()
    argv0 = tmp_path / "gitesh" / "__main__.py"
    assert desktop.launch_command(str(argv0), "python3") == [
        "python3",
        str(tmp_path / "main.py"),
    ]


def test_launch_command_module_installed(tmp_path: Path) -> None:
    argv0 = tmp_path / "site-packages" / "gitesh" / "__main__.py"
    assert desktop.launch_command(str(argv0), "python3") == ["python3", "-m", "gitesh"]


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
    # The folder functions themselves: XDG_DATA_HOME isn't used on macOS or Windows.
    monkeypatch.setattr(system, "data_dir", lambda: tmp_path / "gitesh")
    monkeypatch.setattr(system, "applications_dir", lambda: tmp_path / "applications")

    script = tmp_path / "bin" / "gitesh"
    monkeypatch.setattr("sys.argv", [str(script)])
    entry = desktop.install_desktop_entry()
    icon = tmp_path / "gitesh" / "gitesh.png"
    assert entry == tmp_path / "applications" / "gitesh.desktop"
    assert icon.is_file()
    text = entry.read_text()
    assert f"Exec={desktop.quote_exec_arg(str(script))}\n" in text
    assert f"Icon={icon}\n" in text
    assert desktop.uninstall_desktop_entry() == [entry, icon]
    assert not entry.exists()
    assert not icon.parent.exists()
    assert desktop.uninstall_desktop_entry() == []
