import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, MagicMock, patch

with patch.object(sys, "argv", ["geoview"]):
    from geoview.src import agent_chat as chat
    from geoview.src.agent_setup import check_agent_directory


class AgentIntegrationTests(TestCase):
    def test_only_public_graph_is_accepted(self):
        with TemporaryDirectory() as root:
            config = Path(root) / "langgraph.json"
            config.write_text('{"graphs":{"GeoAgent":"app:graph"}}', encoding="utf-8")
            check_agent_directory(config.parent)
            config.write_text('{"graphs":{"Other":"app:graph"}}', encoding="utf-8")
            with self.assertRaises(RuntimeError):
                check_agent_directory(config.parent)

    def test_active_scenario_is_passed_separately_from_text(self):
        state = SimpleNamespace(loadedModelPath="scenario/model.DATA")
        snapshot = {"grid_dimensions": [10, 10, 3]}
        with patch.object(chat, "state", state), patch.object(
            chat, "_structured_model_snapshot", return_value=snapshot
        ):
            data = chat._graph_input("Check grid")
        self.assertEqual(data["messages"], [{"role": "user", "content": "Check grid"}])
        self.assertEqual(data["runtime_context"], {
            "trusted_inputs": {"deck_path": state.loadedModelPath},
            "model_snapshot": snapshot,
        })


class ChatTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.state = MagicMock(
            chat_input="", chat_messages=[], scenario_id="base",
            chat_busy=False, chat_retry=False, chat_stopping=False, chat_recovering=False,
            pending_approval=None, editingModel=False,
            loading=False, simulating=False, optimizing=False,
        )
        self.client = SimpleNamespace(
            threads=AsyncMock(), runs=AsyncMock(),
        )
        self.client.threads.create.return_value = {"thread_id": "new"}
        root = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.multiple(
            chat, state=self.state, server=MagicMock(), _thread_id=None,
            AGENT_RESULT_DIR=Path(root), get_client=lambda **_: self.client,
            _graph_input=lambda text: {"messages": [{"role": "user", "content": text}]},
            _save_chat=lambda: None,
        ))

    async def test_gateway_failure_and_manual_retry(self):
        attempts = []

        async def stream(*args, **kwargs):
            attempts.append(kwargs["input"]["messages"])
            yield SimpleNamespace(event="metadata", data={"run_id": "run"})
            yield SimpleNamespace(event="custom", data={"type": "model_wait"})
            self.assertEqual(self.state.chat_status, chat.TEXT["waiting_model"])
            if len(attempts) == 1:
                yield SimpleNamespace(event="error", data={"message": "Error code: 504"})
            else:
                msg = {"type": "ai", "content": "OK"}
                yield SimpleNamespace(event="updates", data={"agent": {"messages": [msg]}})

        self.client.runs.stream = stream
        await chat._send("question")
        chat.server.force_state_push.assert_called_once_with("chat_input")
        self.assertFalse(self.state.chat_busy or self.state.chat_recovering)
        self.assertTrue(self.state.chat_retry)
        self.assertIn("504", self.state.chat_messages[-1]["text"])
        await chat._send(retry=True)
        self.assertEqual(attempts, [[{"role": "user", "content": "question"}]] * 2)
        chat.server.force_state_push.assert_called_once_with("chat_input")
        self.assertEqual([m["role"] for m in self.state.chat_messages], ["user", "system", "assistant"])
        self.assertFalse(self.state.chat_retry)

    async def test_old_stream_cannot_unlock_a_new_request(self):
        async def stream(*args, **kwargs):
            yield SimpleNamespace(event="metadata", data={"run_id": "old"})
            chat._thread_id = None
            self.state.chat_status = "new request"
            yield SimpleNamespace(event="error", data={"message": "504"})

        self.client.runs.stream = stream
        await chat._send("question")
        self.assertTrue(self.state.chat_busy)
        self.assertEqual(len(self.state.chat_messages), 1)

    async def test_disconnected_run_is_fenced_before_retry(self):
        chat._thread_id = "chat"
        self.state.chat_recovering = self.state.chat_busy = self.state.chat_retry = True
        self.state.chat_run_id = "run"
        self.client.runs.get.side_effect = ConnectionError()
        await chat._recover_run()
        self.assertFalse(self.state.chat_busy)
        self.assertIsNone(chat._thread_id)
        self.client.runs.stream.assert_not_called()

    def test_unfinished_tool_call_is_not_replayed(self):
        self.state.chat_messages = [
            {"role": "user", "text": "first"},
            {"role": "assistant", "text": "answer"},
            {"role": "user", "text": "cancelled"},
            {"role": "assistant", "text": "partial"},
        ]
        chat._exclude_unfinished_turn()
        history = chat._completed_history(self.state.chat_messages)
        self.assertEqual([msg["content"] for msg in history], ["first", "answer"])

    def test_replay_is_scoped_to_selected_scenario(self):
        chat._append_message("user", "base")
        chat._append_message("assistant", "base answer")
        self.state.scenario_id = "variant"
        chat._append_message("user", "variant")
        chat._append_message("assistant", "variant answer")
        history = chat._completed_history(self.state.chat_messages)
        self.assertEqual([m["content"] for m in history], ["variant", "variant answer"])

    def test_only_current_thread_can_request_simulation(self):
        chat._thread_id = "active"
        self.state.loadedModelPath = "example.DATA"
        with patch.dict(chat.FIELD, model=object()), patch.object(chat, "ctrl") as ctrl:
            command = {"status": "ok", "type": "run_simulation"}
            self.assertIsNone(chat.apply_result(command))
            self.assertIsNone(chat.apply_result(dict(command, thread_id="previous")))
            self.assertIs(chat.apply_result(dict(command, thread_id="active")), ctrl.simulate_async)
