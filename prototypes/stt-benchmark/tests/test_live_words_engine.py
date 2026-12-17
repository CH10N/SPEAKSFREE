import unittest
from unittest import mock

from src import live_app


class LiveWordsEngineChoiceTests(unittest.TestCase):
    def test_none_uses_main_model(self):
        self.assertIsNone(
            live_app.resolve_live_words_engine("none", "whisper-large-v3-turbo-q5", True)
        )

    def test_auto_only_next_to_a_large_warm_whisper(self):
        with mock.patch(
            "src.engines.whisper_server_engine.server_binary_for"
        ) as binary, mock.patch.object(live_app, "project_path") as model:
            binary.return_value.is_file.return_value = True
            model.return_value.is_file.return_value = True
            self.assertEqual(
                live_app.resolve_live_words_engine("auto", "whisper-large-v3-turbo-q5", True),
                "whisper-small-q5",
            )
            self.assertIsNone(
                live_app.resolve_live_words_engine("auto", "whisper-small-q5", True)
            )
            self.assertIsNone(
                live_app.resolve_live_words_engine("auto", "whisper-large-v3-turbo-q5", False)
            )

    def test_auto_falls_back_when_files_are_missing(self):
        with mock.patch(
            "src.engines.whisper_server_engine.server_binary_for"
        ) as binary:
            binary.return_value.is_file.return_value = False
            self.assertIsNone(
                live_app.resolve_live_words_engine("auto", "whisper-large-v3-turbo-q5", True)
            )


if __name__ == "__main__":
    unittest.main()
