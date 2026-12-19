"""Checking the cost of forgetting thousands of Drive records without wall-clock limits."""

from skyfold import drive_engine


def test_forgetting_unrelated_leaves_uses_work_proportional_to_removed_rows(tmp_path):
    state = drive_engine.DriveState(tmp_path / "drive.db")
    paths = [f"Garden/item-{n}.txt" for n in range(80)]
    retained = [f"Bed/plan-{n}.txt" for n in range(500)] + ["Garden/item-1.txt0"]
    for path in paths + retained + ["Garden/item-1.txt/old"]:
        state.put(drive_engine.Base(path, False, "e", 1, 1.0, 1, False))

    # A callback every 1,000 SQLite instructions counts work independently of disk and CPU speed.
    steps = []
    state._db.set_progress_handler(lambda: (steps.append(1), 0)[1], 1000)
    try:
        state.drop_many(paths)
    finally:
        state._db.set_progress_handler(None, 0)
    assert len(steps) < 40  # 40,000 instructions leave ample room for indexed lookups
    assert set(state.all()) == set(retained)


def test_many_read_only_share_changes_are_forgotten_in_one_indexed_batch(tmp_path):
    from tests.test_drive import FakeDrive

    state = drive_engine.DriveState(tmp_path / "drive.db")
    sync = drive_engine.DriveSyncer(state, FakeDrive(), tmp_path / "Drive", 5)
    cloud = {"Team": drive_engine.DriveItem("Team", "SHARED_FOLDER::z::s", "s", "z", "e", True)}
    gone = [f"Team/f{i}" for i in range(100)] + ["Team/Plans"]
    retained = [f"Team/Plans0/f{i}" for i in range(500)]
    with state.transaction():
        for path in gone + retained + ["Team/Plans/sub/f.txt"]:
            state.put(drive_engine.Base(path, path == "Team/Plans", "e", 1, 1.0, 1, False))
    base = state.all()
    result = drive_engine.DriveResult(full=True)
    sql, steps = [], []
    state._db.set_trace_callback(sql.append)
    state._db.set_progress_handler(lambda: (steps.append(1), 0)[1], 1000)
    try:
        sync._keep_shared_on_pc(cloud, base, [], [], gone, result)
    finally:
        state._db.set_progress_handler(None, 0)
        state._db.set_trace_callback(None)
    assert result.followup and not gone and set(base) == set(retained) == set(state.all())
    assert sql.count("COMMIT") == 1 and len(steps) < 40


def test_temporary_drive_records_disappear_after_use(tmp_path):
    state = drive_engine.DriveState(tmp_path / "drive.db")
    for i in range(50):
        key = f"tmp:part-{i}"
        state.set_meta(key, "1")
        state.set_meta(key, None)
    assert state._db.execute("SELECT COUNT(*) FROM drive_meta").fetchone() == (0,)
