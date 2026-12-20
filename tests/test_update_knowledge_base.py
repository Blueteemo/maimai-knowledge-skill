import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import update_knowledge_base as u


class SnapshotTests(unittest.TestCase):
    def setUp(self):
        self.song = {'title': 'Test', 'artist': 'Artist', 'category': '舞萌',
                     'version': '舞萌DX 2026', 'lev_bas': '4'}
        self.detail = {'source': 'divingfish', 'songId': '1', 'songTitle': 'Test',
                       'artist': 'Artist', 'sheetType': 'std', 'difficulty': 'basic',
                       'level': '4', 'internalLevelValue': 4.0, 'notes': {'tap': 10},
                       'noteDesigner': '-'}

    def build(self, details=None, aliases=None, issues=None):
        details = [self.detail] if details is None else details
        def fetch(url, timeout):
            if url == u.CN_MAIDATA_URL:
                return [self.song]
            if url == u.ALIAS_URL:
                if aliases is None:
                    raise RuntimeError('alias offline')
                return aliases
            if url == u.DIVING_FISH_MUSIC_URL:
                return [{}]
            raise AssertionError(url)
        with patch.object(u, 'fetch_json', side_effect=fetch), \
             patch.object(u, 'detail_rows_from_divingfish', return_value=details), \
             patch.object(u, 'fetch_text', return_value=''), \
             patch.object(u, 'load_annotations', return_value={}), \
             patch.object(u, 'load_old_rows', return_value=[{
                 'title': 'Test', 'artist': 'Artist', 'type': 'standard',
                 'difficulty': 'basic', 'aliases': ['Old alias'], 'chart_tags': ['交互'],
                 'ds': 4.0, 'id': 1} ]):
            return u.build_snapshot(1, issues=issues)

    def test_alias_failure_keeps_alias_and_chart_tags(self):
        songs, rows = self.build()
        self.assertIn('Old alias', songs[0]['aliases'])
        self.assertEqual(rows[0]['chart_tags'], ['交互'])
        u.validate_snapshot(songs, rows)

    def test_new_alias_merges_instead_of_replacing(self):
        songs, _ = self.build(aliases={'code': 0, 'content': [{'SongID': 1, 'Alias': ['New alias']}]})
        self.assertTrue({'Old alias', 'New alias'} <= set(songs[0]['aliases']))

    def test_conflicting_detail_does_not_restore_stale_ds(self):
        detail = dict(self.detail, internalLevelValue=5.0)
        _, rows = self.build([detail])
        self.assertIsNone(rows[0]['ds'])

    def test_wrong_artist_is_not_matched(self):
        detail = dict(self.detail, artist='Other artist')
        self.assertIsNone(u.choose_group(self.song, 'std', {'Test': [detail]}, [detail]))

    def test_tied_candidates_are_unresolved(self):
        other = dict(self.detail, songId='2')
        self.assertIsNone(u.choose_group(self.song, 'std', {'Test': [self.detail, other]}, []))

    def test_empty_cn_refuses_write(self):
        with patch.object(u, 'fetch_json', return_value=[]):
            with self.assertRaises(ValueError):
                u.build_snapshot(1)

    def test_rejects_missing_duplicate_chart_and_bad_ds(self):
        songs, rows = self.build()
        for invalid in ([], rows + rows, [dict(rows[0], ds=6.0)], [dict(rows[0], id=2)]):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    u.validate_snapshot(songs, invalid)

    def test_committed_snapshot_and_link_disambiguation(self):
        songs = json.loads(u.SONGS_FILE.read_text())
        rows = u.load_old_rows()
        u.validate_snapshot(songs, rows)
        self.assertEqual((len(songs), len(rows)), (1324, 5658))
        self.assertEqual({s['std_id'] for s in songs if s['title'] == 'Link'}, {131, 383})
        self.assertTrue(all(r['id'] is not None for r in rows))

    def test_ds_threshold_and_nonfinite_values(self):
        for n in range(7, 15):
            for tenth, suffix in ((5, ""), (6, "+"), (9, "+")):
                self.assertEqual(u.ds_label(f"{n}.{tenth}"), f"{n}{suffix}")
        for n in range(1, 7):
            self.assertEqual(u.ds_label(f"{n}.9"), str(n))
        self.assertEqual(u.ds_label(15.0), '15')
        for value in (None, 'bad', float('nan'), float('inf'), 0, 15.1, 12.599):
            self.assertIsNone(u.ds_label(value))

    def test_plus_boundary_requires_both_sources_to_agree(self):
        self.song['lev_bas'] = '13+'
        issues = []
        detail = dict(self.detail, level='13+', internalLevelValue=13.6)
        _, rows = self.build([detail], issues=issues)
        self.assertEqual(rows[0]['ds'], 13.6)
        self.assertFalse(issues)
        _, rows = self.build([dict(detail, level='13')], issues=issues)
        self.assertIsNone(rows[0]['ds'])
        self.assertEqual(issues[0]['reason'], 'display_level_mismatch')
        self.assertEqual(issues[0]['cn_level'], '13+')
        self.assertEqual(issues[0]['source_ds'], 13.6)

    def test_malformed_constant_can_be_reported(self):
        issues = []
        _, rows = self.build([dict(self.detail, internalLevelValue=float('nan'))], issues=issues)
        self.assertIsNone(rows[0]['ds'])
        self.assertEqual(issues[0]['reason'], 'invalid_constant')
        json.dumps(issues, allow_nan=False)

    def test_known_chart_identity_is_not_replaced(self):
        issues = []
        _, rows = self.build([dict(self.detail, songId='2')], issues=issues)
        self.assertEqual(rows[0]['id'], 1)
        self.assertIsNone(rows[0]['ds'])
        self.assertEqual(issues[0]['reason'], 'missing_detail')
        self.assertEqual(rows[0]['chart_tags'], ['交互'])

    def test_impossible_display_bands_rejected(self):
        for label in ('6+', '15+'):
            self.song['lev_bas'] = label
            songs, rows = self.build()
            with self.assertRaisesRegex(ValueError, '无效显示等级'):
                u.validate_snapshot(songs, rows)

    def test_offline_render_is_repeatable(self):
        songs = json.loads(u.SONGS_FILE.read_text())
        rows = u.load_old_rows()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with patch.object(u, 'SONGS_FILE', root / 'songs.json'), \
                 patch.object(u, 'LEVEL_INDEX', root / 'level_index.json'), \
                 patch.object(u, 'KB_DIR', root / 'knowledge_base'):
                u.write_snapshot(songs, rows)
                first = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
                u.write_snapshot(songs, rows)
                second = {str(p.relative_to(root)): p.read_bytes() for p in root.rglob('*') if p.is_file()}
                self.assertEqual(first, second)


if __name__ == '__main__':
    unittest.main()
