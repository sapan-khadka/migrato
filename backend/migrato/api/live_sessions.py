"""Small per-process, one-revision-per-proposal demo store.

The random proposal ID is a bearer capability, not an authenticated identity.
State resets on process restart; this is intentionally not production storage.
"""

from copy import deepcopy
from secrets import token_urlsafe
from threading import Lock


class ProposalSessions:
    def __init__(self):
        self._lock = Lock()
        self._proposals: dict[str, dict] = {}

    def available(self) -> int:
        with self._lock:
            return sum(entry["state"] == "ready" for entry in self._proposals.values())

    def remember(self, report: dict) -> str:
        with self._lock:
            if len(self._proposals) >= 2:
                raise RuntimeError("Local proposal capacity reached.")
            proposal_id = token_urlsafe(24)
            self._proposals[proposal_id] = {
                "state": "ready",
                "report": deepcopy(report),
            }
            return proposal_id

    def claim(self, proposal_id: str) -> dict:
        with self._lock:
            entry = self._proposals.get(proposal_id)
            if entry is None:
                raise KeyError("Unknown proposal")
            if entry["state"] != "ready":
                raise ValueError("Proposal already claimed")
            entry["state"] = "busy"
            return deepcopy(entry["report"])

    def finish(self, proposal_id: str, *, consumed: bool) -> None:
        with self._lock:
            entry = self._proposals.get(proposal_id)
            if entry is not None and entry["state"] == "busy":
                entry["state"] = "consumed" if consumed else "ready"
