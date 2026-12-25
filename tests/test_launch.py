import sys

from ttap_ai import launch


def test_windows_python_is_read_from_the_games_own_setting(tmp_path, monkeypatch):
    python = tmp_path / "ppython.exe"
    python.write_text("")
    hint = tmp_path / "launch" / "windows" / "PPYTHON_PATH"
    hint.parent.mkdir(parents=True)
    hint.write_text(f'"{python}"')
    monkeypatch.setattr(launch.platform, "system", lambda: "Windows")
    assert launch.find_python(tmp_path) == str(python)
    hint.write_text('"C:/missing/ppython.exe"')
    assert launch.find_python(tmp_path) == sys.executable


def test_logs_accept_any_character(tmp_path, monkeypatch):
    monkeypatch.setenv("PYTHONIOENCODING", "cp1252")     # what Windows does
    process = launch._spawn([sys.executable, "-c", "print('\\u2605 \\u65e5')"], tmp_path, tmp_path, "x", {})
    assert process.wait(20) == 0
    assert (tmp_path / "x.log").read_text(encoding="utf-8").strip() == "\u2605 \u65e5"
