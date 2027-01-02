"""python -m maildesk worker | web | check | issue | rehearse | drill | code | message"""
from __future__ import annotations

import argparse
import logging
import sys

from . import auth, check, issue, worker
from .config import database_path, load
from .drill import drill
from .store import Store


def main() -> int:
    parser = argparse.ArgumentParser(prog="maildesk")
    parser.add_argument("command", choices=["worker", "web", "check", "issue", "rehearse", "drill", "code", "message"], help=(
        "worker: run the schedule; web: serve the site; check: one full check now; "
        "rehearse: run four weeks of past mail, send nothing; drill: score the AI on invented attacks; "
        "code: a one-time code to add a phone or computer; message: send a test message"))
    command = parser.parse_args().command
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)        # it would log the secret webhook address

    if command == "web":
        import uvicorn

        from .web import create_app
        uvicorn.run(create_app(), host="0.0.0.0", port=8000, access_log=False)  # noqa: S104 - inside a container
        return 0
    store = Store(database_path())
    if command == "code":
        print("Open /setup on the site and enter this code within 15 minutes:\n\n   ", auth.new_setup_code(store))
        return 0
    desk = check.live_desk(load(), store)
    if command == "message":
        sent = desk.send("test", "✅ Maildesk can reach you. This is a test.")
        print("Sent." if sent else "NOT sent. Check NOTIFY_URL and that the n8n workflow is published.")
        return 0 if sent else 1
    if command in {"rehearse", "drill"}:
        print(check.rehearse(desk) if command == "rehearse" else drill(desk.judge))
        return 0
    if command == "issue":
        number = issue.make(desk)
        print(f"Issue {number} is ready: {desk.settings.site_url}/issue/{number}")
        return 0
    if command == "check":
        check.learn(desk)
        check.full_check(desk, slot=f"by hand {check.stamp()}")
        return 0
    worker.run(desk)
    return 0


if __name__ == "__main__":
    sys.exit(main())
