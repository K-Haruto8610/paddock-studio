"""実競走、DB、学習ファイルを使わない v4 相互作用の機能検査。"""
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts/v4'))
import simulator as sm
import regime_card
import regime_trials

CODE = '2099123100000001'
K = 64
SEED = 42
WIDTHS = {c: dict(zip(sm.om.SEPS, (0., .1, .2, .5, 1.))) for c in (3, 4)}


class Policy:
    """同じ形の固定方策。発走前の能力とばらつきだけを渡す。"""
    sigma, nu = .28, 7

    def static(self, f):
        return f.past_first_rank.to_numpy() * .2

    def effects(self, jockeys, horses, k, rng, sample):
        return np.zeros((k, len(horses)))

    def dynamic(self, values):
        return -.2 * values['fig_mean'] - .1 * values['perf_rho']


def fixture(distance):
    race = pd.Series(dict(venue=1, surface=0, track=10, cls=2, date=CODE[:8], distance=distance), name=CODE)
    n = 6
    field = pd.DataFrame({c: np.zeros(n) for c in sm.STATIC})
    field['UMABAN'] = field['waku'] = np.arange(1, n + 1)
    field['horse'] = field['jockey'] = list('ABCDEF')
    field['field'] = n
    field['distance'] = field['previous_distance'] = distance
    field['n_obs'] = 3
    field['fig_pre_ctx'] = np.linspace(-.2, .2, n)
    field['b_fast'] = .03
    field['past_first_rank'] = np.linspace(.25, .75, n)
    field['past_lead_rate'] = .1
    field.attrs['race'] = race
    sim = sm.Sim.__new__(sm.Sim)
    sim.window, sim.seed, sim.substeps = 'pub', SEED, True
    sim.pol = {cls: Policy() for cls in sm.cc.CLASSES}
    sim.h, sim.noise, sim.m2_k = sm.UNCALIBRATED_H, 1., .1
    sim.rho_pool, sim.rho_scale = np.array([-.2, 0., .2]), 1.
    sim.pgm = pd.DataFrame(columns=['horse', 'seg_cat', 'date', 'csum', 'cnt'])
    sim.thr, sim.fig_clip = {'turf': -.25}, (-1., 1.)
    sim.overseas_first = pd.Series(dtype=str)
    sim.late_prior = pd.Series({CODE: 36.})
    sim.tmpl = {(1, 10, distance): dict(
        points=[('start', 0.), ('c3', 650.), ('f600+c4', distance - 590.), ('goal', distance)],
        seg=[(.002, 0., 1), (.005, 0., 1), (0., 0., 1)], races=101, share=1.)}
    pace = sm.PaceModel.__new__(sm.PaceModel)
    standard = sm.lead_marks(distance) / 17. + 1.1
    pace.norms = ({(1, 10, distance): standard}, {}, {}, {})
    pace.c = {0: dict(c0=0., c1=1., sd=.55)}
    pace.late = dict(d0=0., d1=.3, d2=.1, sd=.25)
    pace.a = {(0, j): 1. for j in range(10)}
    pace.s = {(0, j): .2 for j in range(10)}
    sim.pace = pace
    return sim, field
