import tempfile
import unittest
from pathlib import Path

from play26 import online_box_score_names
from prepare26 import BOX_SCORE_HOOK


class BoxScoreSettingTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.library = self.root / 'libs' / 'libSceNet.prx'
        self.library.parent.mkdir()
        self.library.write_bytes(BOX_SCORE_HOOK)

    def test_prepared_setting_and_play_override(self):
        for prepared, override, expected in (
            (True, None, True),
            (False, None, False),
            (True, False, False),
            (False, True, True),
        ):
            with self.subTest(prepared=prepared, override=override):
                self.assertIs(online_box_score_names(self.root, {'box_score_names': prepared}, override), expected)

    def test_legacy_install_needs_explicit_opt_in_and_hook(self):
        self.assertFalse(online_box_score_names(self.root, {}, None))
        self.assertTrue(online_box_score_names(self.root, {}, True))
        self.library.write_bytes(b'legacy runtime')
        self.assertFalse(online_box_score_names(self.root, {}, None))
        with self.assertRaisesRegex(ValueError, 'does not support'):
            online_box_score_names(self.root, {}, True)
