"""Portable clock and revision tests. No venue files, DB, renderer or media needed."""
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import make_film
from film38.encode import player
from film38.sequence import markers, schedule
from make_film import FROZEN, freeze, parse, proof_poses
from racefilm.clock import INTRO, GATE, START, RUNOUT, sources


class FilmTest(unittest.TestCase):
    def test_composition_capacity_keeps_selected_poses(self):
        job = dict(race_id='test', variant='A', course_key='test')
        plan = dict(goal=100, race=dict(surface='芝'))
        ticket = dict(shots=[], frame_count=300)
        for available, count in ((False, '2'), (True, '8')):
            with TemporaryDirectory() as tmp, \
                    patch.object(make_film, 'has_headroom', return_value=available), \
                    patch.object(make_film, 'read', side_effect=[job, plan, ticket]), \
                    patch.object(make_film, 'proof_poses', return_value=[1, 3]), \
                    patch.object(make_film, 'verify_contact_sheet'), \
                    patch.object(make_film.subprocess, 'run') as invoke:
                args = parse(['test', 'A', '--out', str(Path(tmp) / 'trial'), '--until', 'preview'])
                make_film.run(args)
                [cmd] = [call.args[0] for call in invoke.call_args_list if '--workers' in call.args[0]]
                self.assertEqual(cmd[-5:], ['--workers', count, '--indices', '1', '3'])

    def test_odd_and_even_crossings_and_extended_data(self):
        for goal in range(4230,4240):
            rows=[{'i':i,'src':j} for i,j in enumerate(sources(goal))]
            plan=dict(speed=1, fps=60, start=0, goal=goal, end=goal+245)
            pts, crossing=schedule(plan,rows)
            self.assertEqual(pts[INTRO:INTRO+2],[300,305])
            self.assertEqual(pts[INTRO+GATE:INTRO+GATE+3],[480,487,490])
            self.assertEqual(crossing,START+(goal+1)//2)
            self.assertEqual(pts[-1]+5,crossing+RUNOUT)
            self.assertIn(len(rows)-1,proof_poses(dict(shots=[],pose_count=len(rows)),goal))
            self.assertTrue(all(i<j for i,j in zip(pts,pts[1:])))

    def test_distance_and_direction(self):
        for length in (1200,3200):
            goal=length*4
            rows=[dict(i=i,src=j,field=[dict(at=max(0,j/4))]) for i,j in enumerate(sources(goal))]
            p=dict(speed=1,fps=60,start=0,goal=goal,end=goal+240,race=dict(distance=length))
            pts,crossing=schedule(p,rows)
            chapters=markers(p,rows,pts)
            self.assertEqual(chapters['決勝線'],crossing)
            self.assertEqual('残り1,400m' in chapters,length>1400)
            self.assertEqual(len(set(chapters.values())),len(chapters))
            card=dict(race='試走',race_id='2026101000000011',date='20261010',venue='東京',
                      surface='芝',metres=length,cards=[1,2,3],weather='晴',going='良')
            html=player(chapters,'video-A',card,'A&B',True)
            self.assertIn(f'芝 {length:,}m（左回り）',html)
            self.assertIn('A&amp;B',html)
            self.assertNotIn('チャンピオンズカップ',html)

    def test_revision_preserves_frozen_source_not_movie(self):
        with TemporaryDirectory() as temp:
            root=Path(temp)
            src=root/'original'
            dest=root/'next'
            for name in FROZEN:
                (src/name).parent.mkdir(parents=True,exist_ok=True)
                (src/name).write_bytes(b'{}')
            (src/'approved.mp4').write_bytes(b'original')
            job=dict(race_id='example',variant='A')
            (src/'job.json').write_text(json.dumps(job))
            ticket=dict(job,sources={n:sha256((src/n).read_bytes()).hexdigest() for n in FROZEN})
            (src/'direction.json').write_text(json.dumps(ticket))
            freeze(src,dest)
            self.assertFalse((dest/'approved.mp4').exists())
            self.assertEqual((dest/'work/web.json').read_bytes(),b'{}')
            (src/'work/web.json').write_bytes(b'[]')
            with self.assertRaises(ValueError):
                freeze(src,root/'wrong')

    def test_same_command(self):
        a=parse(['マイルCS','モデル予想'])
        self.assertEqual(a.until,'full')
        b=parse(['--revise','test','--zoom','決勝線','1.08','--until','plan'])
        self.assertEqual(b.zoom,[['決勝線','1.08']])
