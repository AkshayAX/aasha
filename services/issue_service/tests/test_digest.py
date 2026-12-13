"""Daily / monthly digests: who gets what, rendering, the outbox, delivery retries and the schedule."""
from datetime import UTC, date, datetime, time, timedelta
from email import message_from_bytes
from email.policy import default as default_policy
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from app import digest, mailer
from app.main import db
from app.models import Issue, OutboundMail

from .test_directory import DEMO_EMAIL, admin, csv_of, load_gba, sync, upload, verified  # noqa: F401

CFG = digest.DigestConfig(public_base_url="https://aasha.example.org", allow_demo=False)
TODAY = date(2026, 12, 12)


async def setup_ward(tmp_path, *contacts: str):
    await load_gba(tmp_path)
    await sync()
    if contacts:
        assert (await upload(csv_of(*contacts)))["errors"] == []


async def enqueue(kind="daily", day=TODAY, cfg=CFG, **kw):
    async with db.session_factory() as session:
        return await digest.enqueue(session, kind, day, cfg, **kw)


async def outbox() -> list[OutboundMail]:
    async with db.session_factory() as session:
        return list(await session.scalars(select(OutboundMail).order_by(OutboundMail.position_code)))


ENGINEER = verified("GBA-5/W/21/ae_works", "R. Engineer", "ae.w21@example.gov.in")


async def test_daily_digest_goes_once_to_the_verified_post(tmp_path, citizen):
    await setup_ward(tmp_path, ENGINEER)
    kavya = citizen("kavya")
    await kavya.report(category="road_damage", title="Deep pothole near the bus stop")
    await kavya.report(category="garbage")                       # nobody verified for garbage: held
    result = await enqueue()
    assert result["status"] == "queued" and result["mails"] == 1
    assert result["held_for_review"] == {"needs_contact": 1}
    assert (await enqueue())["status"] == "already built"        # the scheduler can tick as often as it likes
    [mail] = await outbox()
    assert mail.to_email == "ae.w21@example.gov.in" and mail.contact_status == "verified"
    assert mail.idempotency_key == "digest_daily:2026-12-12:GBA-5/W/21/ae_works"
    assert mail.subject.startswith("1 open complaint (1 new) · Ward 21 Kengeri office")
    assert "Deep pothole near the bus stop" in mail.html and "https://aasha.example.org/issues/" in mail.html
    assert "kavya" not in mail.html + mail.text_body + mail.attachments[0]["content"]   # reporters stay private
    rows = mail.attachments[0]["content"].splitlines()
    assert rows[0].startswith("code,category,title,ward") and len(rows) == 2
    again = await enqueue(again=True)
    assert again["run"] == 2 and len(await outbox()) == 2


async def test_unverified_and_demo_contacts_get_nothing_unless_demo_is_allowed(tmp_path, citizen):
    await load_gba(tmp_path)
    await sync(include_demo=True, demo_email=DEMO_EMAIL)
    await citizen("kavya").report(category="road_damage")
    assert (await enqueue())["mails"] == 0
    demo_cfg = digest.DigestConfig(public_base_url="http://localhost:3000", allow_demo=True)
    assert (await enqueue(day=TODAY + timedelta(days=1), cfg=demo_cfg))["mails"] == 1
    [mail] = await outbox()
    assert mail.to_email == DEMO_EMAIL and mail.subject.startswith("[DEMO] ")
    assert "Demo mail." in mail.html


async def test_local_photos_are_embedded_hosted_ones_linked(tmp_path, citizen):
    await setup_ward(tmp_path, ENGINEER)
    kavya = citizen("kavya")
    await kavya.report(category="road_damage")
    async with db.session_factory() as session:
        await session.execute(update(Issue).values(photo_url="/api/issues/media/ab/photo.jpg"))
        await session.commit()
    local = digest.DigestConfig(public_base_url="http://localhost:3000")
    await enqueue(cfg=local)
    [mail] = await outbox()
    assert mail.inline_images and f"cid:{mail.inline_images[0]['cid']}" in mail.html
    await enqueue(day=TODAY + timedelta(days=1))                 # public base URL: a plain link
    hosted = (await outbox())[1]
    assert hosted.inline_images == [] and "https://aasha.example.org/api/issues/media/ab/photo.jpg" in hosted.html

    upload_dir = tmp_path / "uploads"
    (upload_dir / "ab").mkdir(parents=True)
    (upload_dir / "ab" / "photo.jpg").write_bytes(b"\xff\xd8\xff\xe0 fake jpeg")
    msg = mailer.build_message(mail, mailer.MailConfig(upload_dir=str(upload_dir), mail_from="Aasha <n@x.org>"))
    parsed = message_from_bytes(msg.as_bytes(), policy=default_policy)
    kinds = [p.get_content_type() for p in parsed.walk()]
    assert {"text/plain", "text/html", "image/jpeg", "text/csv"} <= set(kinds)
    assert parsed["Auto-Submitted"] == "auto-generated"


