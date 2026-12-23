"""Put a clean snapshot of the last commit on the local branch `public`: only the files listed
here, without the history. It pushes nothing. Run it again to add a newer snapshot.

  uv run scripts/make_public.py ["what changed"]
  First time on GitHub: git push <remote> public:main   (never --all, --tags or --mirror)

It stops if a word from `private_words` in my.yaml is in a file, a file name or the message, and
if it can't check. Only the copyright line in LICENSE may hold a name.
"""

import re
import subprocess
import sys
from pathlib import Path, PurePosixPath

import yaml

# A new file elsewhere stays private until it is added here.
PUBLIC = [
    ".gitignore",
    ".python-version",
    "LICENSE",
    "README.md",
    "config.yaml",
    "docs/SOURCES.md",
    "my.example.yaml",
    "pyproject.toml",
    "scripts/*.py",
    "scripts/*.sh",
    "src/career_watch/**/*.html",
    "src/career_watch/**/*.js",
    "src/career_watch/**/*.py",
    "tests/*.py",
    "uv.lock",
]


COPYRIGHT = re.compile(r"Copyright \(c\) 20\d\d(?:-20\d\d)? [\w .-]{1,40}")


class Stop(Exception):
    pass


def git(root: Path, *args: str, stdin: bytes | None = None) -> bytes:
    done = subprocess.run(["git", "-C", root, *args], input=stdin, capture_output=True)
    if done.returncode:
        raise Stop(f"git {args[0]} failed: {done.stderr.decode().strip()}")
    return done.stdout


def private_words(root: Path) -> list[str]:
    path = root / "my.yaml"
    words = (yaml.safe_load(path.read_text()) or {}).get("private_words") if path.exists() else None
    if not words or not isinstance(words, list):
        raise Stop("my.yaml has no list `private_words`, so nothing can be checked")
    if bad := [w for w in words if not isinstance(w, str) or not w.strip()]:
        raise Stop(f"private_words in my.yaml must be words, not {bad}")
    return words


def finder(words: list[str]) -> re.Pattern:
    """Whole words in any case; an underscore or a digit beside one doesn't hide it."""
    any_word = "|".join(re.escape(w.strip()) for w in sorted(words, key=len, reverse=True))
    return re.compile(rf"(?<![^\W\d_])(?:{any_word})(?![^\W\d_])", re.IGNORECASE)


def make(root: Path, message: str) -> str:
    private = finder(private_words(root))
    entries, left_out, found = [], set(), []
    for row in git(root, "ls-tree", "-r", "-z", "HEAD").decode().split("\0")[:-1]:
        about, name = row.split("\t", 1)
        mode, _, blob = about.split()
        if not any(PurePosixPath(name).full_match(pattern) for pattern in PUBLIC):
            left_out.add("/".join(name.split("/")[:2]))
            continue
        if mode not in ("100644", "100755"):
            raise Stop(f"{name} is a link or a submodule")
        entries.append(f"{mode} {blob}\t{name}")
        text = git(root, "cat-file", "blob", blob).decode(errors="replace")
        lines = list(enumerate(text.splitlines(), 1))
        if name == "LICENSE":  # a licence has to name its owner
            lines = [(n, line) for n, line in lines if not COPYRIGHT.fullmatch(line.strip())]
        found += [f"{name}:{n}: {line.strip()[:120]}" for n, line in lines if private.search(line)]
        found += [f"{name}: the file's name"] if private.search(name) else []
    found += [f'the message "{message}"'] if private.search(message) else []
    if found:
        raise Stop("private words in:\n  " + "\n  ".join(found))

    tree = _tree(root, entries)
    old = git(root, "for-each-ref", "--format=%(objectname)", "refs/heads/public").decode().strip()
    if old and git(root, "rev-parse", f"{old}^{{tree}}").decode().strip() == tree:
        return "public is already up to date"
    parent = ["-p", old] if old else []
    commit = git(root, "commit-tree", tree, *parent, "-m", message).decode().strip()
    git(root, "update-ref", "refs/heads/public", commit)
    author = git(root, "show", "-s", "--format=%an <%ae>", commit).decode().strip()
    return (
        f"public is now {commit[:7]}: {len(entries)} files, by {author}\n"
        f"left out: {', '.join(sorted(left_out)) or 'nothing'}"
    )


def _tree(root: Path, entries: list[str]) -> str:
    """Write the folders bottom-up with mktree, so the index and the files here stay untouched."""

    def write(items: list[tuple[list[str], str]]) -> str:
        rows, folders = [], {}
        for parts, about in items:
            if len(parts) == 1:
                mode, blob = about.split()
                rows.append(f"{mode} blob {blob}\t{parts[0]}")
            else:
                folders.setdefault(parts[0], []).append((parts[1:], about))
        rows += [f"040000 tree {write(inside)}\t{name}" for name, inside in folders.items()]
        return git(root, "mktree", stdin="\n".join(rows).encode() + b"\n").decode().strip()

    split = (entry.split("\t", 1) for entry in entries)
    return write([(name.split("/"), about) for about, name in split])


if __name__ == "__main__":
    try:
        print(make(Path(__file__).resolve().parents[1], " ".join(sys.argv[1:]) or "career-watch"))
    except Stop as e:
        sys.exit(f"Stopped, nothing changed: {e}")
