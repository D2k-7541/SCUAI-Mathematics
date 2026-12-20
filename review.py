"""Local review helpers. No timers or network access."""
from datetime import timedelta
from pathlib import Path
from hashlib import sha256
from base64 import b64encode, b64decode
import json
import os
import tempfile

ROOT = Path(__file__).resolve().parent
QUEUE = ROOT / ".review-pending.json"
FILES = {"USER.md", "MEMORY.md", "FORMULAS.md",
         "QUESTIONS.md"}


BREAK_DAYS = {1: 5, 3: 5, 7: 10, 14: 21, 30: 45, 60: 90}


def interrupted(day, last, stage, due=None):
    """Only a due item with a known baseline can be overdue for a restart."""
    return (stage != 'pool' and last is not None and (not due or day >= due)
            and (day - last).days >= BREAK_DAYS[stage])


def next_due(anchor, passed, *, stage=0, needs_variant=False, pass_dates=()):
    """After an independent pass. Stage 0 is the ordinary 1/3/7/14 cycle."""
    if stage == 'pool':
        return None
    if stage == 60:
        return None
    if stage == 30:
        return passed + timedelta(days=60)
    if stage != 0:
        raise ValueError('unknown ordinary stage')
    for offset in (1, 3, 7, 14):
        due = anchor + timedelta(days=offset)
        if due > passed:
            return due
    dates = {d for d in pass_dates if anchor <= d < passed} | {passed}
    return passed + timedelta(days=1 if needs_variant or len(dates) < 3 else 30)


def ordinary_day(before, day, results, *, needs_variant=False, pass_dates=()):
    """State = (anchor, stage, due). Replay from start of day."""
    anchor, stage, due = before
    evidence = set(results)
    if 'error' in evidence:
        return day, 0, day + timedelta(days=1)
    if stage == 'pool' or (due and day < due) or 'pass' not in evidence:
        return before
    dates = {d for d in pass_dates if anchor <= d < day}
    last = due - timedelta(days=stage) if stage in (30, 60) and due else max(dates, default=anchor)
    elapsed = (last - anchor).days
    phase = stage or (14 if elapsed >= 14 else 7 if elapsed >= 7 else 3 if elapsed >= 3 else 1)
    if interrupted(day, last, phase, due):
        return day, 0, day + timedelta(days=1)
    wait = needs_variant and 'variant' not in evidence
    following = next_due(anchor, day, stage=stage, needs_variant=wait, pass_dates=dates)
    if stage == 60:
        stage = 'pool'
    elif stage == 30:
        stage = 60
    elif (day - anchor).days >= 14 and following == day + timedelta(days=30):
        stage = 30
    return anchor, stage, following


def formula_day(before, day, results, *, core=True, needs_variant=False, last=None):
    """Recompute one formula from its state before this day."""
    step, streak, applied, due = before
    results = set(results)
    if 'error' in results:
        return 1, 0, False, day + timedelta(days=1)
    if step == 'pool':
        return before
    baseline = last if last is not None else (due - timedelta(days=step) if due else None)
    if interrupted(day, baseline, step, due):
        if 'recall' not in results:
            return before
        return 1, 1, False, day + timedelta(days=1)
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
    return step, streak, applied, day + timedelta(days=step)


def big_questions(items, chosen, left, big_ids):
    """Report indivisible mandatory tasks that need a user decision."""
    return [(key, cost, left) for key, priority, cost, *_ in items
            if key in big_ids and key not in chosen and priority <= 3
            and isinstance(cost, int) and cost > left]


def plan(items, issued=0, cap=120, level="normal", *, locked=(),
         approved_cap=None, optional_limit=2):
    """Minutes may be a mapping of independent question IDs to minutes.
    Returns leaf IDs. Give only unfinished questions on subsequent calls.
    """
    ceiling = 120 if approved_cap is None else approved_cap
    if (any(type(x) is not int or x < 0 for x in (issued, cap, ceiling, optional_limit))
            or issued > ceiling or optional_limit > 3):
        raise ValueError('invalid budget')
    left = max(0, min(ceiling, cap) - issued)
    items = list(items)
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

    def take(row):
        nonlocal left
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


def backlog(records, today):
    """Each record is (concept ID, original due date, consecutive skips)."""
    active = {}
    for key, due, skips in records:
        if due is None or due > today or (due == today and not skips):
            continue
        old, count = active.get(key, (due, 0))
        active[key] = min(due, old), max(count, skips)
    age = max(((today - d).days for d, _ in active.values()), default=0)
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
    path = ROOT / '.review-events.json'
    return json.loads(path.read_text(encoding='utf-8')) if path.exists() else {}


def signature(payload):
    return digest(json.dumps({k: v[1] for k, v in payload.items()}, sort_keys=True).encode())


def digest(data):
    return sha256(data).hexdigest()


def atomic(path, data):
    f = tempfile.NamedTemporaryFile(dir=ROOT, delete=False)
    try:
        with f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def commit(event, changes):
    """changes maps an existing filename to (bytes read before editing, revised bytes)."""
    if not changes or not isinstance(event, str) or not event.strip() or not set(changes) <= FILES:
        raise ValueError('check event and filenames')
    payload = {k: [digest(old), b64encode(new).decode()] for k, (old, new) in changes.items()}
    if QUEUE.exists():
        raise FileExistsError('retry pending batch first')
    previous = events().get(event)
    if previous:
        return {} if previous == signature(payload) else {'event': 'duplicate with different content'}
    with tempfile.NamedTemporaryFile(dir=ROOT, delete=False) as f:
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
        return {} if ledger[event] == signature(payload) else {'event': 'duplicate with different content'}
    errors = {}
    for name, (old, encoded) in payload.items():
        if name not in FILES:
            raise ValueError(name)
        path = ROOT / name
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
        atomic(ROOT / '.review-events.json', json.dumps(ledger, sort_keys=True).encode())
        QUEUE.unlink()
    return errors


if __name__ == '__main__':
    pending = retry()
    print(pending or 'No pending writes')
    raise SystemExit(bool(pending))
