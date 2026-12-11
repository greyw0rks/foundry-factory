"""Git worktrees and commit provenance."""
import os
import re
import subprocess

from .store import reject

ROLES = ("ATLAS", "FORGE", "PROBE", "SENTINEL", "RELAY")
PREFIX = {"FORGE": "app/", "PROBE": "acceptance/"}
COMMIT = re.compile(r"[a-f0-9]{40}\Z")


def git(path, *args, data=None):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_TERMINAL_PROMPT="0")
    result = subprocess.run(
        ["git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=FOUNDRY",
         "-c", "user.email=foundry@localhost", "-C", str(path), *args],
        input=data, capture_output=True, env=env, timeout=60, check=False,
    )
    if result.returncode:
        reject(result.stderr.decode(errors="replace").strip() or f"git {args[0]} failed")
    return result.stdout


def head(path):
    return git(path, "rev-parse", "HEAD").decode().strip()


def seed(root, spec, baseline=None):
    repository = root / "repository"
    repository.mkdir()
    git(repository, "init", "--object-format=sha1", "-b", "main")
    if baseline is not None:
        if not baseline.is_dir():
            reject("The base repository must be a local Git checkout")
        git(repository, "fetch", "--no-tags", "--", str(baseline.resolve()), "HEAD")
        git(repository, "reset", "--hard", "FETCH_HEAD")
        # Replace the specification capture inside this new run only.
        if (repository / "SPEC.md").is_symlink():
            (repository / "SPEC.md").unlink()
    (repository / "SPEC.md").write_text(spec, encoding="utf-8")
    git(repository, "add", "SPEC.md")
    git(repository, "commit", "--allow-empty", "-m", "Capture project specification")
    (root / "worktrees").mkdir()
    for role in ROLES:
        git(repository, "worktree", "add", "-b", role.lower(),
            str(root / "worktrees" / role.lower()))
    return head(repository)


def submission(root, role, baseline):
    worktree = root / "worktrees" / role.lower()
    repository = root / "repository"
    commit = head(worktree)
    if git(worktree, "status", "--porcelain", "--untracked-files=all"):
        reject(f"{role} must commit its changes before submission")
    if commit == baseline:
        reject("Submission needs a new commit")
    git(repository, "merge-base", "--is-ancestor", baseline, commit)
    revisions = (baseline + ".." + commit)
    if git(repository, "rev-list", "--merges", revisions):
        reject("Role submissions must have linear history")
    for revision in git(repository, "rev-list", revisions).decode().splitlines():
        changed = git(repository, "diff-tree", "--no-commit-id", "--name-only",
                      "--no-renames", "-r", "-z", revision)
        if any(not path.decode().startswith(PREFIX[role]) for path in changed.split(b"\0") if path):
            reject(f"{role} may change files only under {PREFIX[role]}")
    if not git(root / "repository", "diff", "--name-only", baseline, commit, "--", PREFIX[role]):
        reject("Submission needs a changed tree")
    return commit


def candidate(root, forge, probe):
    repository = root / "repository"
    tree = git(repository, "merge-tree", "--write-tree", forge, probe).decode().strip()
    commit = git(repository, "commit-tree", tree, "-p", forge, "-p", probe,
                 "-m", "Integrate implementation and independent acceptance suite").decode().strip()
    git(repository, "update-ref", "refs/foundry/candidate", commit)
    return commit


def snapshot(root, commit, directory):
    if not COMMIT.fullmatch(commit):
        reject("Invalid commit")
    repository = root / "repository"
    # Reject special entries before extracting. Git's archive attributes can also
    # omit or substitute files, so use blobs directly rather than git archive.
    entries = git(repository, "ls-tree", "-rz", commit).split(b"\0")
    from pathlib import PurePosixPath
    for entry in filter(None, entries):
        metadata, name = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.decode().split()
        path = PurePosixPath(name.decode())
        if (mode not in {"100644", "100755"} or kind != "blob" or path.is_absolute()
                or ".." in path.parts or "\\" in str(path)):
            reject("Snapshots must contain regular files and safe relative paths")
        dest = directory.joinpath(*path.parts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(git(repository, "cat-file", "blob", object_id))
        dest.chmod(0o644)


def promote(root, commit, seed_commit):
    repository = root / "repository"
    previous = git(repository, "rev-parse", "refs/heads/main").decode().strip()
    if previous == commit:
        return
    if previous != seed_commit or git(repository, "status", "--porcelain"):
        reject("Main moved or is dirty. Release promotion is blocked")
    git(repository, "merge", "--ff-only", commit)
