"""Tests for atomic JSON file I/O with file locking."""
import pytest
import json
import os
import threading
import tempfile

from utils.filelock import atomic_json_read, atomic_json_write, locked_json_update


@pytest.fixture
def tmp_json(tmp_path):
    """Return a path to a temporary JSON file (does not exist yet)."""
    return str(tmp_path / "test_data.json")


class TestAtomicJsonWrite:
    def test_atomic_write_creates_file(self, tmp_json):
        """Write to non-existent path, verify content."""
        data = {"key": "value", "count": 42}
        atomic_json_write(tmp_json, data)

        assert os.path.exists(tmp_json)
        with open(tmp_json) as f:
            result = json.load(f)
        assert result == data

    def test_atomic_write_creates_backup(self, tmp_json):
        """Write twice, verify .bak exists with first content."""
        first_data = {"version": 1}
        second_data = {"version": 2}

        atomic_json_write(tmp_json, first_data)
        atomic_json_write(tmp_json, second_data)

        bak_path = tmp_json + ".bak"
        assert os.path.exists(bak_path)

        with open(bak_path) as f:
            bak_content = json.load(f)
        assert bak_content == first_data

        with open(tmp_json) as f:
            current_content = json.load(f)
        assert current_content == second_data


class TestAtomicJsonRead:
    def test_atomic_read_missing_file(self, tmp_json):
        """Returns default on missing file."""
        result = atomic_json_read(tmp_json)
        assert result == []

        result = atomic_json_read(tmp_json, default={"empty": True})
        assert result == {"empty": True}

    def test_atomic_read_corrupt_file(self, tmp_json):
        """Returns default on invalid JSON."""
        with open(tmp_json, "w") as f:
            f.write("{invalid json content!!!}")

        result = atomic_json_read(tmp_json)
        assert result == []

        result = atomic_json_read(tmp_json, default=[1, 2, 3])
        assert result == [1, 2, 3]


class TestLockedJsonUpdate:
    def test_locked_update_basic(self, tmp_json):
        """Read-modify-write works."""
        atomic_json_write(tmp_json, [1, 2, 3])

        def append_four(data):
            data.append(4)
            return data

        result = locked_json_update(tmp_json, append_four)
        assert result == [1, 2, 3, 4]

        with open(tmp_json) as f:
            on_disk = json.load(f)
        assert on_disk == [1, 2, 3, 4]

    def test_locked_update_missing_file(self, tmp_json):
        """Creates file if missing."""
        def init_data(data):
            data.append("first")
            return data

        result = locked_json_update(tmp_json, init_data)
        assert result == ["first"]
        assert os.path.exists(tmp_json)

        with open(tmp_json) as f:
            on_disk = json.load(f)
        assert on_disk == ["first"]

    def test_concurrent_locked_updates(self, tmp_json):
        """10 threads each incrementing a counter in JSON, final value correct."""
        # Initialize with counter
        atomic_json_write(tmp_json, {"counter": 0})

        num_threads = 10
        increments_per_thread = 50
        errors = []

        def increment_worker():
            try:
                for _ in range(increments_per_thread):
                    def inc(data):
                        data["counter"] += 1
                        return data
                    locked_json_update(tmp_json, inc)
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=increment_worker) for _ in range(num_threads)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        assert not errors, f"Thread errors: {errors}"

        with open(tmp_json) as f:
            final = json.load(f)
        assert final["counter"] == num_threads * increments_per_thread

    def test_backup_recovery(self, tmp_json):
        """Corrupt main file, verify .bak exists from previous good write."""
        good_data = {"status": "ok", "trades": [1, 2, 3]}
        atomic_json_write(tmp_json, good_data)

        # Write again so .bak gets the good data
        new_data = {"status": "updated"}
        atomic_json_write(tmp_json, new_data)

        # Now corrupt the main file
        with open(tmp_json, "w") as f:
            f.write("CORRUPTED!!!")

        # Reading should return default
        result = atomic_json_read(tmp_json)
        assert result == []

        # But .bak should have the previous good data
        bak_path = tmp_json + ".bak"
        assert os.path.exists(bak_path)
        with open(bak_path) as f:
            bak_data = json.load(f)
        assert bak_data == good_data

    def test_atomic_write_preserves_on_crash(self, tmp_json):
        """If .tmp write fails, original file unchanged."""
        original = {"preserved": True}
        atomic_json_write(tmp_json, original)

        # Attempt to write non-serializable data (should raise TypeError)
        class NotSerializable:
            pass

        with pytest.raises(TypeError):
            atomic_json_write(tmp_json, {"bad": NotSerializable()})

        # Original file should be unchanged
        with open(tmp_json) as f:
            result = json.load(f)
        assert result == original

        # .tmp should not exist (cleaned up)
        assert not os.path.exists(tmp_json + ".tmp")
