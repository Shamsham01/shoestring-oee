"""Who is performing a production command.

Commands take an actor, not a raw request, so a later badge or PIN identification
can supply the same object. Phase 3a only authenticates a signed-in user
(``SESSION_LOGIN``).
"""

from __future__ import annotations

from dataclasses import dataclass

from apps.accounts.roles import has_role

SESSION_LOGIN = "SESSION_LOGIN"


@dataclass(frozen=True)
class Actor:
    user: object
    method: str = SESSION_LOGIN

    def has_role(self, *roles: str) -> bool:
        return has_role(self.user, *roles)
