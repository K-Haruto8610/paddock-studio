"""通過処理を移した2版の演算順を検査する。product-ci の完全なGit履歴を使用。"""
import ast
import subprocess

BASE = "12be83ad02bbfaf3c3ba9fcaef22ed37e6d41bf3"
MOVED = "fc662a4a818dfabec6508ff595714552e8f614d2"


def source(rev, name):
    return ast.parse(subprocess.check_output(["git", "show", f"{rev}:scripts/v4/{name}.py"]))


def function(tree, name):
    fn, = (node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == name)
    return fn


def main():
    # この移設の証拠を再検査する。今後の走行の変更に対して当時の式を要求しない。
    subprocess.run(["git", "merge-base", "--is-ancestor", MOVED, "HEAD"], check=True)
    old, new = source(BASE, "simulator"), source(MOVED, "simulator")
    module = source(MOVED, "crossings")
    simulator = function(new, "simulate")
    factory = function(module, "recorder")
    record = function(factory, "record")

    # 移設で追加した受け渡しを逆にたどり、2か所をインラインに戻す。
    setup, = (s for s in simulator.body if isinstance(s, ast.Assign)
              and ast.unparse(s).startswith("record = crossings.recorder("))
    expected = {arg.arg: arg.arg for arg in factory.args.kwonlyargs}
    expected["pace"] = "self.pace"
    actual = {kw.arg: ast.unparse(kw.value) for kw in setup.value.keywords}
    if actual != expected or ast.unparse(factory.body[-1]) != "return record":
        raise RuntimeError("通過記録の受け渡しが変わっています")
    simulator.body.remove(setup)
    loop, = (s for s in simulator.body if isinstance(s, ast.For) and ast.unparse(s.target) == "tick_now")
    args = ", ".join(a.arg for a in record.args.args)
    if ast.unparse(loop.body[-1]) != f"record({args})":
        raise RuntimeError("毎秒の記録が走行更新後に呼ばれていません")
    loop.body[-1:] = ast.parse(ast.unparse(record.body).replace("pace.actual(", "self.pace.actual(")).body
    finish = function(new, "_finish")
    if ast.unparse(finish.body) != "return crossings.finish(res)":
        raise RuntimeError("ゴールの読み出しの受け渡しが変わっています")
    finish.body = function(module, "finish").body
    new.body.remove(next(s for s in new.body if isinstance(s, ast.Import) and ast.unparse(s) == "import crossings"))
    if ast.dump(new) != ast.dump(old):
        raise RuntimeError("通過記録を元の位置に戻した構文木が基準と異なります")
    print("移設前後の simulator の演算と順序が一致", BASE, MOVED)


if __name__ == "__main__":
    main()
