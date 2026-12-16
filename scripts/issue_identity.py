"""K3: verify GitHub's issue metadata before interpreting workflow records."""

REPOSITORY = "AIphaD0c/AIphaD0ctrine"
REPOSITORY_URL = "https://api.github.com/repos/" + REPOSITORY
CREATOR_FILTER = "creator=github-actions%5Bbot%5D"


def trusted_issue(issue):
    """The list filter saves API calls. Only GitHub's structured fields count."""
    if not isinstance(issue, dict) or "pull_request" in issue:
        return False
    author = issue.get("user")
    number = issue.get("number")
    return (isinstance(author, dict)
            and author.get("type") == "Bot" and author.get("login") == "github-actions[bot]"
            and type(author.get("id")) is int and author["id"] == 41898282
            and type(issue.get("id")) is int and issue["id"] > 0
            and type(number) is int and number > 0
            and issue.get("repository_url") == REPOSITORY_URL
            and issue.get("url") == f"{REPOSITORY_URL}/issues/{number}"
            and issue.get("state") in ("open", "closed")
            and isinstance(issue.get("title"), str) and isinstance(issue.get("body"), str))
