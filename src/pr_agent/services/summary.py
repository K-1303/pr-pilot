from pr_agent.domain.models import PR


def format_summary(prs: list[PR]) -> str:
    authored = [pr for pr in prs if pr.role == "author"]
    to_review = [pr for pr in prs if pr.role == "reviewer"]

    def format_prs(items: list[PR]) -> str:
        if not items:
            return "None"
        return "\n".join(f"- {pr.ref} ({pr.state})" for pr in items)

    return (
        "PR summary\n\n"
        "Your PRs\n"
        f"{format_prs(authored)}\n\n"
        "To review\n"
        f"{format_prs(to_review)}"
    )