class FlakyTransport:
    name = "test"

    def __init__(self, error: Exception | None = None) -> None:
        self.error, self.sent = error, []

    async def send(self, msg):
        if self.error:
            raise self.error
        self.sent.append(msg)
        return "msg-1"


async def test_delivery_sends_retries_and_gives_up_on_permanent_errors(tmp_path, citizen):
    await setup_ward(tmp_path, ENGINEER)
    await citizen("kavya").report(category="road_damage")
    await enqueue()
    cfg = mailer.MailConfig(rate_per_sec=0)

    flaky = FlakyTransport(ConnectionError("provider down"))
    assert await mailer.send_due(db.session_factory, flaky, cfg) == {"sent": 0, "retry": 1, "failed": 0}
    [mail] = await outbox()
    assert mail.status == "queued" and mail.attempts == 1 and mail.next_attempt_at > datetime.now(UTC)
    assert await mailer.send_due(db.session_factory, flaky, cfg) == {"sent": 0, "retry": 0, "failed": 0}  # not due

    async with db.session_factory() as session:
        await session.execute(update(OutboundMail).values(next_attempt_at=datetime.now(UTC)))
        await session.commit()
    ok = FlakyTransport()
    assert await mailer.send_due(db.session_factory, ok, cfg) == {"sent": 1, "retry": 0, "failed": 0}
    [mail] = await outbox()
    assert mail.status == "sent" and mail.provider_message_id == "msg-1" and len(ok.sent) == 1
    assert await mailer.send_due(db.session_factory, ok, cfg) == {"sent": 0, "retry": 0, "failed": 0}

    await enqueue(again=True)
    bad = FlakyTransport(mailer.PermanentError("MessageRejected: address not verified"))
    assert await mailer.send_due(db.session_factory, bad, cfg) == {"sent": 0, "retry": 0, "failed": 1}


async def test_outbox_transport_writes_eml_files(tmp_path, citizen):
    await setup_ward(tmp_path, ENGINEER)
    await citizen("kavya").report(category="road_damage")
    await enqueue()
    cfg = mailer.MailConfig(outbox_dir=str(tmp_path / "out"), rate_per_sec=0)
    await mailer.send_due(db.session_factory, mailer.build_transport(cfg), cfg)
    [eml] = list((tmp_path / "out").glob("*.eml"))
    assert b"Subject: 1 open complaint" in eml.read_bytes()


async def test_monthly_record_goes_to_joint_commissioner_and_commissioner(tmp_path, citizen):
    await setup_ward(
        tmp_path,
        verified("GBA-5/Z/rajarajeshwarinagar/joint_commissioner", "JC", "jc.rrnagar@example.gov.in"),
        verified("GBA-5/commissioner", "Commissioner", "comm.west@example.gov.in"))
    kavya = citizen("kavya")
    await kavya.report(category="road_damage")
    await kavya.report(category="garbage")
    async with db.session_factory() as session:   # both filed in November
        await session.execute(update(Issue).values(created_at=datetime(2026, 11, 10, tzinfo=UTC)))
        await session.commit()
    result = await enqueue("monthly", date(2026, 11, 1))
    assert result["period"] == "2026-11" and result["mails"] == 2
    mails = await outbox()
    assert {m.to_email for m in mails} == {"jc.rrnagar@example.gov.in", "comm.west@example.gov.in"}
    assert all("2 opened, 0 resolved, 2 pending" in m.subject for m in mails)
    assert "Ward 21 Kengeri" in mails[0].html


