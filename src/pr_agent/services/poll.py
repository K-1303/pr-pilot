from pr_agent.ports import CodeHost, PRState


class PollService:
    def __init__(self, host: CodeHost, state: PRState) -> None:
        self._host = host
        self._state = state

    def poll(self) -> int:
        return self._state.sync(self._host.list_prs())
