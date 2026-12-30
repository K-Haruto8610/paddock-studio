"""隔離した Python で v4 の合成検査だけを実行。DB 設定も外部の補助モジュールも読まない。"""
import os
from pathlib import Path
import subprocess
import sys
from types import ModuleType
import unittest

ROOT = Path(__file__).resolve().parents[1]


class NoDatabase:
    @property
    def pymysql_kwargs(self):
        raise RuntimeError('合成試験で DB 接続はできません')


def no_network(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise RuntimeError(f'合成試験で外部通信はできません {event}')


def main():
    if not sys.flags.isolated or Path.cwd().resolve() != ROOT:
        raise RuntimeError('提出版のルートで python -I -B tests/check_interaction.py を実行してください')
    target = 'tests/test_interaction.py'
    tracked = set(subprocess.check_output(['git', 'ls-files', '-z'], text=True, encoding='utf-8').split('\0'))
    if target not in tracked or not (ROOT / target).is_file():
        raise FileNotFoundError(target)
    # build_forecasts の import で設定を要求する。ここでだけ、資格情報を持たない代替を使う。
    os.environ['KEIBA_SOURCE'] = str(ROOT / 'tests')
    config = ModuleType('backend.config')
    config.settings = NoDatabase()
    sys.modules['backend.config'] = config
    sys.addaudithook(no_network)
    suite = unittest.defaultTestLoader.discover('tests', pattern=Path(target).name)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful() or not result.testsRun or result.skipped:
        raise SystemExit('合成試験で未実施または失敗があります')
    roots = [Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()]
    local = set()
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if not filename or filename.startswith('<'):
            continue
        path = Path(filename).resolve()
        if path.is_relative_to(ROOT):
            name = path.relative_to(ROOT).as_posix()
            if name not in tracked:
                # Torch は2個の仮想モジュールにも実在しない相対パスの __file__ を付ける。
                if (module.__name__, filename) in {('torch.ops', '_ops.py'), ('torch.classes', '_classes.py')} and not path.exists():
                    continue
                raise RuntimeError(f'提出版にないモジュール {name}')
            local.add(name)
        elif not any(path.is_relative_to(base) for base in roots):
            raise RuntimeError(f'実行環境外のモジュール {path}')
    required = {target, 'scripts/v4/simulator.py', 'scripts/v4/track_load.py', 'scripts/v4/regime_card.py',
                'scripts/v4/regime_trials.py', 'scripts/v4/whatif_server.py'}
    if required - local:
        raise RuntimeError(f'実行対象の読み込み漏れ {sorted(required - local)}')
    print('合成検査で読み込んだ提出版のモジュール', len(local))


if __name__ == '__main__':
    main()
