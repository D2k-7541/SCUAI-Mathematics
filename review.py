"""Local review helpers. No timers or network access."""
from datetime import date, timedelta
from pathlib import Path
from hashlib import sha256
from base64 import b64encode, b64decode
import json
import os
import tempfile
import storage

ROOT = Path(__file__).resolve().parent
def record(name):
    if name in ('AGENTS.md','README.md'):
        return ROOT / name
    directory = ROOT / 'data'
    if (directory / 'archive.json').exists():
        if storage.load(storage.plain(directory/'archive.json')) != dict(schema=1, profile=storage.PROFILE):
            raise ValueError('档案版本或隔离模式不匹配')
    path = directory / name
    if directory.is_symlink() or path.is_symlink() or path.resolve() != path.absolute():
        raise ValueError('档案路径不可重定向')
    return path


QUEUE = record(".review-pending.json")
FILES = {"AGENTS.md", "USER.md", "MEMORY.md", "FORMULAS.md", "README.md",
         "QUESTIONS.md", "PERSONA.md"}


BREAK_DAYS = {1: 5, 3: 5, 7: 10, 14: 21, 30: 45, 60: 90}


ONE = timedelta(days=1)


def rest_dates(memory):
    """Read the single canonical list of confirmed full days, inclusive ranges."""
    key = '完全休息日期：'
    rows = [line[len(key):].strip() for line in memory.splitlines()
            if line.startswith(key)]
    if not rows or rows == ['无']:
        return frozenset()
    if len(rows) != 1:
        raise ValueError('duplicate rest calendar')
    days = set()
    for period in rows[0].split(','):
        start, sep, end = period.strip().partition('..')
        if sep and not end:
            raise ValueError('missing end date')
        first, last = date.fromisoformat(start), date.fromisoformat(end or start)
        if last < first:
            raise ValueError('reversed rest dates')
        days.update(first + timedelta(i) for i in range((last-first).days+1))
    return frozenset(days)


def _elapsed(start, end, rest):
    return (end-start).days - sum(start < d <= end for d in rest)


def _after(start, days, rest):
    due = start + timedelta(days=days)
    for d in sorted(rest):
        if start < d <= due:
            due += ONE
    return due


def _before(due, days, rest):
    start = due - timedelta(days=days)
    for d in sorted(rest, reverse=True):
        if start <= d < due:
            start -= ONE
    return start


def move_due(due, old_rest, new_rest, *, since=None):
    """Rebase one effective deadline when a full rest calendar changes."""
    changed = set(old_rest) ^ set(new_rest)
    if since is not None:
        changed = {d for d in changed if d > since}
    if due is None or not changed or due < min(changed):
        return due
    start = min(changed) - ONE
    return _after(start, _elapsed(start, due, old_rest), new_rest)


def shift_schedule(table, old_rest, new_rest, *, baselines=None):
    """Return revised active rows and an audit map. Never rewrite past evidence."""
    rows = table.splitlines(keepends=True)
    changes = {}
    column = None
    for i, line in enumerate(rows):
        if not line.strip() or (line.startswith('|') and not line.strip(' |:-\t\r\n')):
            continue
        if not line.startswith('| '):
            column = None
            continue
        cells = line.split(' | ')
        if line.startswith(('| 编号 | 公式与条件 |', '| 章节与考点 | 最近证据 |',
                            '| 考点编号与章节 | 最近证据 |')):
            header = [cell.strip(' |') for cell in line.strip().split(' | ')]
            column = next(i for i, value in enumerate(header)
                          if value in ('下次', '下次日期'))
            baseline = header.index('上次日期' if '上次日期' in header else '上次' if '上次' in header else '排期起点')
            continue
        if column is None:
            continue
        if len(cells) != len(header):
            raise ValueError(f'check schedule row {i+1}')
        key = cells[0][2:].strip()
        field = cells[column].strip()
        if field in ('—', '-', '', '无', '未定', '随机池'):
            continue
        since = (baselines or {}).get(key)
        base = cells[baseline].strip(' |\r\n')
        if since is None and base[:1].isdigit():
            since = date.fromisoformat(base)
        due = date.fromisoformat(field)
        updated = move_due(due, old_rest, new_rest, since=since)
        if updated != due:
            changes[key] = (due, updated)
            cells[column] = updated.isoformat()
            rows[i] = ' | '.join(cells)
    return ''.join(rows), changes