async def test_digest_preview_pages_recipients_with_totals(tmp_path, citizen, client, admin):  # noqa: F811
    await setup_ward(
        tmp_path,
        verified("GBA-5/Z/rajarajeshwarinagar/joint_commissioner", "JC", "jc.rrnagar@example.gov.in"),
        verified("GBA-5/commissioner", "Commissioner", "comm.west@example.gov.in"))
    kavya = citizen("kavya")
    await kavya.report(category="road_damage")
    await kavya.report(category="garbage")
    async with db.session_factory() as session:
        await session.execute(update(Issue).values(created_at=datetime(2026, 11, 10, tzinfo=UTC)))
        await session.commit()
    url = "/api/issues/admin/digests/preview?kind=monthly&period=2026-11-01"
    first = (await client.get(url + "&limit=1", headers=admin)).json()
    assert first["totals"] == {"mails": 2, "issues": 4} and len(first["mails"]) == 1 and first["next_cursor"]
    second = (await client.get(url + f"&limit=1&cursor={first['next_cursor']}", headers=admin)).json()
    assert len(second["mails"]) == 1 and second["next_cursor"] is None
    assert {first["mails"][0]["to"], second["mails"][0]["to"]} == {"jc.rrnagar@example.gov.in",
                                                                    "comm.west@example.gov.in"}
    found = (await client.get(url + "&q=comm.west", headers=admin)).json()
    assert [m["to"] for m in found["mails"]] == ["comm.west@example.gov.in"] and found["totals"]["mails"] == 2


@pytest.mark.parametrize("local_now, expected", [
    (datetime(2026, 12, 12, 7, 59), []),
    (datetime(2026, 12, 12, 8, 0), [("daily", date(2026, 12, 12)), ("monthly", date(2026, 11, 1))]),
    (datetime(2026, 12, 1, 9, 0), [("daily", date(2026, 12, 1)), ("monthly", date(2026, 11, 1))]),
])
def test_schedule(local_now, expected):
    tz = ZoneInfo("Asia/Kolkata")
    now = local_now.replace(tzinfo=tz).astimezone(UTC)
    assert mailer.due_periods(now, mailer.Schedule(enabled=True, daily_at=time(8, 0), monthly_day=1), tz) == expected
    assert mailer.due_periods(now, mailer.Schedule(), tz) == []   # automatic sending is off by default


async def test_digest_admin_endpoints(tmp_path, citizen, client, admin):  # noqa: F811
    await setup_ward(tmp_path, ENGINEER)
    issue = (await citizen("kavya").report(category="road_damage")).json()["issue"]
    assert (await client.get("/api/issues/admin/digests/preview")).status_code == 401
    assert (await client.get("/api/issues/digests/preview")).status_code in (404, 405, 422)  # no public addresses

    preview = (await client.get("/api/issues/admin/digests/preview?kind=daily", headers=admin)).json()
    assert [m["to"] for m in preview["mails"]] == ["ae.w21@example.gov.in"]
    html = await client.get("/api/issues/admin/digests/preview/GBA-5/W/21/ae_works.html?kind=daily", headers=admin)
    assert html.headers["content-type"].startswith("text/html") and issue["title"] in html.text

    run = (await client.post("/api/issues/admin/digests/run?kind=daily", headers=admin)).json()
    assert run["status"] == "queued" and run["mails"] == 1
    box = (await client.get("/api/issues/admin/mail/outbox", headers=admin)).json()
    assert box["mails"][0]["status"] == "queued" and box["runs"][0]["actor"] == "admin_kavya"


async def test_send_now_builds_a_fresh_copy_and_sends_it_immediately(tmp_path, citizen, client, admin,  # noqa: F811
                                                                     monkeypatch):
    from app import main

    await setup_ward(tmp_path, ENGINEER, verified("GBA-5/W/21/health_inspector", "H", "hi.w21@example.gov.in"))
    kavya = citizen("kavya")
    await kavya.report(category="road_damage")
    await kavya.report(category="garbage")
    sent = FlakyTransport()
    monkeypatch.setattr(main.mailer, "transport_for", lambda cfg: sent)
    monkeypatch.setattr(main.settings, "mail_rate_per_sec", 0)

    one = (await client.post("/api/issues/admin/digests/send-now?kind=daily&position_code=GBA-5/W/21/ae_works",
                             headers=admin)).json()
    assert one["counts"]["sent"] == 1 and [m["to"] for m in one["mails"]] == ["ae.w21@example.gov.in"]
    assert len(sent.sent) == 1
    all_ = (await client.post("/api/issues/admin/digests/send-now?kind=daily", headers=admin)).json()
    assert all_["counts"]["sent"] == 2 and all_["run"] == 2
    missing = await client.post("/api/issues/admin/digests/send-now?kind=daily&position_code=nope", headers=admin)
    assert missing.status_code == 404
