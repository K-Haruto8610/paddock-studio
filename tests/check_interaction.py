"""隔離した Python で v4 の合成検査だけを実行。DB 設定も外部の補助モジュールも読まない。"""
import io
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import ModuleType
import unittest
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
BASE = '65ea148ab376e6238ff1b33ddc19b484b023012b'
TEST = 'tests/test_interaction.py'


class NoDatabase:
    @property
    def pymysql_kwargs(self):
        raise RuntimeError('合成試験で DB 接続はできません')


def no_network(event, args):
    if event in ('socket.connect', 'socket.getaddrinfo'):
        raise RuntimeError(f'合成試験で外部通信はできません {event}')


def compare_baseline():
    """基準のコードだけを一時展開。提出版と同じ試験ファイルを別の Python で使う。"""
    raw = subprocess.check_output(['git', 'archive', '--format=zip', BASE, 'scripts', 'models/pace/report.json'])
    with TemporaryDirectory(prefix='v4-reference-') as folder:
        with ZipFile(io.BytesIO(raw)) as archive:
            archive.extractall(folder)
        subprocess.run([sys.executable, '-I', '-B', '-X', 'utf8', str(Path(__file__).resolve()),
                        '--reference'], cwd=folder, check=True)


def check_loaded(source, version, reference):
    tracked = set(subprocess.check_output(
        ['git', '-C', str(ROOT), 'ls-tree', '-rz', '--name-only', version], text=True, encoding='utf-8').split('\0'))
    roots = [Path(sys.base_prefix).resolve(), Path(sys.prefix).resolve()]
    local = set()
    for module in tuple(sys.modules.values()):
        filename = getattr(module, '__file__', None)
        if not filename or filename.startswith('<'):
            continue
        path = Path(filename).resolve()
        if path.is_relative_to(source):
            name = path.relative_to(source).as_posix()
            if name not in tracked:
                # Torch は2個の仮想モジュールにも実在しない相対パスの __file__ を付ける。
                if (module.__name__, filename) in {('torch.ops', '_ops.py'), ('torch.classes', '_classes.py')} and not path.exists():
                    continue
                raise RuntimeError(f'提出版にないモジュール {name}')
            local.add(name)
        elif reference and path in (ROOT / TEST, Path(__file__).resolve()):
            continue
        elif not any(path.is_relative_to(base) for base in roots):
            raise RuntimeError(f'実行環境外のモジュール {path}')
    required = {'scripts/v4/simulator.py', 'scripts/v4/regime_card.py',
                'scripts/v4/regime_trials.py', 'scripts/v4/whatif_server.py'}
    if not reference:
        required.update({TEST, 'scripts/v4/track_load.py'})
    if required - local:
        raise RuntimeError(f'実行対象の読み込み漏れ {sorted(required - local)}')
    print(version, '合成検査で読み込んだモジュール', len(local))


def main():
    reference = sys.argv[1:] == ['--reference']
    source = Path.cwd().resolve()
    if not sys.flags.isolated or (not reference and (source != ROOT or sys.argv[1:])):
        raise RuntimeError('提出版のルートで python -I -B tests/check_interaction.py を実行してください')
    subprocess.run(['git', '-C', str(ROOT), 'diff', '--quiet', 'HEAD', '--'], check=True)
    subprocess.run(['git', '-C', str(ROOT), 'ls-files', '--error-unmatch', '--', TEST,
                    'tests/check_interaction.py'], check=True, stdout=subprocess.DEVNULL)
    if not reference:
        compare_baseline()
    # build_forecasts の import で設定を要求する。ここでだけ、資格情報を持たない代替を使う。
    os.environ['KEIBA_SOURCE'] = str(ROOT / 'tests')
    config = ModuleType('backend.config')
    config.settings = NoDatabase()
    sys.modules['backend.config'] = config
    sys.addaudithook(no_network)
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'), pattern=Path(TEST).name)
    if unittest.defaultTestLoader.errors or suite.countTestCases() == 0:
        raise RuntimeError(f'試験を読み込めません {unittest.defaultTestLoader.errors}')
    if reference:
        test = sys.modules['test_interaction']
        if Path(test.sm.__file__).resolve() != source / 'scripts/v4/simulator.py':
            raise RuntimeError('基準の実装を読み込めません')
        expected = {1600: (0, 6), 1700: (0, 6)}
        actual = test.compare_clocks()
        if actual != expected:
            raise RuntimeError(f'基準の結果が一致しません {actual} != {expected}')
    else:
        result = unittest.TextTestRunner(verbosity=2).run(suite)
        if not result.wasSuccessful() or not result.testsRun or result.skipped:
            raise SystemExit('合成試験で未実施または失敗があります')
    check_loaded(source, BASE if reference else 'HEAD', reference)


if __name__ == '__main__':
    main()
