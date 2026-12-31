"""SCUAI local exchange v1. No scheduler or network access."""
from datetime import date, datetime
import json
import re

import review

SCHOOL = "SCUAI-Mathematics"
COURSE = "高等数学A1"
VERSION = 1
MAX_BYTES = 65536


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("重复字段")
        result[k] = v
    return result


def _keys(obj, keys):
    if type(obj) is not dict or set(obj) != set(keys.split()):
        raise ValueError("字段缺失或多余")


def _minutes(n):
    if type(n) is not int or not 0 <= n <= 1440:
        raise ValueError("分钟数不合法")
    return n


def _task_list(data, day):
    _keys(data, "version college date tasks")
    if type(data["version"]) is not int or data["version"] != VERSION:
        raise ValueError("不支持的协议版本")
    if data["college"] != SCHOOL:
        raise ValueError("学院不匹配")
    tasks = data["tasks"]
    if type(tasks) is not list or len(tasks) > 48:
        raise ValueError("任务列表不合法")
    if data["date"] is None and not tasks:
        return None
    if data["date"] != day.isoformat():
        raise ValueError("非当日课表")
    total = 0
    for task in tasks:
        _keys(task, "course kind minutes")
        if task["course"] != COURSE or task["kind"] not in ("review", "lesson", "practice"):
            raise ValueError("课程或任务类型不匹配")
        if not _minutes(task["minutes"]):
            raise ValueError("每项时长须为正")
        total += task["minutes"]
    _minutes(total)
    return tasks


def today(day=None):
    """Missing or unassigned => standalone. An assigned empty list grants zero."""
    path = review.ROOT / "TODAY.json"
    try:
        if path.is_symlink():
            raise ValueError("不能使用链接文件")
        with path.open("rb") as stream:
            raw = stream.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("超过64 KiB")
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
        return _task_list(data, day or date.today()), None
    except FileNotFoundError:
        return None, None
    except (ValueError, OSError, RecursionError) as exc:
        reason = str(exc) if type(exc) is ValueError else type(exc).__name__
        return None, f"TODAY.json 已忽略（{reason}），按学院独立模式处理"


def _field(memory, prefix):
    lines = [s.split("：", 1)[1].strip() for s in memory.splitlines()
             if s.startswith(prefix) and "：" in s]
    defaults = {"开放长假起点：":"无","正式复习完成日期":"无","在练强化点数：":"0",
                "教务考试日期：":"未定","教务预算：":'{"date":null,"issued":0,"light":false,"cap":null,"estimate":null,"minimum":null}'}
    if not lines and "教务预算：" not in memory and prefix in defaults:
        return defaults[prefix]
    if len(lines) != 1:
        raise ValueError("请核对 " + prefix)
    return lines[0]


def _rows(text, prefix, width):
    text = text.replace("| 编号与来源 | 原到期日 |","| 考点及来源 | 原到期日 |").replace("| 考点编号与章节 | 最近证据 |","| 章节与考点 | 最近证据 |")
    legacy = None
    active = False
    found = False
    for line in text.splitlines():
        if line.startswith(prefix):
            active = found = True
            if "是否核心" in line and width==7:
                legacy=2
            if width==5 and "排期起点 | 阶段" in line:
                legacy=5
        elif line.strip() and not line.startswith("|"):
            active = False
        elif active and line.strip(" |:-\t"):
            cells = line.strip()[1:-1].split(" | ")
            if legacy is not None and len(cells)==width+1:
                cells.pop(legacy)
            if len(cells) != width or not line.rstrip().endswith("|"):
                raise ValueError("表格格式异常 " + prefix)
            yield [x.strip() for x in cells]
    if not found:
        raise ValueError("未找到表格 " + prefix)


def _schedule(memory, formulas, day, rest, *, detail=False):
    records = {}
    local_rest = review.rest_dates(memory)
    merged = local_rest | _school_breaks()

    def add(key, when, skips=0):
        if when in ("—", "-", "", "无", "未定", "随机池"):
            return
        due = date.fromisoformat(when)
        if merged != local_rest:
            due = review.move_due(due, local_rest, merged)
        old, count = records.get(key, (due, 0))
        records[key] = min(due, old), max(skips, count)

    for row in _rows(formulas, "| 编号 | 公式与条件 |", 7):
        if row[2] not in ("免单考", "随机池", "pool"):
            add(row[0], row[5])
    for row in _rows(formulas, "| 章节与考点 | 最近证据 |", 5):
        add(row[0], row[3])
    for row in _rows(memory, "| 考点及来源 | 原到期日 |", 6):
        if row[2] in ("P0", "P1", "P2", "P3"):
            add(row[0], row[1], int(row[3]))
    alert = review.backlog([(k, *v) for k, v in records.items()], day, rest=rest)
    if detail:
        return records, alert
    return sum(d <= day for d, _ in records.values()), alert


def _school_breaks():
    if not (review.ROOT / "BREAK.local.json").exists():
        return set()
    from school_link import breaks
    return breaks(review.ROOT, SCHOOL)


