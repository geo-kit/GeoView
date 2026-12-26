from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from geoview.src.scenarios import InvalidInclude, current, edited_bytes, fork, inspect_inputs, variants


class ScenarioTests(TestCase):
    def setUp(self):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.deck = self.root / "model.DATA"
        self.deck.write_text("-- INCLUDE 'missing' /\nINCLUDE\n 'data/start.inc' / -- inputs\n")
        (self.root / "data").mkdir()
        (self.root / "data/start.inc").write_text("include 'schedule.inc' /\n")
        self.schedule = self.root / "schedule.inc"
        self.schedule.write_text("END\n")

    def test_nested_schedule_is_isolated_and_archived(self):
        inputs = inspect_inputs(self.deck)
        replacement = self.root / "new.inc"
        replacement.write_text("TSTEP\n 30 /\nEND\n")
        child = inspect_inputs(fork(inputs, self.root / "cases", "schedule.inc", replacement))
        self.assertNotEqual(child.digest, inputs.digest)
        self.assertEqual(inspect_inputs(self.deck).digest, inputs.digest)
        child.archive(self.root / "case.zip")
        with ZipFile(self.root / "case.zip") as archive:
            self.assertCountEqual(archive.namelist(), ["model.DATA", "data/start.inc", "schedule.inc"])
            self.assertEqual(archive.read("schedule.inc"), replacement.read_bytes())

    def test_external_or_incomplete_replacement_is_not_published(self):
        inputs = inspect_inputs(self.deck)
        replacement = self.root / "new.inc"
        cases = self.root / "cases"
        for ref in ("../schedule.inc", "missing.inc"):
            replacement.write_text(f"INCLUDE '{ref}' /\n")
            with self.assertRaises((ValueError, FileNotFoundError)):
                fork(inputs, cases, "schedule.inc", replacement)
            self.assertEqual(list(cases.iterdir()), [])

    def test_copy_then_edit_keeps_source_and_nested_paths(self):
        cases = self.root / "cases"
        original = inspect_inputs(self.deck)
        copy = inspect_inputs(fork(original, cases))
        self.assertEqual(copy.digest, original.digest)
        self.assertNotEqual(copy.deck, original.deck)
        content = edited_bytes(copy.files["schedule.inc"], "TSTEP\n20 /\nEND\n")
        edited = inspect_inputs(fork(copy, cases, "schedule.inc", content))
        self.assertNotEqual(edited.digest, copy.digest)
        self.assertEqual(edited.files["schedule.inc"].read_bytes(), content)
        self.assertEqual(inspect_inputs(self.deck).digest, original.digest)
        self.assertEqual(inspect_inputs(copy.deck).digest, copy.digest)

    def test_editor_preserves_line_endings_and_ignores_unchanged_text(self):
        self.schedule.write_bytes(b"\xef\xbb\xbfTSTEP\r\n30 /\r\nEND\r\n")
        self.assertIsNone(edited_bytes(self.schedule, "TSTEP\n30 /\nEND\n"))
        self.assertEqual(edited_bytes(self.schedule, "TSTEP\n20 /\nEND\n"),
                         b"\xef\xbb\xbfTSTEP\r\n20 /\r\nEND\r\n")
        for bad in ("", "  ", "A\0B"):
            with self.assertRaises(ValueError):
                edited_bytes(self.schedule, bad)

    def test_well_export_cannot_replace_an_include(self):
        inputs = inspect_inputs(self.deck)
        export = self.root / "well.txt"
        export.write_text(" time_days   WOPR\n  30.0  132.17\n 60.0  133.70\n")
        cases = self.root / "cases"
        with self.assertRaisesRegex(InvalidInclude, "schedule.inc"):
            fork(inputs, cases, "schedule.inc", export)
        self.assertFalse(list(cases.iterdir()))
        self.assertEqual(inspect_inputs(self.deck).digest, inputs.digest)

    def test_existing_invalid_scenario_is_rejected_on_open(self):
        self.schedule.write_text("time_days,WOPR\n30,132\n")
        with self.assertRaisesRegex(InvalidInclude, "schedule.inc"):
            inspect_inputs(self.deck)

    def test_old_chat_results_stay_with_base(self):
        chat = {"simulation": {"run_id": "old"}, "messages": ["hello"]}
        variants(chat)["other"] = {"parent": "base"}
        chat["active_scenario"] = "other"
        self.assertNotIn("simulation", current(chat))
        self.assertEqual(variants(chat)["base"]["simulation"]["run_id"], "old")
        self.assertEqual(chat["messages"], ["hello"])

    def test_legacy_exports_stay_with_base_even_if_child_was_selected(self):
        chat = dict(thread_id="latest", threads=["old", "latest"],
                    scenarios={"base": {}, "child": {}}, active_scenario="child")
        child = current(chat)
        self.assertNotIn("thread_id", child)
        self.assertNotIn("threads", child)
        child.update(thread_id="new", threads=["new"])
        chat["active_scenario"] = "base"
        self.assertEqual(current(chat), {"thread_id": "latest", "threads": ["old", "latest"]})
        self.assertEqual(variants(chat)["child"]["threads"], ["new"])

    def test_pending_approval_keeps_its_thread(self):
        chat = dict(thread_id="paused", approval={"thread_id": "paused"},
                    scenarios={"base": {}, "child": {}}, active_scenario="child")
        self.assertEqual(current(chat)["thread_id"], "paused")
        self.assertEqual(current(chat)["threads"], ["paused"])
        self.assertNotIn("paused", variants(chat)["base"]["threads"])
