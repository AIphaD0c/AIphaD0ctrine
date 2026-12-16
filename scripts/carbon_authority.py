"""K1/K2 prerequisites for trusted GitHub Actions jobs in AIphaD0ctrine.

These checks do not authenticate a local process or grant approval. GitHub
enforces reviews, and each caller still checks its operation-specific inputs.
"""

OWNER = "AIphaD0c"
OWNER_ID = "273951503"
REPOSITORY_ID = "1202625827"


def carbon_owns_all(root):
    """Keep the one wildcard rule. A later path rule could override the owner."""
    path = root / ".github" / "CODEOWNERS"
    try:
        if (path.parent.is_symlink() or path.is_symlink() or not path.is_file()
                or path.stat().st_size > 3_000_000):
            return False
        lines = path.read_text(encoding="utf-8").split("\n")
    except (OSError, UnicodeError):
        return False
    return [line for line in lines if line and not line.startswith("#")] == [f"* @{OWNER}"]


def first_main_attempt(env):
    return (env.get("GITHUB_REPOSITORY") == "AIphaD0c/AIphaD0ctrine"
            and env.get("GITHUB_REPOSITORY_ID") == REPOSITORY_ID
            and env.get("GITHUB_REPOSITORY_OWNER_ID") == OWNER_ID
            and env.get("GITHUB_REF") == "refs/heads/main"
            and env.get("GITHUB_RUN_ATTEMPT") == "1")


def carbon_dispatch(env):
    return (first_main_attempt(env)
            and env.get("GITHUB_EVENT_NAME") == "workflow_dispatch"
            and env.get("GITHUB_ACTOR") == OWNER
            and env.get("GITHUB_ACTOR_ID") == OWNER_ID
            and env.get("GITHUB_TRIGGERING_ACTOR") == OWNER)
