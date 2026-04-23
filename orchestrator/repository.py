from __future__ import annotations

from datetime import datetime, timedelta, timezone
import random
from typing import Any
from uuid import uuid4

from sqlalchemy import and_, create_engine, func, or_, select
from sqlalchemy.orm import Session, sessionmaker

from .models import Base, Task, TaskEvent, TaskStatus


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


class TaskRepository:
    def __init__(self, db_url: str, lease_seconds: int) -> None:
        self.engine = create_engine(db_url, future=True)
        self.session_factory = sessionmaker(self.engine, expire_on_commit=False, class_=Session)
        self.lease_seconds = lease_seconds

    def init_db(self) -> None:
        Base.metadata.create_all(self.engine)

    def write_event(
        self,
        session: Session,
        task_id: str,
        event_type: str,
        message: str,
        *,
        level: str = "INFO",
        details: dict[str, Any] | None = None,
    ) -> None:
        session.add(
            TaskEvent(
                task_id=task_id,
                event_type=event_type,
                level=level,
                message=message,
                details=details,
            )
        )

    def upsert_registry_tasks(self, entries: list[dict[str, Any]]) -> int:
        inserted_or_updated = 0
        with self.session_factory.begin() as session:
            for item in entries:
                task_id = item["id"]
                existing = session.get(Task, task_id)
                run_at = datetime.fromisoformat(item["run_at"])
                if run_at.tzinfo is None:
                    run_at = run_at.replace(tzinfo=timezone.utc)
                payload = item.get("payload", {})
                if existing is None:
                    task = Task(
                        id=task_id,
                        manifest_id=item["manifest_id"],
                        intent_id=item["intent_id"],
                        run_at=run_at,
                        payload=payload,
                        status=TaskStatus.SCHEDULED,
                        max_attempts=int(item.get("max_attempts", 5)),
                    )
                    session.add(task)
                    self.write_event(
                        session,
                        task_id,
                        "task_registered",
                        "Task added from scheduler registry.",
                        details={"run_at": task.run_at.isoformat()},
                    )
                    inserted_or_updated += 1
                    continue

                if existing.status in (TaskStatus.SUCCEEDED, TaskStatus.DEAD_LETTER, TaskStatus.CANCELLED):
                    continue
                existing.run_at = run_at
                existing.payload = payload
                existing.max_attempts = int(item.get("max_attempts", existing.max_attempts))
                existing.updated_at = utcnow()
                self.write_event(
                    session,
                    task_id,
                    "task_updated",
                    "Task updated from scheduler registry.",
                    details={"run_at": existing.run_at.isoformat()},
                )
                inserted_or_updated += 1
        return inserted_or_updated

    def recover_stale_running_tasks(self) -> int:
        now = utcnow()
        recovered = 0
        with self.session_factory.begin() as session:
            stale = session.scalars(
                select(Task).where(
                    Task.status == TaskStatus.RUNNING,
                    Task.locked_until.is_not(None),
                    Task.locked_until < now,
                )
            ).all()
            for task in stale:
                task.status = TaskStatus.RETRY_WAIT
                task.next_retry_at = now
                task.lock_token = None
                task.locked_until = None
                task.last_error = "Recovered after worker crash/timeout."
                self.write_event(
                    session,
                    task.id,
                    "task_recovered",
                    "Recovered stale RUNNING task after lease expiry.",
                    level="WARNING",
                )
                recovered += 1
        return recovered

    def next_due_time(self) -> datetime | None:
        now = utcnow()
        with self.session_factory() as session:
            candidates = session.execute(
                select(
                    func.min(
                        func.coalesce(Task.next_retry_at, Task.run_at)
                    )
                ).where(
                    Task.status.in_([TaskStatus.SCHEDULED, TaskStatus.RETRY_WAIT]),
                    or_(
                        Task.locked_until.is_(None),
                        Task.locked_until < now,
                    ),
                )
            ).scalar_one_or_none()
            if candidates is None:
                return None
            return as_utc(candidates)

    def claim_due_tasks(self, batch_size: int) -> list[Task]:
        now = utcnow()
        lease_until = now + timedelta(seconds=self.lease_seconds)
        claimed: list[Task] = []
        with self.session_factory.begin() as session:
            rows = session.scalars(
                select(Task)
                .where(
                    Task.status.in_([TaskStatus.SCHEDULED, TaskStatus.RETRY_WAIT]),
                    or_(
                        and_(Task.status == TaskStatus.SCHEDULED, Task.run_at <= now),
                        and_(Task.status == TaskStatus.RETRY_WAIT, Task.next_retry_at <= now),
                    ),
                    or_(Task.locked_until.is_(None), Task.locked_until < now),
                )
                .order_by(Task.run_at.asc())
                .limit(batch_size)
            ).all()

            for task in rows:
                task.status = TaskStatus.RUNNING
                task.lock_token = uuid4().hex
                task.locked_until = lease_until
                task.updated_at = now
                self.write_event(
                    session,
                    task.id,
                    "task_claimed",
                    "Task claimed by orchestrator.",
                    details={"lock_token": task.lock_token},
                )
                claimed.append(task)
        return claimed

    def mark_success(self, task_id: str, lock_token: str, result_summary: str) -> bool:
        with self.session_factory.begin() as session:
            task = session.get(Task, task_id)
            if not task or task.lock_token != lock_token:
                return False
            task.status = TaskStatus.SUCCEEDED
            task.lock_token = None
            task.locked_until = None
            task.last_error = None
            task.result_summary = result_summary
            task.updated_at = utcnow()
            self.write_event(session, task.id, "task_succeeded", "Task finished successfully.")
            return True

    def mark_retry_or_dead_letter(
        self,
        task_id: str,
        lock_token: str,
        error_message: str,
        min_retry_seconds: int,
        max_retry_seconds: int,
        backoff_factor: float,
    ) -> tuple[bool, TaskStatus, int]:
        now = utcnow()
        with self.session_factory.begin() as session:
            task = session.get(Task, task_id)
            if not task or task.lock_token != lock_token:
                return False, TaskStatus.CANCELLED, 0
            task.attempt_count += 1
            exponent = max(0, task.attempt_count - 1)
            base_delay = int(min_retry_seconds * (backoff_factor**exponent))
            retry_delay_seconds = min(
                max_retry_seconds,
                max(min_retry_seconds, base_delay + random.randint(0, min_retry_seconds)),
            )
            task.last_error = error_message
            task.lock_token = None
            task.locked_until = None
            task.updated_at = now
            if task.attempt_count >= task.max_attempts:
                task.status = TaskStatus.DEAD_LETTER
                self.write_event(
                    session,
                    task.id,
                    "task_dead_letter",
                    "Task exhausted retries and moved to dead letter.",
                    level="ERROR",
                    details={"attempt_count": task.attempt_count, "error": error_message},
                )
                return True, TaskStatus.DEAD_LETTER, task.attempt_count
            task.status = TaskStatus.RETRY_WAIT
            task.next_retry_at = now + timedelta(seconds=retry_delay_seconds)
            self.write_event(
                session,
                task.id,
                "task_retry_scheduled",
                "Task failed and was rescheduled for retry.",
                level="WARNING",
                details={
                    "attempt_count": task.attempt_count,
                    "retry_in_seconds": retry_delay_seconds,
                    "error": error_message,
                },
            )
            return True, TaskStatus.RETRY_WAIT, task.attempt_count

    def health_snapshot(self) -> dict[str, int]:
        with self.session_factory() as session:
            total = session.scalar(select(func.count()).select_from(Task)) or 0
            running = session.scalar(
                select(func.count()).select_from(Task).where(Task.status == TaskStatus.RUNNING)
            ) or 0
            queued = session.scalar(
                select(func.count())
                .select_from(Task)
                .where(Task.status.in_([TaskStatus.SCHEDULED, TaskStatus.RETRY_WAIT]))
            ) or 0
            dead = session.scalar(
                select(func.count()).select_from(Task).where(Task.status == TaskStatus.DEAD_LETTER)
            ) or 0
            succeeded = session.scalar(
                select(func.count()).select_from(Task).where(Task.status == TaskStatus.SUCCEEDED)
            ) or 0
            return {
                "total": int(total),
                "running": int(running),
                "queued": int(queued),
                "dead_letter": int(dead),
                "succeeded": int(succeeded),
            }