def recovery(day, rest, completed=(), *, light=False, minutes=None):
    """Count completed formal days, never previews, within each recovery ramp."""
    if minutes is not None and (type(minutes) is not int or minutes < 0):
        raise ValueError('invalid minutes')
    recent = sum(0 <= (day-d).days < 7 for d in rest)
    if day in rest:
        return dict(mode='rest', cap=0, warmup=False, recent=recent, break_days=0)
    done = {d for d in completed if d < day and d not in rest}
    cap, warmup, break_days = 120, False, 0
    for end in rest:
        if end >= day or end + ONE in rest:
            continue
        used = sum(d > end for d in done)
        if used >= 3:
            continue
        start = end
        while start - ONE in rest:
            start -= ONE
        length = (end-start).days + 1
        if length < 2:
            continue
        ramp = (90,) if length < 4 else (75, 90) if length < 7 else (60, 75, 90)
        if used < len(ramp):
            cap = min(cap, ramp[used])
            break_days = max(break_days, length)
            warmup |= length < 4 and used == 0
    mode = 'light' if light else 'recovery' if cap < 120 else 'normal'
    if light or minutes is not None:
        cap = min(cap, 30 if minutes is None else minutes)
    return dict(mode=mode, cap=cap, warmup=warmup, recent=recent, break_days=break_days)


def interrupted(day, last, stage, due=None, *, rest=(), point=None):
    """Only a due item with a known baseline can be overdue for a restart."""
    if stage == 'pool' or last is None or day in rest or (due and day < due):
        return False
    grace = int(any(last < d < day for d in rest))
    if point and due and (day-last).days-grace >= BREAK_DAYS[stage]:
        import review
        import exam
        path = review.record('MEMORY.md')
        if path.exists():
            grace += exam.credit(path.read_text('utf-8-sig'), day, last, due, rest, BREAK_DAYS[stage], point)
    return (day - last).days - grace >= BREAK_DAYS[stage]


def next_due(anchor, passed, *, stage=0, needs_variant=False, pass_dates=(), rest=()):
    """After an independent pass. Stage 0 is the ordinary 1/3/7/14 cycle."""
    if stage == 'pool':
        return None
    if stage == 60:
        return None
    if stage == 30:
        return _after(passed, 60, rest)
    if stage != 0:
        raise ValueError('unknown ordinary stage')
    for offset in (1, 3, 7, 14):
        due = _after(anchor, offset, rest)
        if due > passed:
            return due
    dates = {d for d in pass_dates if anchor <= d < passed} | {passed}
    return _after(passed, 1 if needs_variant or len(dates) < 3 else 30, rest)


def ordinary_day(before, day, results, *, needs_variant=False, pass_dates=(), rest=(), last=None, point=None):
    """State = (anchor, stage, due). Replay from start of day."""
    anchor, stage, due = before
    if day in rest:
        return before
    evidence = set(results)
    if 'error' in evidence:
        return day, 0, _after(day, 1, rest)
    if stage == 'pool' or (due and day < due) or 'pass' not in evidence:
        return before
    dates = {d for d in pass_dates if anchor <= d < day}
    if last is None:
        last = _before(due, stage, rest) if stage in (30, 60) and due else max(dates, default=anchor)
    elapsed = _elapsed(anchor, last, rest)
    phase = stage or (14 if elapsed >= 14 else 7 if elapsed >= 7 else 3 if elapsed >= 3 else 1)
    if interrupted(day, last, phase, due, rest=rest, point=point):
        return day, 0, _after(day, 1, rest)
    wait = needs_variant and 'variant' not in evidence
    following = next_due(anchor, day, stage=stage, needs_variant=wait, pass_dates=dates, rest=rest)
    if stage == 60:
        stage = 'pool'
    elif stage == 30:
        stage = 60
    elif _elapsed(anchor, day, rest) >= 14 and following == _after(day, 30, rest):
        stage = 30
    return anchor, stage, following


