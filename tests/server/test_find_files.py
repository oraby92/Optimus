"""Files are searched in, and moved to, the folders the user really sees."""

from __future__ import annotations

import os
import sys

import pytest

pytest.importorskip("fastapi")

from ultron import launcher  # noqa: E402
from ultron.server import assistant_tools  # noqa: E402


@pytest.fixture
def home(monkeypatch, tmp_path):
    """A PC whose Desktop and Documents OneDrive backs up, under Spanish names."""
    real = {
        "Desktop": tmp_path / "OneDrive" / "Escritorio",
        "Documents": tmp_path / "OneDrive" / "Documentos",
    }
    for folder in (*real.values(), tmp_path / "Documents", tmp_path / "Downloads"):
        folder.mkdir(parents=True)
    monkeypatch.setattr(assistant_tools, "_HOME", tmp_path)
    monkeypatch.setattr(launcher, "_shell_folder", real.get)
    return tmp_path


def put(path):
    path.write_text("x")
    return path


def names(*args, **kwargs):
    return [p.name for p in assistant_tools.find_files(*args, **kwargs)]


def test_files_are_found_in_the_folders_windows_uses(home):
    put(home / "OneDrive" / "Documentos" / "contrato.pdf")
    put(home / "Documents" / "contrato viejo.pdf")
    assert sorted(names("contrato")) == ["contrato viejo.pdf", "contrato.pdf"]
    assert "contrato.pdf" in names("contrato", folder="Documents")
    assert names("contrato", folder="Desktop") == []


def test_a_folder_is_searched_once(home, monkeypatch):
    downloads = home / "Downloads"
    monkeypatch.setattr(launcher, "_shell_folder", {"Downloads": downloads}.get)
    put(downloads / "photo.jpg")
    assert names("photo") == ["photo.jpg"]


def test_a_file_moves_to_the_desktop_the_user_sees(home):
    photo = put(home / "Downloads" / "photo.jpg")
    args = {"path": str(photo), "to": "Desktop"}
    assert assistant_tools.execute("move_file", args) == "Moved photo.jpg to Desktop."
    assert (home / "OneDrive" / "Escritorio" / "photo.jpg").exists()
    assert not photo.exists()


def test_nothing_moves_to_a_folder_that_is_not_there(home):
    photo = put(home / "Downloads" / "photo.jpg")
    args = {"path": str(photo), "to": "Music"}
    assert "nothing was moved" in assistant_tools.execute("move_file", args)
    assert photo.exists()


@pytest.mark.parametrize(
    "said, file",
    [
        ("información", "informacion.pdf"),
        ("informacion", "Información 2026.pdf"),
        ("información", "informacio\u0301n.pdf"),
    ],
)
def test_accents_do_not_matter(home, said, file):
    put(home / "Downloads" / file)
    assert names(said) == [file]


def test_a_huge_folder_does_not_hide_the_next_ones(home, monkeypatch):
    wanted = home / "OneDrive" / "Documentos" / "sub"
    wanted.mkdir()
    put(wanted / "thesis.docx")
    desktop, walk = str(home / "OneDrive" / "Escritorio"), os.walk

    def big_desktop(root):
        if str(root) == desktop:
            return iter([(desktop, [], [f"f{i}" for i in range(60_001)])])
        return walk(root)

    monkeypatch.setattr(assistant_tools.os, "walk", big_desktop)
    assert names("thesis") == ["thesis.docx"]


@pytest.mark.skipif(sys.platform != "win32", reason="asks Windows")
def test_the_folder_ids_are_the_ones_windows_lists():
    import winreg

    key = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Explorer\FolderDescriptions"
    old_names = {
        "Documents": "Personal",
        "Pictures": "My Pictures",
        "Videos": "My Video",
        "Music": "My Music",
    }
    for name in assistant_tools._FOLDERS:
        path = f"{key}\\{{{launcher._FOLDER_IDS[name]}}}"
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path) as folder:
            listed, _ = winreg.QueryValueEx(folder, "Name")
        assert listed == old_names.get(name, name)
