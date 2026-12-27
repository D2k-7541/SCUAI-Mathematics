"""Optional college-side adapter. Reads only its own timetable and school breaks."""
import argparse
from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import tempfile

ROOT = Path(__file__).resolve().parent
STATES = ('received', 'partial', 'done', 'blocked')


def check(ok, message):
    if not ok:
        raise ValueError(message)


def plain(path):
    check(not path.is_symlink() and path.absolute() == path.resolve(), '拒绝链接')
    return path


def data(path):
    with plain(path).open('rb') as f:
        raw = f.read(65537)
    check(len(raw) <= 65536, '文件过大')
    return raw


def breaks(root, college):
    p = plain(root/'BREAK.local.json')
    if not p.exists():
        return set()
    b = json.loads(data(p))
    check(set(b) == {'college','days','version'} and b['college']==college and
          b['version']==1 and type(b['days']) is list, '校历不匹配')
    days = {date.fromisoformat(x) for x in b['days']}
    check(sorted(d.isoformat() for d in days)==b['days'], '校历日期异常')
    return days


def order(root, college, day):
    path = plain(root/'TODAY.json')
    if not path.exists():
        return None
    stamp = path.stat().st_mtime_ns
    raw = data(path)
    o = json.loads(raw)
    check(stamp == path.stat().st_mtime_ns and o['college']==college and o['version']==1, '请重读课表')
    if o['date'] != day:
        return None
    return hashlib.sha256(raw + str(stamp).encode()).hexdigest()[:24]


def receipt(root, college, day, ref):
    if not ref:
        return 'unassigned'
    p = plain(root/('ACK-'+day+'.local.json'))
    if not p.exists():
        return 'pending'
    a = json.loads(data(p))
    check(a['college']==college and a['date']==day and a['state'] in STATES, '回执异常')
    return a['state'] if a['ref']==ref else 'pending'


def run(root, college, state=None, ref=None):
    day = date.today().isoformat()
    rest = sorted(d.isoformat() for d in breaks(root, college))
    active = order(root, college, day)
    before = receipt(root, college, day, active)
    if state:
        check(active and active==ref and state in STATES, '课表已变或不存在，请重新核对编号')
        check(state not in ('partial','done') or json.loads(data(root/'TODAY.json'))['tasks'],
              '零任务不可记完成')
        check(day not in rest or state=='blocked', '全校休息中')
        check(before!='done' or state=='done', '完成状态不可降级')
        check(before not in ('partial','blocked') or state!='received', '不能用已收覆盖进度')
        dest = plain(root/('ACK-'+day+'.local.json'))
        marker = plain(root/'TODAY.lock')
        marker.touch(exist_ok=False)
        temp = None
        try:
            check(order(root,college,day)==ref and receipt(root,college,day,ref)==before
                  and date.today().isoformat()==day, '课表或回执已变')
            check(date.today() not in breaks(root,college) or state=='blocked', '全校休息中')
            with tempfile.NamedTemporaryFile(dir=root,delete=False) as f:
                temp = Path(f.name)
                f.write(json.dumps(dict(college=college,date=day,ref=ref,state=state,
                       updated=datetime.now().astimezone().isoformat())).encode())
            os.replace(temp,dest)
            check(receipt(root,college,day,ref)==state, '回执核对失败')
        finally:
            if temp:
                temp.unlink(missing_ok=True)
            marker.unlink()
    return dict(date=day,ref=active,state=state or before,rest_today=day in rest,school_breaks=rest)


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('college')
    parser.add_argument('state',nargs='?',choices=STATES)
    parser.add_argument('ref',nargs='?')
    args=parser.parse_args()
    check(json.loads(data(ROOT/'STATUS.json'))['college']==args.college,'学院不匹配')
    print(json.dumps(run(ROOT,args.college,args.state,args.ref),ensure_ascii=False))
