"""Weekly reports. They run while the agent is running; a missed one runs at the next start."""

import asyncio
import json
import logging
import re
import time
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Awaitable, Callable, Dict, List, Optional

logger = logging.getLogger("agent")

MAX_SCHEDULES = 20
CHECK_SECONDS = 20
CHANGES_HEADING = re.compile(r"^(#{1,6})[ \t]*\**Changes since the last report\b.*$", re.IGNORECASE | re.MULTILINE)


def next_time(weekday: int, hour: int, after: float) -> float:
    """The next given weekday (Monday is 0) and hour, in this Mac's time zone."""
    now = datetime.fromtimestamp(after)
    due = now.replace(hour=hour, minute=0, second=0, microsecond=0) + timedelta(days=(weekday - now.weekday()) % 7)
    return (due if due > now else due + timedelta(days=7)).timestamp()


def changes_only(report: str) -> Optional[str]:
    """The section about what changed since the last report, or None if there is none."""
    match = CHANGES_HEADING.search(report)
    if not match:
        return None
    rest = report[match.end():]
    end = re.search(r"^#{1,%d}[ \t]" % len(match.group(1)), rest, re.MULTILINE)
    return (match.group(0) + (rest[:end.start()] if end else rest)).strip()


class Schedules:
    def __init__(self, file: Path, run: Callable[[dict, Optional[str]], Awaitable[dict]]):
        """`run` gets a schedule and its last report, and returns the new answer."""
        self.file = file
        self.run = run
        self.running: Optional[str] = None
        self._event: Optional[asyncio.Event] = None  # created in `loop`: on Python 3.9 it belongs to one event loop
        self._items: Optional[Dict[str, dict]] = None

    @property
    def items(self) -> Dict[str, dict]:
        if self._items is None:
            try:
                self._items = {s["id"]: s for s in json.loads(self.file.read_text())}
            except FileNotFoundError:
                self._items = {}
            except (OSError, ValueError, KeyError, TypeError):
                logger.exception("the saved schedules could not be read")
                if self.file.exists():
                    self.file.replace(self.file.with_suffix(".broken.json"))  # kept, not overwritten
                self._items = {}
        return self._items

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.file.with_suffix(".tmp")
        temporary.write_text(json.dumps(list(self.items.values())))
        temporary.replace(self.file)

    def list(self) -> List[dict]:
        return [{**s, "running": s["id"] == self.running} for s in self.items.values()]

    def add(self, task: str, title: str, inputs: Dict[str, str], platforms: List[str], weekday: int, hour: int) -> dict:
        item = {
            "id": uuid.uuid4().hex, "task": task, "title": title, "inputs": inputs, "platforms": platforms,
            "weekday": weekday, "hour": hour, "next_run": next_time(weekday, hour, time.time()),
            "last_run": None, "error": None, "response": None, "changes": None,
        }
        self.items[item["id"]] = item
        self._save()
        return item

    def remove(self, schedule_id: str) -> bool:
        found = self.items.pop(schedule_id, None) is not None
        if found:
            self._save()
        return found

    def run_now(self, schedule_id: str) -> bool:
        item = self.items.get(schedule_id)
        if item is None:
            return False
        if self.running != schedule_id:
            item["next_run"] = time.time()
            self._save()
            if self._event:
                self._event.set()
        return True

    async def run_due(self) -> None:
        """One after the other, so they do not use up the Claude limits at once."""
        while True:
            due = [s for s in self.items.values() if s["next_run"] <= time.time()]
            if not due:
                return
            item = min(due, key=lambda s: s["next_run"])
            self.running = item["id"]
            try:
                last = (item["response"] or {}).get("answer")
                response = await self.run(item, last)
                item.update(response=response, error=None, changes=changes_only(response["answer"]) if last else None)
            except Exception as exc:  # one failing report must not stop the others
                logger.warning("scheduled report failed: %s", exc)
                item["error"] = str(getattr(exc, "message", "") or exc) or "The report failed."
            finally:
                self.running = None
            # Not reached when the agent stops in the middle, so that report runs again at the next start.
            item["last_run"] = time.time()
            item["next_run"] = next_time(item["weekday"], item["hour"], time.time())
            self._save()

    async def loop(self) -> None:
        self._event = asyncio.Event()
        while True:
            try:
                await self.run_due()
            except Exception:
                logger.exception("the scheduler hit an unexpected error")
            self._event.clear()
            try:
                await asyncio.wait_for(self._event.wait(), CHECK_SECONDS)
            except asyncio.TimeoutError:
                pass