def formula_day(before, day, results, *, core=True, needs_variant=False, last=None, rest=(), point=None):
    """Recompute one formula from its state before this day."""
    step, streak, applied, due = before
    if day in rest:
        return before
    results = set(results)
    if 'error' in results:
        return 1, 0, False, _after(day, 1, rest)
    if step == 'pool':
        return before
    baseline = last if last is not None else (_before(due, step, rest) if due else None)
    if interrupted(day, baseline, step, due, rest=rest, point=point):
        if 'recall' not in results:
            return before
        return 1, 1, False, _after(day, 1, rest)
    applied = applied or (step in (7, 14) and
                          ('application' in results or 'variant' in results))
    if 'recall' not in results or (due and day < due):
        return step, streak, applied, due
    streak += 1
    if step == 60 and not core:
        return 'pool', 0, False, None
    if ((step in (1, 3) and streak >= 3)
            or (step in (7, 14) and streak >= 2 and applied
                and (step != 14 or not needs_variant or 'variant' in results))
            or step in (30, 60)):
        step, streak, applied = {1: 3, 3: 7, 7: 14, 14: 30, 30: 60, 60: 60}[step], 0, False
    return step, streak, applied, _after(day, step, rest)


def big_questions(items, chosen, left, big_ids):
    """Report indivisible mandatory tasks that need a user decision."""
    return [(key, cost, left) for key, priority, cost, *_ in items
            if key in big_ids and key not in chosen and priority <= 3
            and isinstance(cost, int) and cost > left]


def plan(items, issued=0, cap=120, level="normal", *, locked=(),
         approved_cap=None, optional_limit=2, policy=None, point_map=None):
    """Minutes may be a mapping of independent question IDs to minutes.
    Returns leaf IDs. Give only unfinished questions on subsequent calls.
    """
    ceiling = 120 if approved_cap is None else approved_cap
    if (any(type(x) is not int or x < 0 for x in (issued, cap, ceiling, optional_limit))
            or issued > ceiling or optional_limit > 3):
        raise ValueError('invalid budget')
    left = max(0, min(ceiling, cap) - issued)
    if policy:
        left = min(left, max(0, policy['cap'] - issued))
        if policy['mode'] == 'rest':
            return [], [], 0
        if policy['mode'] in ('light', 'recovery'):
            level = 'red'
    guard = (policy or {}).get('backlog_guard')
    items = list(items)
    if guard:
        import exam
        if level=='normal' or guard['alert']['level']=='red':
            level=guard['alert']['level']
        if point_map is None and all(type(r[2]) is int for r in items):
            items=exam.merge_nodes(items)
    if len({r[0] for r in items}) != len(items):
        raise ValueError('merge duplicate tasks')
    rows = []
    for key, priority, cost, skips, due, repeats in items:
        parts = cost if isinstance(cost, dict) else {key: cost}
        if not parts or priority not in range(6):
            raise ValueError('empty task or invalid priority')
        for part, minutes in parts.items():
            if type(minutes) is not int or minutes <= 0:
                raise ValueError('invalid estimate')
            rows.append((part, priority, minutes, skips, due, repeats, key))
    if len({r[0] for r in rows}) != len(rows):
        raise ValueError('duplicate question')
    rows.sort(key=lambda r: (r[1], r[1] == 0 and not str(r[6]).startswith('formula'),
                             -r[3], r[4], -r[5]))
    chosen = []
    selected = set()

    # Reserve a stable daily batch across repeated previews and partial issues.
    blocked=set()
    locked=tuple(locked)
    if guard and guard['window']=='catchup':
        pool=guard['points']
        batch=set(pool[:guard['target']])
        blocked=set(pool)-batch

    def take(row):
        nonlocal left
        point=(point_map or {}).get(row[0],row[6])
        if point in blocked and row[0] not in locked:
            return False
        if row[0] not in selected and row[2] <= left:
            chosen.append(row[0])
            selected.add(row[0])
            left -= row[2]
            return True
        return False

    by_id = {row[0]: row for row in rows}
    for key in dict.fromkeys(locked):
        if key not in by_id or by_id[key][1] > 3:
            raise ValueError('unknown or optional lock')
        if not take(by_id[key]):
            raise ValueError(f'confirm time for {key} before scheduling other work')
    for row in rows:
        if row[1] == 0 and take(row):
            break
    waiting = sorted((r for r in rows if 0 < r[1] <= 3 and r[3] >= 2),
                     key=lambda r: (r[4], -r[3]))
    reserved = next((r for r in waiting if take(r)), None)
    if not reserved or reserved[1] != 1:
        for row in rows:
            if row[1] == 1 and take(row):
                break
    for row in rows:
        if row[1] <= 3:
            take(row)
    if level != "red" and all(r[0] in selected for r in rows if r[1] <= 3):
        for row in rows:
            if row[1] == 4:
                take(row)
            elif level == "normal" and row[1] == 5 and optional_limit and take(row):
                optional_limit -= 1
    return chosen, [r[0] for r in rows if r[1] != 5 and r[0] not in selected], left


