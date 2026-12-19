"""制作ルートの進捗台帳。予想・撮影・承認は実行しない。"""
import argparse
from contextlib import contextmanager
from datetime import datetime
from graphlib import TopologicalSorter
import json
import os
from pathlib import Path
import re
import sys
import tempfile


HERE = Path(__file__).resolve().parent
ASAHI = "2026122009050611"
WAIT, ACTIVE, HOLD, DONE = "未着手", "作業中", "保留", "完了"
FIELDS = ("artifact", "version", "check", "next", "reason", "resume_when")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def unique(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, f"JSONのキーが重複しています。{key}")
        result[key] = value
    return result


def dependencies(tasks, key):
    task = tasks[key]
    video = tasks["V0"]["handoff"]
    deps = list(task["depends_on"])
    if video["race_id"] == ASAHI:
        deps.extend(task.get("if_asahi", []))
    if video["route"] == "plan":
        deps.extend(task.get("if_plan", []))
    return deps


def availability(tasks, key):
    task = tasks[key]
    if key == "V1" and tasks["V0"]["handoff"]["route"] == "camera":
        return "対象外", "共通形式のカメラ修正はV2へ"
    pending = [k for k in dependencies(tasks, key) if tasks[k]["status"] != DONE]
    if pending:
        return "前工程待ち", "・".join(pending)
    if task["status"] == HOLD:
        h = task["handoff"]
        return HOLD, f"{h['reason']} ／ 再開条件　{h['resume_when']}"
    if task["status"] != WAIT:
        return task["status"], task["owner"]
    if task["condition"]:
        return "条件待ち", task["condition"]
    return "着手候補", task["guide"]


def validate(data):
    require(type(data["format"]) is int and data["format"] == 1, "未対応の形式です。")
    require(data["previous_snapshot"] is None or isinstance(data["previous_snapshot"], str),
            "前回の台帳の保存先が不正です。")
    tasks = data["tasks"]
    ids = {p.stem for p in HERE.glob("[DAV][0-9].md") if p.is_file()}
    require(len(ids) == 13 and set(tasks) == ids, "手順書と13件のIDが一致しません。")
    require(tasks["V0"]["if_asahi"] == ["A2"] and tasks["V2"]["if_plan"] == ["V1"],
            "朝日杯FSまたは動画の分岐を確認してください。")
    graph = {}
    for key, t in tasks.items():
        h = t["handoff"]
        fields = FIELDS + (("race_id", "route") if key == "V0" else ())
        require(set(h) == set(fields), f"{key} の引き継ぎ項目に過不足があります。")
        metadata = {k: t[k] for k in ("owner", "updated_at", "condition", "confirmation")}
        for name, value in (metadata | h).items():
            require(value is None or isinstance(value, str) and value.strip(), f"{key} の {name} が不正です。")
        if key.startswith("V") and key != "V4":
            people = t["contributors"]
            require(isinstance(people, list) and all(isinstance(p, str) and p.strip() for p in people)
                    and (not t["owner"] or t["owner"] in people), f"{key} の制作担当履歴が不正です。")
        require(t["guide"] == f"tasks/{key}.md" and t["title"].strip(), f"{key} の手順書または件名が不正です。")
        deps = t["depends_on"]
        require(isinstance(deps, list) and len(set(deps)) == len(deps) and set(deps) <= ids,
                f"{key} の前工程が不正です。")
        graph[key] = deps + t.get("if_asahi", []) + t.get("if_plan", [])
        require(set(graph[key]) <= ids, f"{key} の条件付き前工程が不正です。")
        status = t["status"]
        require(status in (WAIT, ACTIVE, HOLD, DONE), f"{key} の状態が不正です。")
        require(h["next"], f"{key} の次の一手がありません。")
        if status == HOLD:
            require(h["reason"] and h["resume_when"], f"{key} の保留理由と再開条件が必要です。")
        else:
            require(not h["reason"] and not h["resume_when"], f"{key} に保留情報が残っています。")
        if status == WAIT:
            require(not any([t["owner"], t["confirmation"], t["updated_at"], *(h[x] for x in fields if x != "next")]),
                    f"{key} は未着手ですが作業記録があります。")
            continue
        require(t["owner"] and t["updated_at"] and datetime.fromisoformat(t["updated_at"]).tzinfo,
                f"{key} の担当者または更新日時が不正です。")
        if t["condition"]:
            require(t["confirmation"], f"{key} の開始条件の確認記録が必要です。")
        require(availability(tasks, key)[0] == status, f"{key} は前工程待ちまたは対象外です。")
        if key == "V4":
            crew = {p.strip().casefold() for k in ("V0", "V1", "V2", "V3") for p in tasks[k]["contributors"]}
            require(t["owner"].strip().casefold() not in crew,
                    "V4は制作に関わっていない担当者に渡してください。")
        if key == "V0":
            require(not h["race_id"] or re.fullmatch("[0-9]{16}", h["race_id"]), "開催IDは16桁です。")
            if status == DONE:
                require(h["race_id"] and h["route"] in ("plan", "camera"), "V0の開催ID・経路が必要です。")
            else:
                require(h["route"] is None, "動画の経路はV0の完了時に記録します。")
        if status == DONE:
            require(h["artifact"] and h["version"] and h["check"], f"{key} に成果物・版・確認結果が必要です。")
            if key == "A2":
                require(re.fullmatch("[0-9a-f]{12}", h["version"]) and
                        h["version"] not in ("501f09ee77ef", "daa310f0d219", "29419bb7fa27"),
                        "A2の版には新しい一対の比較ID（先頭12桁）を指定してください。")
            if key in ("A3", "A4", "A5"):
                require(h["version"] == tasks["A2"]["handoff"]["version"], f"{key} の比較IDがA2と異なります。")
    TopologicalSorter(graph).prepare()


