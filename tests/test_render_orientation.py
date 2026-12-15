import importlib.util
import json
import subprocess
import unittest
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).parents[1] / "helpers" / "render.py"
SPEC = importlib.util.spec_from_file_location("video_use_render", MODULE_PATH)
assert SPEC and SPEC.loader
render = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(render)


class PortraitDetectionTests(unittest.TestCase):
    def _is_portrait(self, stream: dict) -> bool:
        result = subprocess.CompletedProcess(
            [], 0, stdout=json.dumps({"streams": [stream]}), stderr=""
        )
        with patch.object(render.subprocess, "run", return_value=result) as run:
            portrait = render.is_portrait_source(Path("source.mp4"))
        cmd = run.call_args_list[0].args[0]
        show_entries = cmd[cmd.index("-show_entries") + 1]
        # `stream_side_data_list` is the section name ffprobe 4.4 knows; the
        # shorter `stream_side_data` spelling only exists in newer builds and
        # makes 4.4 reject the whole -show_entries value (issue #232).
        self.assertEqual("stream=width,height:stream_side_data_list", show_entries)
        self.assertNotIn("stream_tags=rotate", show_entries)
        return portrait

    def test_native_portrait_dimensions(self):
        self.assertTrue(self._is_portrait({"width": 1080, "height": 1920}))

    def test_native_landscape_dimensions(self):
        self.assertFalse(self._is_portrait({"width": 1920, "height": 1080}))

    def test_side_data_rotation_turns_coded_landscape_into_portrait(self):
        stream = {
            "width": 1920,
            "height": 1080,
            "side_data_list": [{"rotation": -90}],
        }
        self.assertTrue(self._is_portrait(stream))

    def test_plain_rotation_tag_without_side_data_is_ignored(self):
        stream = {"width": 1920, "height": 1080, "tags": {"rotate": "270"}}
        self.assertFalse(self._is_portrait(stream))

    def test_rotation_can_turn_coded_portrait_into_landscape(self):
        stream = {
            "width": 1080,
            "height": 1920,
            "side_data_list": [{"rotation": 90}],
        }
        self.assertFalse(self._is_portrait(stream))

    def test_invalid_probe_output_falls_back_to_landscape(self):
        result = subprocess.CompletedProcess([], 0, stdout="not json", stderr="")
        with patch.object(render.subprocess, "run", return_value=result):
            self.assertFalse(render.is_portrait_source(Path("source.mp4")))

    def test_rejected_side_data_section_retries_without_it(self):
        # ffprobe 4.4 rejects an unknown -show_entries section before it reads
        # the file, so the probe has to retry without side data instead of
        # reporting landscape for every source.
        rejection = subprocess.CalledProcessError(
            1, "ffprobe", stderr="No match for section 'stream_side_data'"
        )
        portrait_probe = subprocess.CompletedProcess(
            [],
            0,
            stdout=json.dumps({"streams": [{"width": 1080, "height": 1920}]}),
            stderr="",
        )
        with patch.object(
            render.subprocess, "run", side_effect=[rejection, portrait_probe]
        ) as run:
            self.assertTrue(render.is_portrait_source(Path("source.mp4")))
        retry_cmd = run.call_args_list[1].args[0]
        self.assertEqual(
            "stream=width,height", retry_cmd[retry_cmd.index("-show_entries") + 1]
        )

    def test_fallback_probe_warns_about_missing_rotation(self):
        rejection = subprocess.CalledProcessError(1, "ffprobe", stderr="No match")
        probe = subprocess.CompletedProcess(
            [], 0,
            stdout=json.dumps({"streams": [{"width": 1080, "height": 1920}]}),
            stderr="",
        )
        with patch.object(render.subprocess, "run", side_effect=[rejection, probe]):
            with patch("builtins.print") as warn:
                self.assertTrue(render.is_portrait_source(Path("source.mp4")))
        self.assertTrue(
            any("warning" in str(c) for c in warn.call_args_list),
            "the degraded orientation check should print a warning",
        )

    def test_probe_failing_twice_falls_back_to_landscape(self):
        rejection = subprocess.CalledProcessError(1, "ffprobe", stderr="boom")
        with patch.object(render.subprocess, "run", side_effect=rejection) as run:
            self.assertFalse(render.is_portrait_source(Path("source.mp4")))
        self.assertEqual(2, run.call_count)


if __name__ == "__main__":
    unittest.main()
