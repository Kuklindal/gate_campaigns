from contextlib import closing

import pytest

import database
from classifier import CAMPAIGN


def test_snapshot_and_pending_uniqueness(config, publication):
    with database.run_lock(config.database_path):
        with closing(database.open_database(config.database_path)) as db:
            assert database.save_scan(
                db, [publication], notify_first=False, classify_initial=lambda _: CAMPAIGN,
            ) == (True, 1)
            assert database.save_scan(
                db, [publication], notify_first=True, classify_initial=lambda _: CAMPAIGN,
            ) == (False, 0)
            rows = database.pending(db, "baseline")
            assert rows[0]["published_at"] == "2026-10-29"
            assert rows[0]["is_campaign"] == 1
            assert rows[0]["attempts"] == 0
            assert rows[0]["detected_at"]
            assert rows[0]["sent_at"] is None


def test_only_one_instance_per_database(config):
    with database.run_lock(config.database_path):
        with pytest.raises(database.AlreadyRunning):
            with database.run_lock(config.database_path):
                pytest.fail("Второй экземпляр захватил блокировку")
    with database.run_lock(config.database_path):
        pass
