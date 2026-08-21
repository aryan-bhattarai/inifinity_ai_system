import os
import tempfile
import unittest

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from app.memory import CheckpointManager


class TestMemorySaverCheckpointManager(unittest.TestCase):
    """Test suite for CheckpointManager using in-memory MemorySaver backend."""

    def setUp(self) -> None:
        self.manager = CheckpointManager(checkpointer=MemorySaver())

    def test_get_checkpointer_returns_base_saver(self) -> None:
        checkpointer = self.manager.getCheckpointer()
        self.assertIsInstance(checkpointer, BaseCheckpointSaver)
        self.assertIsInstance(checkpointer, MemorySaver)

    def test_get_state_non_existent_thread_returns_none(self) -> None:
        state = self.manager.getState("non-existent-thread-id")
        self.assertIsNone(state)

    def test_list_checkpoints_empty_thread_returns_empty_list(self) -> None:
        checkpoints = self.manager.listCheckpoints("non-existent-thread-id")
        self.assertEqual(checkpoints, [])

    def test_put_and_retrieve_checkpoint_state(self) -> None:
        checkpointer = self.manager.getCheckpointer()
        config = {
            "configurable": {
                "thread_id": "thread-101",
                "checkpoint_ns": "",
            }
        }
        checkpoint_data = {
            "v": 1,
            "id": "chk-001",
            "ts": "2026-07-22T15:00:00Z",
            "channel_values": {"messages": ["Hello", "Hi there!"]},
            "channel_versions": {"messages": 1},
            "versions_seen": {},
        }
        metadata = {"source": "loop", "step": 1}

        # Put checkpoint with new_versions matching channel_versions
        saved_config = checkpointer.put(
            config, checkpoint_data, metadata, new_versions={"messages": 1}
        )
        self.assertIsNotNone(saved_config)

        # Retrieve via CheckpointManager
        state_tuple = self.manager.getState("thread-101")
        self.assertIsNotNone(state_tuple)
        self.assertEqual(
            state_tuple.checkpoint["channel_values"]["messages"],
            ["Hello", "Hi there!"],
        )

        # List checkpoints via CheckpointManager
        history = self.manager.listCheckpoints("thread-101")
        self.assertEqual(len(history), 1)


class TestSqliteCheckpointManager(unittest.TestCase):
    """Test suite for CheckpointManager using persistent SqliteSaver backend."""

    def setUp(self) -> None:
        # Create a temporary database file for file persistence tests
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_checkpoint.db")

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_sqlite_in_memory_backend(self) -> None:
        with SqliteSaver.from_conn_string(":memory:") as saver:
            manager = CheckpointManager(checkpointer=saver)
            self.assertIsInstance(manager.getCheckpointer(), SqliteSaver)

            config = {
                "configurable": {
                    "thread_id": "mem-thread",
                    "checkpoint_ns": "",
                }
            }
            checkpoint_data = {
                "v": 1,
                "id": "chk-mem-1",
                "ts": "2026-07-22T15:00:00Z",
                "channel_values": {"messages": ["Query 1"]},
                "channel_versions": {"messages": 1},
                "versions_seen": {},
            }
            saver.put(
                config, checkpoint_data, metadata={}, new_versions={"messages": 1}
            )

            state = manager.getState("mem-thread")
            self.assertIsNotNone(state)
            self.assertEqual(
                state.checkpoint["channel_values"]["messages"], ["Query 1"]
            )

    def test_sqlite_file_persistence_across_reconnect(self) -> None:
        thread_id = "persistent-thread-99"

        # Step 1: Initialize manager #1 with SQLite DB file and save state
        with SqliteSaver.from_conn_string(self.db_path) as saver1:
            manager1 = CheckpointManager(checkpointer=saver1)
            config = {
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": "",
                }
            }
            checkpoint_data = {
                "v": 1,
                "id": "chk-persisted-01",
                "ts": "2026-07-22T15:05:00Z",
                "channel_values": {
                    "messages": [
                        "User: What is Q3 sales?",
                        "Agent: Q3 sales were $4.2M.",
                    ]
                },
                "channel_versions": {"messages": 1},
                "versions_seen": {},
            }
            saver1.put(
                config,
                checkpoint_data,
                metadata={"step": 1},
                new_versions={"messages": 1},
            )

        # Step 2: Connection 1 is closed. Re-open DB file with a brand NEW manager #2 instance
        with SqliteSaver.from_conn_string(self.db_path) as saver2:
            manager2 = CheckpointManager(checkpointer=saver2)

            # Retrieve state from disk using manager2
            state = manager2.getState(thread_id)
            self.assertIsNotNone(state)
            self.assertEqual(
                state.checkpoint["channel_values"]["messages"],
                [
                    "User: What is Q3 sales?",
                    "Agent: Q3 sales were $4.2M.",
                ],
            )

            # Retrieve checkpoint trajectory history using manager2
            history = manager2.listCheckpoints(thread_id)
            self.assertEqual(len(history), 1)


if __name__ == "__main__":
    unittest.main()