def decode(raw):
    data = json.loads(raw, object_pairs_hook=unique)
    validate(data)
    return data


def write(path, data):
    validate(data)
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temp = tempfile.NamedTemporaryFile(dir=path.parent, mode="w", encoding="utf-8",
                                       newline="\n", delete=False)
    tmp = Path(temp.name)
    try:
        with temp:
            temp.write(text)
            temp.flush()
            os.fsync(temp.fileno())
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)
    return text.encode("utf-8")


def reopen(path, data, key, reason):
    """影響する工程だけを未着手に戻す。以前の記録は丸ごと別保存。"""
    tasks = data["tasks"]
    require(tasks[key]["status"] == DONE, "完了済みの工程を指定してください。")
    affected = {key}
    while True:
        targets = {k for k in tasks if affected.intersection(dependencies(tasks, k))}
        if targets <= affected:
            break
        affected.update(targets)
    active = [k for k in affected if tasks[k]["status"] == ACTIVE]
    require(not active, f"作業中の後工程があります。先に担当者と調整してください。{active}")
    folder = path.parent / "history"
    folder.mkdir(exist_ok=True)
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f")
    archive = folder / f"{stamp}-{key}.json"
    with archive.open("x", encoding="utf-8") as out:
        json.dump({**data, "reopen": {"id": key, "reason": reason}}, out, ensure_ascii=False, indent=2)
    data["previous_snapshot"] = archive.relative_to(path.parent).as_posix()
    for k in affected:
        task = tasks[k]
        if "V0" in affected and "contributors" in task:
            task["contributors"] = []
        if task["status"] != WAIT:
            task.update(status=WAIT, owner=None, confirmation=None, updated_at=None)
            task["handoff"] = dict.fromkeys(task["handoff"])
            task["handoff"]["next"] = reason if k == key else task["title"]