def backlog(records, today, *, rest=()):
    """Each record is (concept ID, original due date, consecutive skips)."""
    active = {}
    for key, due, skips in records:
        if due is None or due > today or (_elapsed(due, today, rest) == 0 and not skips):
            continue
        old, count = active.get(key, (due, 0))
        active[key] = min(due, old), max(count, skips)
    age = max((_elapsed(d, today, rest) for d, _ in active.values()), default=0)
    skips = max((n for _, n in active.values()), default=0)
    count = len(active)
    level = ('red' if count >= 10 or age >= 7 or skips >= 3 else
             'yellow' if count >= 5 or age >= 3 or skips >= 2 else 'normal')
    return dict(level=level, count=count, days=age, skips=skips)


def cross_exam(accepted, completed=()):
    """Accepted chapter IDs in completion order; completed = pairs already graded."""
    chapters = list(dict.fromkeys(accepted))
    done = {tuple(pair) for pair in completed}
    return next((pair for pair in zip(chapters[::2], chapters[1::2])
                 if pair not in done), None)


def events():
    path = record('.review-events.json')
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def signature(payload):
    return digest(json.dumps({k: v[1] for k, v in payload.items()}, sort_keys=True).encode())


def digest(data):
    return sha256(data).hexdigest()


def atomic(path, data):
    f = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def _refresh_status():
    # The summary can always be rebuilt. Never replay grades if its write fails.
    if not (record('FORMULAS.md')).exists() and not (ROOT / 'STATUS.json').exists():
        return {}
    try:
        import campus
        campus.sync()
    except (OSError, ValueError, TypeError, ImportError, RecursionError) as exc:
        return {'STATUS.json': f'档案已保存，摘要待重建：{exc}'}
    return {}


def commit(event, changes):
    """changes maps an existing filename to (bytes read before editing, revised bytes)."""
    if ROOT == storage.ROOT:
        storage.setup(ROOT, check=True)
    if not changes or not isinstance(event, str) or not event.strip() or not set(changes) <= FILES:
        raise ValueError('check event and filenames')
    payload = {k: [digest(old), b64encode(new).decode()] for k, (old, new) in changes.items()}
    if QUEUE.exists():
        raise FileExistsError('retry pending batch first')
    previous = events().get(event)
    if previous:
        return _refresh_status() if previous == signature(payload) else {'event': 'duplicate with different content'}
    with tempfile.NamedTemporaryFile(dir=QUEUE.parent, delete=False) as f:
        f.write(json.dumps([event, payload]).encode())
        f.flush()
        os.fsync(f.fileno())
    try:
        if os.name == "nt":
            os.rename(f.name, QUEUE)
        else:
            os.link(f.name, QUEUE)
    finally:
        Path(f.name).unlink(missing_ok=True)
    return retry()


def retry(merged=None):
    if not QUEUE.exists():
        return {}
    raw = QUEUE.read_bytes()
    event, payload = json.loads(raw)
    ledger = events()
    if event in ledger:
        if QUEUE.read_bytes() == raw:
            QUEUE.unlink()
        return _refresh_status() if ledger[event] == signature(payload) else {'event': 'duplicate with different content'}
    errors = {}
    for name, (old, encoded) in payload.items():
        if name not in FILES:
            raise ValueError(name)
        path = record(name)
        data = b64decode(encoded, validate=True)
        try:
            now = path.read_bytes()
            if merged and name in merged:
                expected, revised = merged[name]
                if expected != now:
                    errors[name] = 'changed during merge'
                    continue
                data = revised
                payload[name] = [digest(now), b64encode(data).decode()]
                if QUEUE.read_bytes() != raw:
                    raise RuntimeError('pending event changed')
                raw = json.dumps([event, payload]).encode()
                atomic(QUEUE, raw)
                old = digest(now)
            if now != data:
                if digest(now) != old:
                    errors[name] = 'conflict'
                    continue
                atomic(path, data)
            if path.read_bytes() != data:
                errors[name] = 'verify'
        except OSError as exc:
            errors[name] = str(exc)
    if not errors and QUEUE.read_bytes() == raw:
        ledger[event] = signature(payload)
        atomic(record('.review-events.json'), json.dumps(ledger, sort_keys=True).encode())
        QUEUE.unlink()
        return _refresh_status()
    return errors


if __name__ == '__main__':
    pending = retry()
    print(pending or 'No pending writes')
    raise SystemExit(bool(pending))
