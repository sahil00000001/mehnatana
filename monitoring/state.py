"""What the keep-up job remembers from one hourly run to the next (a small JSON file kept in the Actions cache).

It lives outside the database on purpose: when the database is down, the job still has to know whether it has
already sent the "not answering" email, and must keep the readings it could not save.
"""
import json
from dataclasses import asdict, dataclass, field, fields

MAX_PENDING = 24 * 31  # a month of hourly readings


@dataclass
class KeepUpState:
    db_up: bool | None = None          # None: never checked (first run, or the cache was emptied)
    site_up: bool | None = None
    storage_level: int = 0             # 0, 80 or 90: the last storage warning level sent
    token_warned_on: str | None = None  # IST date of the last "token no longer works" email
    pending: list = field(default_factory=list)  # readings taken while the database was down

    @classmethod
    def load(cls, path):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
            known = {f.name for f in fields(cls)}
            return cls(**{k: v for k, v in data.items() if k in known})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self, path):
        self.pending = self.pending[-MAX_PENDING:]
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(asdict(self), handle, indent=1)
