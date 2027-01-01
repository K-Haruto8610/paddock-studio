"""研究用の隔離先で、外部設定を読まずに同一版の c_eval.main を起動する。"""
import os
from pathlib import Path
import re
import sys

SCRIPT = "scripts/v4/learned_sanity.py"


def main():
    here = Path(__file__).resolve().parent
    base = here.parents[1]
    if (not sys.flags.isolated or not sys.flags.dont_write_bytecode or not sys.flags.utf8_mode
            or base != Path.cwd().resolve() or not (base / "outputs/v4/c").is_dir()
            or any(k in os.environ for k in ("KEIBA_SOURCE", "V4_C_OUT", "LS_ROOT", "LS_OUT"))):
        raise RuntimeError("sanity の隔離条件")
    args = sys.argv[1:]
    probe = args == ["sanity", "--probe"]
    if not probe and not (len(args) == 3 and args[:2] == ["sanity", "--name"]
                          and re.fullmatch(r"ls_[ABC]_4[2-5]", args[2])):
        raise ValueError("sanity の引数")
    sys.path[:0] = [str(here), str(here.parent)]

    def no_network(event, args):
        if event == "socket.connect":
            raise PermissionError("sanity でのネットワーク接続")

    sys.addaudithook(no_network)
    # c_eval を単独 import すると、従来の build_forecasts が機外の DB 設定を要求する。
    from learned_env import NoDatabase, ce
    config = sys.modules["backend.config"]
    if (not isinstance(config.settings, NoDatabase)
            or sys.modules["build_forecasts"].settings is not config.settings
            or "KEIBA_SOURCE" in os.environ or Path(ce.__file__).resolve() != here / "c_eval.py"
            or ce.cc.OUT != base / "outputs/v4/c" or ce.cc.OUT4 != base / "outputs/v4"):
        raise RuntimeError("sanity の読込元・設定・出力先")
    # check でも #58 と同じ引数処理まで実行。実績や走行ファイルには触れない。
    sys.argv = [str(ce.__file__), *(["sanity", "--help"] if probe else args)]
    ce.main()


if __name__ == "__main__":
    main()
