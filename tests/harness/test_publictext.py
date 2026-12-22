from pathlib import Path

from tidewater.harness.publictext import public_text


def test_the_home_directory_is_cut_from_published_text() -> None:
    home = Path("/srv/homes/someone")
    text = 'File "/srv/homes/someone/.local/opt/tool/x.py", line 1'
    assert public_text(text, home) == 'File "~/.local/opt/tool/x.py", line 1'
    assert public_text("no path here", home) == "no path here"
    assert public_text("/etc/x", Path("/")) == "/etc/x"
    assert public_text("stderr: 'me/someone/.local/x.py'", home) == "stderr: '~/.local/x.py'"
    for left in ("e", "ne", "someone", "homes/someone", "srv/homes/someone"):
        assert public_text(f"stderr: '{left}/.local/x.py'", home) == "stderr: '~/.local/x.py'"
    assert public_text("ne/lib/x.py", home) == "~/lib/x.py"
    assert public_text("e/9 groups and one/two", home) == "e/9 groups and one/two"
    assert public_text("a/ab/c", Path("/srv/homes/ab")) == "a/ab/c"


def test_the_default_home_is_the_running_users() -> None:
    assert public_text(f"{Path.home()}/tool") == "~/tool"