def _local(memory, day):
    rest = review.rest_dates(memory) | _school_breaks()
    start = _field(memory, "开放长假起点：")
    if start != "无" and day >= date.fromisoformat(start):
        rest = rest | {day}
    done = _field(memory, "正式复习完成日期")
    completed = [] if done == "无" else [date.fromisoformat(d.strip()) for d in done.split(",")]
    budget = json.loads(_field(memory, "教务预算："), object_pairs_hook=_unique)
    _keys(budget, "date issued light cap estimate minimum")
    if budget["date"] is not None and date.fromisoformat(budget["date"]) != day:
        budget = dict(date=None, issued=0, light=False, cap=None, estimate=None, minimum=None)
    if type(budget["light"]) is not bool:
        raise ValueError("核对轻量标记")
    if budget["date"] is None and budget != dict(date=None, issued=0, light=False, cap=None,
                                                 estimate=None, minimum=None):
        raise ValueError("缺少教务预算日期")
    if budget["cap"] is not None:
        _minutes(budget["cap"])
    policy = review.recovery(day, rest, completed, light=budget["light"], minutes=budget["cap"])
    import exam
    overlay = exam.phase(memory, day, completed, rest)
    if overlay:
        policy['exam'] = overlay
        policy['cap'] = min(policy['cap'], overlay['cap'])
    _minutes(budget["issued"])
    for key in ("estimate", "minimum"):
        if budget[key] is not None:
            _minutes(budget[key])
    if None not in (budget["minimum"], budget["estimate"]) and budget["minimum"] > budget["estimate"]:
        raise ValueError("核对最低需求")
    return rest, policy, budget


def summary(day=None):
    """Export only fields allowlisted below. Never copy notes, answers or scores."""
    day = day or date.today()
    if review.QUEUE.exists():
        raise ValueError("档案尚未完成补写")
    memory, formulas = [(review.ROOT / n).read_text(encoding="utf-8-sig")
                        for n in ("MEMORY.md", "FORMULAS.md")]
    rest, policy, budget = _local(memory, day)
    progress = []
    for row in _rows(memory, "| 章节 | 听课 |", 6):
        if re.fullmatch(r"(?:\d+/\d+)?已(?:学|听完)", row[1]):
            if not re.fullmatch(r"\d+(?:\.\d+)+(?: [\w、及（）与 ]{1,50})?", row[0]):
                raise ValueError("请核对章节名")
            progress.append(row[0])
    focus = int(_field(memory, "在练强化点数："))
    if focus < 0:
        raise ValueError("请核对强化清单")
    exam = _field(memory, "教务考试日期：")
    days = None if exam == "未定" else (date.fromisoformat(exam) - day).days
    due, alert = _schedule(memory, formulas, day, rest)
    paused = policy["mode"] == "rest"
    return dict(version=VERSION, college=SCHOOL, date=day.isoformat(),
                courses=[dict(course=COURSE, progress=progress[-1] if progress else None,
                              days_to_exam=days if days is not None and days >= 0 else None)],
                due_count=due, focus_count=focus, backlog=alert, mode=policy["mode"],
                review_cap=policy["cap"], issued_minutes=budget["issued"],
                estimated_minutes=0 if paused else budget["estimate"],
                minimum_minutes=0 if paused else budget["minimum"])


def _current(payload):
    path = review.ROOT / "STATUS.json"
    if path.is_symlink():
        raise ValueError("STATUS.json 不可为链接")
    if path.is_file():
        try:
            saved = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
            stamp = datetime.fromisoformat(saved.pop("updated_at"))
            now = datetime.now().astimezone()
            if (json.dumps(saved, sort_keys=True) == json.dumps(payload, sort_keys=True)
                    and stamp.tzinfo and stamp.date() == now.date() and stamp <= now):
                return dict(payload, updated_at=stamp.isoformat())
        except (ValueError, KeyError, AttributeError, TypeError, RecursionError):
            pass
    return None


def sync():
    payload = summary()
    current = _current(payload)
    if current:
        return current
    path = review.ROOT / "STATUS.json"
    payload["updated_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    data = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode()
    review.atomic(path, data)
    if path.read_bytes() != data:
        raise OSError("STATUS.json 写入核验失败")
    return payload


def context(day=None):
    """Read-only handoff for a preview or a new paper."""
    day = day or date.today()
    if review.QUEUE.exists():
        raise ValueError("档案尚未完成补写")
    memory = (review.ROOT / "MEMORY.md").read_text(encoding="utf-8-sig")
    rest, policy, budget = _local(memory, day)
    import exam
    if exam.configs(memory):
        formulas = (review.ROOT / "FORMULAS.md").read_text(encoding="utf-8-sig")
        records, alert = _schedule(memory, formulas, day, rest, detail=True)
        guard = exam.backlog_guard(memory, day, rest, records, alert)
        if guard:
            policy['backlog_guard'] = guard
    tasks, warning = today(day)
    if tasks is not None:
        allocated = sum(t["minutes"] for t in tasks if t["kind"] == "review")
        policy["cap"] = min(policy["cap"], allocated)
        if policy["mode"] == "rest" and tasks:
            warning = "与完全休息日冲突，暂停全部任务"
            tasks = []
        elif allocated < budget["issued"]:
            warning = "分配小于已发预算，暂停追加并核对课表"
        elif budget["minimum"] is not None and policy["cap"] < budget["minimum"]:
            warning = "分配低于最低需求，请协调或缩减任务"
    if 'backlog_guard' in policy and policy['cap']<=budget['issued']:
        policy['backlog_guard'].update(target=0,groups={})
    return dict(policy=policy, issued=budget["issued"], tasks=tasks, warning=warning,
                remaining=max(0, policy["cap"] - budget["issued"]))


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=("sync", "check"))
    command = parser.parse_args().command
    result = sync() if command == "sync" else summary()
    fresh = command == "sync" or _current(result) is not None
    print(json.dumps({"status_current": fresh, "status": result, "today": context()},
                     ensure_ascii=False, indent=2))
