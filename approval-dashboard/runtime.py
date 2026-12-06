from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable
from uuid import uuid4


@dataclass
class Runtime:
    clock: Callable[[], datetime] = field(
        default=lambda: datetime.now(timezone.utc)
    )
    id_factory: Callable[[], str] = field(default=lambda: str(uuid4()))

    def now(self) -> datetime:
        value = self.clock()
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    def new_id(self) -> str:
        value = self.id_factory()
        if not isinstance(value, str) or not value:
            raise ValueError("ID factory must return a non-empty string")
        return value


DEFAULT_RUNTIME = Runtime()