def transition(data, args):
    tasks = data["tasks"]
    t = tasks[args.id]
    h = t["handoff"]
    if args.action == "start":
        require(t["status"] in (WAIT, HOLD), "すでに作業中または完了しています。")
        if args.race:
            require(args.id == "V0" and h["race_id"] in (None, args.race), "開催IDを確認してください。")
            h["race_id"] = args.race
        state, detail = availability(tasks, args.id)
        require(state not in ("前工程待ち", "対象外"), f"{state}　{detail}")
        if t["condition"] or t["status"] == HOLD:
            require(args.confirm, f"--confirm で確認内容を残してください。{detail}")
        t.update(status=ACTIVE, owner=args.owner, confirmation=args.confirm)
        if "contributors" in t and args.owner not in t["contributors"]:
            t["contributors"].append(args.owner)
        h.update(reason=None, resume_when=None)
    else:
        require(t["status"] == ACTIVE, "作業中の工程を指定してください。")
        require(args.owner == t["owner"], f"現在の担当は {t['owner']} です。最新の記録を確認してください。")
        for name in ("artifact", "version", "check", "next"):
            if getattr(args, name, None):
                h[name] = getattr(args, name)
        if args.action == "hold":
            t["status"] = HOLD
            h.update(reason=args.reason, resume_when=args.resume)
        if args.action == "done":
            if args.id == "V0":
                require(h["race_id"] in (None, args.race) or not args.race, "開催IDが着手時と異なります。")
                h.update(race_id=args.race or h["race_id"], route=args.route)
            else:
                require(not args.route and not args.race, "--race と --route はV0専用です。")
            t["status"] = DONE
    t["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")


@contextmanager
def ledger_lock(path):
    lock = path.with_suffix(path.suffix + ".lock")
    # 制作機では強制終了時も Windows がハンドルを閉じてロックを消す。
    temporary = getattr(os, "O_TEMPORARY", 0)
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY | temporary, 0o600)
    except FileExistsError:
        raise ValueError(f"別の更新を確認してください。{lock}") from None
    try:
        yield
    finally:
        os.close(fd)
        if not temporary:
            lock.unlink()


def update(path, args):
    sync = args.action == "sync"
    enabled = path.name == "progress.json" and (path.parent / ".progress-sync").exists()
    if sync or enabled:
        require(path == HERE / "progress.json", "制作ルートの tasks/progress.py を使用してください。")
        require(not path.is_symlink() and path.stat().st_nlink == 1, "リンクされた台帳は同期できません。")
    if sync:
        import progress_sync
        if args.enable:
            decode(path.read_bytes())
        repo = progress_sync.storage(path, args.enable)
        if args.if_needed and progress_sync.up_to_date(repo, path.read_bytes()):
            return
        if args.reconcile is not None:
            progress_sync.verify_remote(repo, args.reconcile)

    saved = False
    try:
        with ledger_lock(path):
            raw = path.read_bytes()
            data = decode(raw)
            if not sync:
                if args.action == "reopen":
                    reopen(path, data, args.id, args.reason)
                else:
                    transition(data, args)
                raw = write(path, data)
                if not enabled:
                    return data
                saved = True
                import progress_sync
                repo = progress_sync.storage(path)
            commit = progress_sync.stage(repo, raw, data, availability, args.reconcile if sync else None)
        progress_sync.push(repo, commit)
        return data
    except (OSError, ValueError, ImportError) as exc:
        if not saved:
            raise
        print("制作機の台帳には保存済みです。GitHub への反映を確認できません。"
              f"\n{exc}\n更新操作を繰り返さず python -B tasks/progress.py sync で再送してください。",
              file=sys.stderr)
        sys.exit(3)


