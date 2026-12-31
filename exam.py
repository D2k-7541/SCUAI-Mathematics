"""Read-only exam overlay. Dates and evidence live in the local archive."""
import json
from datetime import date, timedelta

PREFIX = '备考配置：'
EVIDENCE = '应试证据：'


def configs(memory):
    rows = []
    for line in memory.splitlines():
        if not line.startswith(PREFIX):
            continue
        item = json.loads(line[len(PREFIX):])
        start, end = (date.fromisoformat(item[k]) for k in ('start','exam'))
        if start > end or not item['scope'].strip() or not item['id'].strip():
            raise ValueError('核对备考编号、日期及范围')
        if type(item['cap']) is not int or not 0 < item['cap'] <= 120:
            raise ValueError('核对备考分钟')
        for key in ('sources','topics'):
            if not isinstance(item[key],list) or not all(isinstance(v,str) and v.strip() for v in item[key]):
                raise ValueError('核对题源与速学考点')
        if any(r['id']==item['id'] or not (end<r['start'] or start>r['exam']) for r in rows):
            raise ValueError('考试重复或日期重叠，先合并计划')
        rows.append(dict(item,start=start,exam=end))
    return sorted(rows,key=lambda r:r['start'])


def phase(memory, day, completed, rest):
    eligible = [r for r in configs(memory) if r['start']<=day]
    if not eligible:
        return None
    row = eligible[-1]
    end = row['exam']
    sprint = day<=end
    count = len({d for d in completed if end<d<day and d not in rest})
    if not sprint and count>=3:
        return None
    return dict(id=row['id'],phase='sprint' if sprint else 'reentry',
                cap=row['cap'] if sprint else (60,90,120)[count],
                step=0 if sprint else count+1,scope=row['scope'],sources=row['sources'],
                pause_assessment=sprint,exam=end.isoformat(),topics=row['topics'])


def credit(memory, day, last, due, rest, threshold, point):
    """Only days on which a due review could be displaced. Never move due dates."""
    if not due:
        return 0
    # No implicit grace for an unrelated omission during the same period.
    delayed = set()
    for line in memory.splitlines():
        if line.startswith('备考顺延：'):
            event=json.loads(line.split('：',1)[1])
            if event['point']==point and event['due']==due.isoformat():
                delayed.add(date.fromisoformat(event['day']))
    total = 0
    for row in configs(memory):
        first=max(row['start'],due,last+timedelta(days=1))
        stop=min(day,row['exam']+timedelta(days=1))
        if first>=stop:
            continue
        prior_grace=int(any(last<d<first for d in rest))
        if (first-last).days-prior_grace-total>=threshold:
            continue
        total+=sum(first<=d<stop and d not in rest for d in delayed)
    return total

def transfer(events, learned):
    """One decision per original attempt and point. Pass formal rows to existing grading once."""
    unique = {}
    out = {'formal':[], 'fast':[], 'guided':[]}
    for e in events:
        key = (e['id'], e['point'])
        if not all(isinstance(v,str) and v.strip() for v in key):
            raise ValueError('需要原作答编号和考点')
        if key in unique:
            if unique[key]!=e:
                raise ValueError('同一作答有冲突，先核对')
            continue
        unique[key]=e
        channel = ('fast' if e['point'] not in learned else
                   'formal' if e.get('independent') is True and not e.get('hint')
                   and e.get('result') in ('pass','error') else 'guided')
        out[channel].append(e)
    return out


def backlog_guard(memory, day, rest, records, alert):
    """Derive today's window from the existing archive, without advancing it."""
    rows = [r for r in configs(memory) if r['start']<=day]
    if not rows:
        return None
    row = rows[-1]
    end = row['exam']
    raw = next((s.split('：',1)[1] for s in memory.splitlines() if s.startswith('正式复习完成日期') and '：' in s), '无')
    done = set() if raw.strip()=='无' else {date.fromisoformat(d.strip()) for d in raw.split(',')}
    used = sum(end<d<day and d not in rest for d in done)
    if used>=7:
        return None
    sprint = day<=end
    def late(d, skips):
        return d<=day and (skips or (day-d).days>sum(d<r<=day for r in rest))
    pool = [p for p,(d,n) in records.items() if d<=end and late(d,n)]
    pool.sort(key=lambda p:(records[p][0],-records[p][1],p))
    remaining = 7-used
    quota = len(pool) if sprint else (len(pool)+remaining-1)//remaining
    if day in rest:
        quota = 0
    groups = {}
    if alert['level']!='normal':
        for p in pool[:quota]:
            section=p.split()[0].split('-')[0]
            groups.setdefault(section,[]).append(p)
    return dict(groups=groups,exam=row['id'],window='sprint' if sprint else 'catchup',
                day=0 if sprint else used+1,alert=alert,points=pool,
                target=quota,group_similar=alert['level']!='normal')


def merge_nodes(nodes):
    """Same point only. Keep the original deadline, strictest priority and longest estimate."""
    merged = {}
    for point,priority,minutes,skips,due,repeats in nodes:
        if not point or type(minutes) is not int or minutes<=0 or priority not in range(6):
            raise ValueError('核对独立考点与估时')
        if point in merged:
            _,p,m,s,d,r=merged[point]
            priority,minutes,skips,due,repeats=min(p,priority),max(m,minutes),max(s,skips),min(d,due),max(r,repeats)
        merged[point]=(point,priority,minutes,skips,due,repeats)
    return list(merged.values())

