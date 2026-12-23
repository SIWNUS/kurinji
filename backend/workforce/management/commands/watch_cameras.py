import logging
import signal
import threading
import time

from django.core.cache import cache
from django.core.management.base import BaseCommand, CommandError
from django.db import OperationalError, close_old_connections, connection

from workforce.cameras import Watcher

log = logging.getLogger(__name__)
LOCK = 730_551


class Command(BaseCommand):
    help = "Reads the network cameras and records attendance. Runs until it is stopped."

    def add_arguments(self, parser):
        parser.add_argument("--part", default="1/1", help="For many cameras: 1/3, 2/3 and 3/3 are three programs that share them.")
        parser.add_argument("--seconds", type=float, default=0, help="Stop after this long, for trying it out.")

    def handle(self, seconds=0, part="1/1", **_):
        try:
            mine, parts = (int(x) for x in part.split("/"))
        except ValueError:
            raise CommandError("Write the part like 1/3.")
        if not 1 <= mine <= parts:
            raise CommandError("Write the part like 1/3.")
        self.key = LOCK + mine
        done = threading.Event()
        for s in (signal.SIGTERM, signal.SIGINT):
            signal.signal(s, lambda *a: done.set())
        end = time.monotonic() + seconds if seconds else None
        watcher, holding, checked = Watcher(mine, parts), False, 0.0
        try:
            while not done.is_set() and (not end or time.monotonic() < end):
                began = time.monotonic()
                try:
                    if began - checked > 5:
                        checked = began
                        if not holding or not connection.is_usable():
                            close_old_connections()
                            holding = self.lock()
                            if not holding:
                                self.stdout.write("Another copy is already watching the cameras. Waiting.")
                        cache.set("cameras:alive", 1, 60)
                        if holding:
                            watcher.refresh()
                    if holding:
                        watcher.step()
                except OperationalError:
                    log.warning("The database is not available. Trying again.")
                    connection.close()
                    holding, checked = False, 0.0
                    done.wait(3)
                except Exception:
                    log.exception("A camera picture could not be handled")
                    done.wait(1)
                done.wait(max(0.02, 0.4 - (time.monotonic() - began)))
        finally:
            watcher.stop()

    def lock(self):
        with connection.cursor() as c:
            c.execute("SELECT pg_try_advisory_lock(%s)", [self.key])
            return c.fetchone()[0]
