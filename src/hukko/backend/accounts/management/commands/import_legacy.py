"""Copy everything from the FastAPI site's SQLite database into the Django database.

    python manage.py import_legacy ~/.reelpilot/reelpilot.db

Ids are kept (file paths and links stay valid), passwords keep working (rpscrypt hasher),
tokens and 2FA secrets stay encrypted with the same SECRET_KEY. Refuses to run into a
database that already has users, so it can't import twice.
"""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError
from django.core.management.color import no_style
from django.db import connection, transaction

from accounts.models import Event, User
from studio.models import Audit, Job, Post, SocialAccount, Strategy


def ts(value) -> datetime:
    return datetime.fromtimestamp(float(value or 0), tz=timezone.utc)


def js(value, default):
    if value in (None, ""):
        return default
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return default


def password(stored: str) -> str:
    return "rpscrypt$" + stored.split("$", 1)[1] if stored.startswith("scrypt$") else "!" + stored


class Command(BaseCommand):
    help = "Import users, reels, accounts and history from the FastAPI site's SQLite database"

    def add_arguments(self, parser):
        parser.add_argument("source", type=Path)

    def handle(self, source: Path, **opts):
        if not source.is_file():
            raise CommandError(f"Нет файла {source}")
        if User.objects.exists():
            raise CommandError("В новой базе уже есть пользователи — перенос не повторяю")
        db = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
        db.row_factory = sqlite3.Row
        rows = lambda table: [dict(r) for r in db.execute(f"SELECT * FROM {table}")]  # noqa: E731
        with transaction.atomic():
            users = [User(id=r["id"], email=r["email"], password=password(r["pw_hash"]), plan=r["plan"],
                          birth_date=r.get("birth_date") or None, totp_secret=r.get("totp_secret"),
                          totp_on=bool(r.get("totp_on")), totp_last=r.get("totp_last") or 0,
                          backup_codes=js(r.get("backup_codes"), []), created_at=ts(r["created_at"]))
                     for r in rows("users")]
            self.save(User, users, ["created_at"])
            jobs = [Job(id=r["id"], user_id=r["user_id"], status=r["status"], stage=r["stage"],
                        source_name=r["source_name"][:200], input_path=r["input_path"], output_path=r["output_path"],
                        parts=js(r.get("parts"), []), language=r["language"], edit_style=r.get("edit_style") or "classic",
                        broll=js(r.get("broll"), {}), result=js(r["result"], None), error=r["error"],
                        deleted=bool(r.get("deleted")), created_at=ts(r["created_at"]), updated_at=ts(r["updated_at"]))
                    for r in rows("jobs")]
            self.save(Job, jobs, ["created_at", "updated_at"])
            self.save(SocialAccount, [SocialAccount(
                user_id=r["user_id"], platform=r["platform"], name=r["name"], access_token=r["access_token"],
                refresh_token=r["refresh_token"], expires_at=r["expires_at"], external_id=r.get("external_id"))
                for r in rows("accounts")], [])
            posts = [Post(id=r["id"], job_id=r["job_id"], user_id=r["user_id"], platform=r["platform"],
                          status=r["status"], title=r["title"][:300], description=r["description"] or "",
                          privacy=r["privacy"], external_id=r["external_id"], url=r["url"], error=r["error"],
                          options=js(r.get("options"), {}), created_at=ts(r["created_at"]), updated_at=ts(r["updated_at"]))
                     for r in rows("posts")]
            self.save(Post, posts, ["created_at", "updated_at"])
            self.save(Strategy, [Strategy(id=r["id"], user_id=r["user_id"], channel=r["channel"], niche=r["niche"],
                                          data=js(r["data"], {}), created_at=ts(r["created_at"]))
                                 for r in rows("strategies")], ["created_at"])
            self.save(Audit, [Audit(id=r["id"], user_id=r["user_id"], platform=r["platform"], data=js(r["data"], {}),
                                    created_at=ts(r["created_at"])) for r in rows("audits")], ["created_at"])
            known = {u.id for u in users}
            self.save(Event, [Event(id=r["id"], user_id=r["user_id"] if r["user_id"] in known else None,
                                    kind=r["kind"], payload=js(r["payload"], {}), created_at=ts(r["created_at"]))
                              for r in rows("events")], ["created_at"])
            with connection.cursor() as cur:       # next ids continue after the imported ones (Postgres)
                for sql in connection.ops.sequence_reset_sql(no_style(), [User, Strategy, Audit, Event, SocialAccount]):
                    cur.execute(sql)
        db.close()
        self.stdout.write(self.style.SUCCESS("Перенесено: " + ", ".join(
            f"{m.__name__} {m.objects.count()}" for m in (User, Job, SocialAccount, Post, Strategy, Audit, Event))))

    @staticmethod
    def save(model, objs, stamp_fields):
        """bulk_create sets auto_now(_add) fields to now; put the original times back with bulk_update."""
        if not objs:
            return
        stamps = [{f: getattr(o, f) for f in stamp_fields} for o in objs]
        created = model.objects.bulk_create(objs, batch_size=500)
        if stamp_fields:
            for obj, s in zip(created, stamps):
                for f, v in s.items():
                    setattr(obj, f, v)
            model.objects.bulk_update(created, stamp_fields, batch_size=500)
