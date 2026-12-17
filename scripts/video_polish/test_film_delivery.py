"""Exercise both output variants without the race data or an FFmpeg process."""
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np

import film_delivery as film
from film38 import sequence


class DeliveryTest(unittest.TestCase):
    def test_shared_clock_and_inset(self):
        self.assertEqual((film.RATE, film.HOLD, film.INTRO), (sequence.RATE, sequence.HOLD, sequence.INTRO))
        self.assertEqual(film.INSET_XYWH, [1336, 808, 560, 248])

    def test_inset_range_excludes_waiting_poses(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / '0036.png').touch()
            film.check_images(folder, 36, 37)
            with self.assertRaises(ValueError):
                film.check_images(folder, 36, 38)
            (folder / '0035.png').touch()
            with self.assertRaises(ValueError):
                film.check_images(folder, 36, 37)

    def test_verify_both_movies_before_replacement(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            names = ['race.mp4', 'race-clean.mp4']
            for name in names:
                (root / name).write_bytes(b'approved')

            def decode(path, pts, ref, frame_count, launch, last_source):
                self.assertEqual((pts, frame_count, launch, last_source), ([0, 5], 10, 5, 0))
                if ref == 'clean':
                    raise ValueError('Wrong clean film')
                return {}, None

            with patch.object(film, 'streams', return_value=['inset', 'clean']), \
                    patch.object(film, 'verify_stream', side_effect=decode):
                with self.assertRaisesRegex(ValueError, 'Wrong clean film'):
                    film.finish_movies(root, 'race', [0, 5], None, object(), frame_count=10,
                                       launch=5, last_source=0, page='player', metadata={})
            for name in names:
                self.assertEqual((root / name).read_bytes(), b'approved')
            self.assertFalse((root / 'playback.json').exists())

    def test_verify_only_preserves_variant_order_and_player(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / 'index.html'
            page.write_text('player', encoding='utf8')
            poster = np.zeros((2, 2, 3), dtype=np.uint8)
            metadata = dict(chapters={'発走': 5})

            def decode(path, pts, ref, *clock):
                return {'variant': ref}, poster

            def verify(expected):
                film.finish_movies(root, 'race', [0, 5], None, None, frame_count=10,
                                   launch=5, last_source=0, page=expected, metadata=metadata)

            with patch.object(film, 'streams', return_value=['inset', 'clean']), \
                    patch.object(film, 'verify_stream', side_effect=decode):
                verify('player')
                with self.assertRaisesRegex(ValueError, 'Different player'):
                    verify('new page')
            self.assertEqual(page.read_text(encoding='utf8'), 'player')
            self.assertFalse((root / 'poster.jpg').exists())
            self.assertEqual(json.loads((root / 'playback.json').read_bytes()), {
                'race.mp4': dict(variant='inset', **metadata),
                'race-clean.mp4': dict(variant='clean', **metadata),
            })
