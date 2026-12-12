"""Protocol shared by authenticated request principals."""

from __future__ import annotations

from typing import Protocol


class PrincipalLike(Protocol):
    user_id: str
