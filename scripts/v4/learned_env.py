"""移管研究用。#58 のモジュールを提出版から、DB 設定なし、CPU 限定で読む。"""
from importlib import import_module
import os
from pathlib import Path
import sys
from types import ModuleType

HERE = Path(__file__).resolve().parent
os.environ["CUDA_VISIBLE_DEVICES"] = "-1"
for key in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
    os.environ[key] = "1"
sys.path[:0] = [str(HERE), str(HERE.parent)]


class NoDatabase:
    @property
    def pymysql_kwargs(self):
        raise RuntimeError("移管研究で DB 接続はできません")


def _local(name, directory):
    module = import_module(name)
    if Path(module.__file__).resolve() != directory / f"{name}.py":
        raise RuntimeError(f"{name} の読み込み元が提出版と異なります")
    return module


def _load():
    # build_forecasts が import 時に要求する設定だけを与える。既読の外部設定を使わない。
    if "backend.config" in sys.modules or "build_forecasts" in sys.modules:
        raise RuntimeError("既存の DB 設定を共有できません。隔離プロセスを使用してください")
    config = ModuleType("backend.config")
    config.settings = NoDatabase()
    sys.modules["backend.config"] = config
    old = os.environ.get("KEIBA_SOURCE")
    os.environ["KEIBA_SOURCE"] = str(HERE.parent)
    try:
        simulator = _local("simulator", HERE)
        base = _local("recalibration_base", HERE)
        evaluator = _local("c_eval", HERE)
        for name in ("allowlist", "c_common", "policy_signal", "transitions", "obs_model",
                     "courses", "elevation", "crossings", "regime_card", "regime_replay", "regime"):
            _local(name, HERE)
        for name in ("pace_model", "diagnose_margins", "eval_standard", "build_forecasts",
                     "rating_index", "owner_silks", "g1_master"):
            _local(name, HERE.parent)
        if (base.sm is not simulator or evaluator.om is not simulator.om
                or simulator.ps.DEV.type != "cpu"
                or sys.modules["build_forecasts"].settings is not config.settings):
            raise RuntimeError("方策・観測・実行環境の由来が不一致です")
        return simulator, base, evaluator
    finally:
        if old is None:
            del os.environ["KEIBA_SOURCE"]
        else:
            os.environ["KEIBA_SOURCE"] = old


sm, rb, ce = _load()