def show(data, key, path):
    tasks = data["tasks"]
    task = tasks[key]
    state, detail = availability(tasks, key)
    print(f"{key}　{task['title']}　{state}　{task['guide']}")
    if task["condition"]:
        print("開始条件　" + task["condition"])
    if state == "前工程待ち":
        print("未完了の前工程　" + detail)
    elif state in ("対象外", HOLD):
        print(detail)
    if task["owner"]:
        print(f"担当　{task['owner']}　{task['updated_at']}")
    if task["confirmation"]:
        print("確認記録　" + task["confirmation"])
    for dep in dependencies(tasks, key):
        if tasks[dep]["status"] == DONE:
            h = tasks[dep]["handoff"]
            print(f"前工程 {dep}　{h['artifact']}（{h['version']}）　{h['check']}\n  申し送り　{h['next']}")
    h = task["handoff"]
    if key.startswith("V"):
        v = tasks["V0"]["handoff"]
        if v["race_id"]:
            print("開催　" + v["race_id"] + "　" + (v["version"] or "版の確認中") + "　" + (v["route"] or ""))
    if any(h[n] for n in ("artifact", "version", "check")):
        print("今回の記録　" + "　".join(h[n] for n in ("artifact", "version", "check") if h[n]))
    if state != "対象外":
        print("次の一手　" + h["next"])
    if data["previous_snapshot"]:
        print("前回の台帳　" + str(path.parent / data["previous_snapshot"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", type=Path, default=HERE / "progress.json")
    commands = parser.add_subparsers(dest="action")
    sync = commands.add_parser("sync", help="制作機の台帳全文を公開 GitHub に再送")
    options = sync.add_mutually_exclusive_group()
    options.add_argument("--enable", action="store_true", help="制作機で全文の自動公開を開始")
    options.add_argument("--if-needed", action="store_true", help="未反映の変更だけを送信")
    options.add_argument("--reconcile", metavar="SHA", help="照合した遠隔版の履歴を残して制作機の内容を送る")
    for action in ("list", "next", "check", "show", "start", "note", "hold", "done", "reopen"):
        sub = commands.add_parser(action)
        if action in ("list", "next", "check"):
            continue
        sub.add_argument("id", type=str.upper)
        if action in ("start", "note", "hold", "done"):
            sub.add_argument("--owner", required=True)
        if action == "start":
            sub.add_argument("--confirm")
        if action in ("start", "done"):
            sub.add_argument("--race")
        if action == "done":
            sub.add_argument("--route", choices=("plan", "camera"))
        if action in ("hold", "reopen"):
            sub.add_argument("--reason", required=True)
        if action == "hold":
            sub.add_argument("--resume", required=True)
        if action in ("note", "hold", "done"):
            for name in ("artifact", "version", "check", "next"):
                sub.add_argument("--" + name, required=action == "done" or (name == "next" and action == "note"))
    args = parser.parse_args()
    path = args.file.absolute()
    try:
        for name, value in vars(args).items():
            if isinstance(value, str):
                require(value.strip(), f"{name} は空にできません。")
                setattr(args, name, value.strip())
        if args.action in (None, "list", "next", "check", "show"):
            data = decode(path.read_bytes())
        else:
            data = update(path, args)
            if args.action == "sync":
                (HERE / ".progress-sync" / "last-error.txt").unlink(missing_ok=True)
                return
        tasks = data["tasks"]
        if args.action == "check":
            print(f"台帳と手順書の整合を確認　{len(tasks)}件")
        elif args.action in (None, "list", "next"):
            excluded = sum(availability(tasks, k)[0] == "対象外" for k in tasks)
            print(f"完了 {sum(t['status'] == DONE for t in tasks.values())} / {len(tasks)-excluded}件"
                  + (f"　対象外 {excluded}件" if excluded else ""))
            for key, t in tasks.items():
                state, detail = availability(tasks, key)
                if args.action == "next" and state in ("前工程待ち", "対象外", DONE):
                    continue
                print(f"{key}　{state}　{t['title']}　{detail}")
        else:
            show(data, args.id, path)
    except (OSError, ValueError, ImportError, KeyError, TypeError, AttributeError) as exc:
        if args.action == "sync" and args.if_needed and (HERE / ".progress-sync").is_dir():
            (HERE / ".progress-sync" / "last-error.txt").write_text(
                f"{datetime.now().astimezone().isoformat(timespec='seconds')}\n{exc}\n", encoding="utf-8")
        parser.error(str(exc))


if __name__ == "__main__":
    sys.path.insert(0, str(HERE))
    if sys.stdout is not None:
        sys.stdout.reconfigure(encoding="utf-8")
    main()
