"""The snapshot for GitHub: only listed files, no history, and it stops when in doubt."""

import importlib.util
import subprocess
from pathlib import Path

import pytest

path = Path(__file__).parents[1] / "scripts" / "make_public.py"
spec = importlib.util.spec_from_file_location("make_public", path)
script = importlib.util.module_from_spec(spec)
spec.loader.exec_module(script)


@pytest.fixture
def repo(tmp_path):
    """A repo whose first commit holds a secret that the second one takes out."""

    def git(*args):
        done = subprocess.run(["git", "-C", tmp_path, *args], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def commit(**files):
        for name, text in files.items():
            file = tmp_path / name.replace("__", "/").replace("_dot_", ".")
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
        git("add", "-A")
        git("-c", "commit.gpgsign=false", "commit", "-qm", "work")

    git("init", "-q", "-b", "main")
    git("config", "user.name", "A Name")
    git("config", "user.email", "a@b.c")
    commit(README_dot_md="the C++ secret", _dot_gitignore="my.yaml\n")
    commit(
        README_dot_md="hello",
        src__career_watch__sources__a_dot_py="x = 1",
        docs__STATUS_dot_md="C++",
    )
    (tmp_path / "my.yaml").write_text('private_words: ["C++", "Zürich (trip", secret]')
    return tmp_path, git, commit


@pytest.fixture(autouse=True)
def not_the_real_repo(monkeypatch):
    for name in ("GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE"):
        monkeypatch.delenv(name, raising=False)


def test_only_listed_files_and_no_history(repo):
    root, git, commit = repo
    before = git("rev-parse", "main"), git("status", "--porcelain")
    said = script.make(root, "first")
    names = git("ls-tree", "-r", "--name-only", "public").split("\n")
    assert names == [".gitignore", "README.md", "src/career_watch/sources/a.py"]
    assert git("rev-list", "--count", "public") == "1" and "docs/STATUS.md" in said
    assert (git("rev-parse", "main"), git("status", "--porcelain")) == before
    assert "up to date" in script.make(root, "again")
    commit(README_dot_md="hello again")
    script.make(root, "second")
    assert git("rev-list", "--count", "public") == "2"


@pytest.mark.parametrize(
    "files,message",
    [
        ({"README_dot_md": "about c++ and more"}, "ok"),
        ({"README_dot_md": "my_secret_plan"}, "ok"),
        ({"README_dot_md": "Zürich (trip in May)"}, "ok"),
        ({"tests__secret_plan_dot_py": "x"}, "ok"),
        ({}, "Take the secret out"),
    ],
)
def test_a_private_word_stops_it(repo, files, message):
    root, git, commit = repo
    if files:
        commit(**files)
    with pytest.raises(script.Stop, match="private words"):
        script.make(root, message)
    assert not git("branch", "--list", "public")


@pytest.mark.parametrize(
    "mine", [None, "hide: []", "private_words: []", "private_words: ['']", "private_words: [3]"]
)
def test_it_stops_when_it_cannot_check(repo, mine):
    root, git, _ = repo
    (root / "my.yaml").unlink() if mine is None else (root / "my.yaml").write_text(mine)
    with pytest.raises(script.Stop):
        script.make(root, "ok")
    assert not git("branch", "--list", "public")


def test_a_name_is_allowed_on_the_licences_copyright_line_only(repo):
    root, git, commit = repo
    commit(LICENSE="MIT License\n\nCopyright (c) 2026 A Secret\n\nPermission is granted")
    script.make(root, "licence")
    assert "LICENSE" in git("ls-tree", "-r", "--name-only", "public").split("\n")
    public = git("rev-parse", "public")
    for files in (
        {"LICENSE": "Copyright (c) 2026 A Secret\nThe secret plan"},
        {"LICENSE": "MIT", "README_dot_md": "Copyright (c) 2026 A Secret"},
    ):
        commit(**files)
        with pytest.raises(script.Stop, match="private words"):
            script.make(root, "more")
    assert git("rev-parse", "public") == public
