from pr_agent.domain.models import PR, Change


def detect_changes(previous: PR | None, current: PR) -> list[Change]:
    if previous is None:
        if current.state not in ("closed", "merged"):
            return [Change(current.ref, "opened", current.head_sha)]
        return []

    changes: list[Change] = []
    if previous.state in ("closed", "merged") and current.state not in ("closed", "merged"):
        changes.append(Change(current.ref, "opened", current.head_sha))
    elif previous.state not in ("closed", "merged") and current.state in ("closed", "merged"):
        changes.append(Change(current.ref, "closed", current.state))

    if previous.head_sha != current.head_sha:
        changes.append(Change(current.ref, "commits", current.head_sha))
    if current.last_comment_at and previous.last_comment_at != current.last_comment_at:
        changes.append(Change(current.ref, "comment", current.last_comment_at))
    if previous.ci_status != current.ci_status and current.ci_status is not None:
        changes.append(Change(current.ref, "ci", current.ci_status))
    return changes
