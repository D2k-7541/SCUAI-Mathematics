import unittest
import tempfile
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
import review as r

D = date(2030,1,1)


class RestTests(unittest.TestCase):
    def test_shift_table(self):
        table = ("| 章节与考点 | 最近证据 | 下次检查 | 下次日期 | 排期起点 |\n"
                 "|---|---|---|---|---|\n"
                 "| A | X | 1 | 2029-12-31 | 2029-12-30 |\n\n"
                 "| B | Y | 2 | 2030-01-01 | 2029-12-30 |\n"
                 "## 历史 2030-01-01\n")
        revised, changes = r.shift_schedule(table, set(), {D})
        self.assertEqual(changes, {'B': (D, D+timedelta(1))})
        self.assertEqual(r.shift_schedule(revised, {D}, {D}), (revised, {}))
        self.assertEqual(r.shift_schedule(revised, {D}, set())[0], table)
        self.assertIn('历史 2030-01-01', revised)

    def test_calendar(self):
        rest = r.rest_dates("完全休息日期：2030-01-02..2030-01-04,2030-01-03")
        self.assertEqual(len(rest), 3)
        self.assertEqual(r.move_due(D, (), rest), D)
        due = r.move_due(D+timedelta(1), (), rest)
        self.assertEqual(due, D+timedelta(4))
        self.assertEqual(r.move_due(due, rest, rest), due)
        self.assertEqual(r.move_due(due, rest, ()), D+timedelta(1))
        self.assertEqual(r.move_due(due, (), rest, since=due), due)
        with self.assertRaises(ValueError):
            r.rest_dates('完全休息日期：2030-01-05..2030-01-04')

    def test_single_grace(self):
        rest = {D+timedelta(i) for i in (1, 2, 4)}
        self.assertFalse(r.interrupted(D+timedelta(5), D, 1, rest=rest))
        self.assertTrue(r.interrupted(D+timedelta(6), D, 1, rest=rest))
        self.assertTrue(r.interrupted(D+timedelta(10), D+timedelta(5), 1, rest=rest))
        self.assertFalse(r.interrupted(D+timedelta(6), D, 1, D+timedelta(7), rest=rest))

    def test_review(self):
        rest = {D+timedelta(1)}
        due = D+timedelta(2)
        s = (D, 0, due)
        f = (1, 2, False, due)
        self.assertEqual(r.ordinary_day(s, D+timedelta(1), ['error'], rest=rest), s)
        self.assertEqual(r.formula_day(f, D+timedelta(1), ['error'], rest=rest), f)
        self.assertEqual(r.ordinary_day(s, due, ['pass'], rest=rest)[2], D+timedelta(4))
        self.assertEqual(r.formula_day(f, due, ['recall'], rest=rest), (3,0,False,D+timedelta(5)))
        self.assertEqual(r.formula_day(f, D, ['error'], rest=rest)[3], due)
        self.assertEqual(r.ordinary_day(s, D, ['error'], rest=rest)[2], due)

    def test_long_break(self):
        rest = {D+timedelta(i) for i in range(1,8)}
        due = D+timedelta(8)
        f = (1,2,False,due)
        self.assertEqual(r.formula_day(f, due, [], rest=rest), f)
        self.assertEqual(r.formula_day(f, due, ['recall'], rest=rest), (1,1,False,due+timedelta(1)))
        self.assertEqual(r.ordinary_day((D,0,due), due, ['pass'], rest=rest), (due,0,due+timedelta(1)))
        self.assertEqual(r.next_due(D, D+timedelta(14), stage=30, rest=rest), D+timedelta(74))

    def test_capacity(self):
        for n, limits in [(1,[120]),(2,[90,120]),(3,[90,120]),(4,[75,90,120]),
                          (6,[75,90,120]),(7,[60,75,90,120]),(14,[60,75,90,120])]:
            rest = {D-timedelta(i+1) for i in range(n)}
            self.assertEqual(r.recovery(D,rest)['warmup'], n in (2,3))
            self.assertEqual(r.recovery(D,rest)['recent'], min(6,n))
            done = []
            for i, cap in enumerate(limits):
                day = D+timedelta(i)
                self.assertEqual(r.recovery(day,rest,done)['cap'], cap)
                done.append(day)

    def test_plan(self):
        items = [('q',1,12,0,D,0),('extra',5,2,0,D,0)]
        self.assertEqual(r.plan(items, locked=['q'],policy=r.recovery(D,{D})), ([],[],0))
        policy = r.recovery(D,(),light=True,minutes=20)
        self.assertEqual(r.plan(items,issued=5,policy=policy), (['q'],[],3))
        self.assertEqual(r.recovery(D,(),light=True)['cap'],30)
        self.assertEqual(r.recovery(D,(),light=True,minutes=8)['cap'],8)

    def test_backlog(self):
        rows = [('q',D,0),('old',D-timedelta(2),1)]
        rest = {D+timedelta(1),D+timedelta(2)}
        self.assertEqual(r.backlog(rows,D),r.backlog(rows,D+timedelta(2),rest=rest))
        self.assertEqual(r.backlog(rows,D+timedelta(3),rest=rest)['days'],3)


    def test_universal_template(self):
        template = (Path(__file__).parent / 'templates' / 'FORMULAS.md').read_text(encoding='utf8')
        lines = template.splitlines()
        for i in range(len(lines) - 1, 0, -1):
            if lines[i].startswith('| 编号 | 公式与条件 |'):
                lines.insert(i+2, '| A | x | 是 | 每日 | 0 | 2029-12-31 | 2030-01-01 | 待测 |')
            if lines[i].startswith('| 考点编号与章节 |'):
                lines.insert(i+2, '| B | 证据 | 待测 | 2030-01-01 | 2029-12-31 | 0 |')
        table = '\n'.join(lines)
        new, changes = r.shift_schedule(table, set(), {D})
        self.assertEqual(set(changes), {'A', 'B'})
        self.assertEqual(new, table.replace('2030-01-01', '2030-01-02'))


class ReviewTests(unittest.TestCase):
    def test_ordinary_long_term(self):
        def after(n):
            return D + timedelta(n)
        s = (D, 0, after(1))
        dates = []
        for n, m in [(1,3),(3,7),(7,14)]:
            s = r.ordinary_day(s, after(n), ['pass'], pass_dates=dates)
            dates.append(after(n))
            self.assertEqual(s[2], after(m))
        self.assertEqual(r.ordinary_day(s, after(14), ['pass'], needs_variant=True, pass_dates=dates)[2], after(15))
        s = r.ordinary_day(s, after(15), ['pass','variant'], needs_variant=True, pass_dates=dates)
        self.assertEqual(s, (D, 30, after(45)))
        self.assertEqual(r.ordinary_day(s, after(44), ['pass']), s)
        s = r.ordinary_day(s, after(51), ['pass'])
        self.assertEqual(s, (D, 60, after(111)))
        s = r.ordinary_day(s, after(111), ['pass'])
        self.assertEqual(s, (D, 'pool', None))
        self.assertEqual(r.ordinary_day(s, after(113), ['slip']), s)
        self.assertEqual(r.ordinary_day(s, after(114), ['pass','error']), (after(114),0,after(115)))

    def test_formula_long_term(self):
        s = (1,0,False,D)
        for step in [1,1,3,3,3,7,7,14,14,30,60,60,60]:
            day = s[3]
            s = r.formula_day(s,day,['recall','application'])
            self.assertEqual((s[0],s[3]),(step,day+timedelta(step)))
        other = r.formula_day(s,s[3],['recall'],core=False)
        self.assertEqual(other,('pool',0,False,None))
        self.assertEqual(r.formula_day(other,D,['error'],core=False),(1,0,False,D+timedelta(1)))
        self.assertEqual(r.formula_day(s,s[3],['error','recall'])[0],1)
        self.assertEqual(r.formula_day((14,1,False,D),D,['recall'])[0],14)
        self.assertEqual(r.formula_day((14,1,True,D),D,['recall'],needs_variant=True)[0],14)
        self.assertEqual(r.formula_day((14,1,True,D),D,['recall','variant'],needs_variant=True)[0],30)
        self.assertEqual(r.formula_day(s,s[3],['slip']),s)

    def test_restart(self):
        def day(i):
            return D + timedelta(i)
        for step, threshold in [(1,5),(3,5),(7,10),(14,21),(30,45),(60,90)]:
            self.assertFalse(r.interrupted(day(threshold-1),D,step))
            self.assertTrue(r.interrupted(day(threshold),D,step))
            state = (step,1,False,day(step))
            self.assertEqual(r.formula_day(state,day(threshold),['recall']),
                             (1,1,False,day(threshold+1)))
            self.assertEqual(r.formula_day(state,day(threshold),[]),state)
        s = (D,0,day(7))
        self.assertEqual(r.ordinary_day(s,day(8),['pass'],pass_dates=[day(1),day(3)]),
                         (day(8),0,day(9)))
        self.assertEqual(r.ordinary_day(s,day(7),['pass'],pass_dates=[day(1),day(3)])[2],day(14))
        self.assertEqual(r.ordinary_day((D,0,day(1)),day(15),['pass']),(day(15),0,day(16)))
        self.assertEqual(r.ordinary_day((D,0,day(14)),day(14),['pass'],pass_dates=[day(7)]*3)[1],0)
        self.assertFalse(r.interrupted(day(120),D,'pool'))
        for phase,limit in [(30,45),(60,90)]:
            state = (D,phase,day(100+phase))
            self.assertEqual(r.ordinary_day(state,day(100+limit),['pass']),(day(100+limit),0,day(101+limit)))

    def test_lock_and_optional(self):
        tasks = [('formula',0,15,0,D,0),('proof',0,30,3,D,1),('new',1,10,0,D,0)]
        chosen,skip,left = r.plan(tasks,issued=80)
        self.assertEqual(r.big_questions(tasks,chosen,left,['proof']),[('proof',30,15)])
        self.assertEqual(r.plan(tasks,issued=80,locked=['proof'])[0][0],'proof')
        with self.assertRaises(ValueError):
            r.plan(tasks,issued=100,locked=['proof'])
        self.assertEqual(r.plan(tasks,cap=135,issued=80,approved_cap=135)[2],0)
        opt = [(i,5,5,0,D,0) for i in range(5)]
        self.assertEqual(r.plan(opt)[:2],([0,1],[]))
        self.assertEqual(r.plan(opt,optional_limit=3)[0],[0,1,2])
        self.assertEqual(r.plan(opt,level='yellow')[:2],([],[]))

    def test_plan(self):
        tasks = [('formula',0,15,0,D,0),('urgent',0,25,0,D,1),
                 ('new',1,{'a':8,'b':22},0,D,0),('proof',2,15,0,D,0),
                 ('due',3,{'c':12,'d':3},0,D,0)]
        self.assertEqual(r.plan(tasks)[2],20)
        self.assertEqual(r.plan(tasks,80),(['formula','a','proof'],['urgent','b','c','d'],2))
        costs = dict(formula=15,urgent=25,a=8,b=22,proof=15,c=12,d=3)
        for used in range(121):
            yes,no,left = r.plan(tasks,used)
            self.assertEqual(len(set(yes+no)),len(costs))
            self.assertEqual(sum(costs[k] for k in yes)+left+used,120)
            self.assertTrue(all(costs[k]>left for k in no))
        self.assertEqual(r.plan(tasks,80,60)[0],[])
        self.assertEqual(r.plan([('formula',0,10,0,D,0),('old',3,10,2,D,0),
                                ('new',1,10,0,D,0),('other',0,10,0,D,0)],90)[0],
                         ['formula','old','new'])

    def test_alert(self):
        self.assertEqual(r.backlog([('a',D,0),('b',D+timedelta(1),3)],D)['count'],0)
        for n,age,skips,level in [(4,2,1,'normal'),(5,1,0,'yellow'),(1,3,0,'yellow'),
                                  (1,0,2,'yellow'),(1,0,3,'red'),(10,1,0,'red'),(1,7,0,'red')]:
            data=[(i,D-timedelta(age),skips) for i in range(n)]
            self.assertEqual(r.backlog(data*2,D),dict(count=n,days=age,skips=skips,level=level))
        optional=[('sample',4,5,0,D,0),('extra',5,5,0,D,0)]
        self.assertEqual(r.plan(optional, level='red')[0],[])
        self.assertEqual(r.plan(optional, level='yellow')[0],['sample'])

    def test_chapters(self):
        self.assertIsNone(r.cross_exam([1,1]))
        self.assertEqual(r.cross_exam([1,2,2]),(1,2))
        self.assertIsNone(r.cross_exam([1,2,3],[(1,2)]))
        self.assertEqual(r.cross_exam([1,2,3,4],[(1,2)]),(3,4))

    def test_event(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(r,'ROOT',Path(tmp)), patch.object(r,'QUEUE',Path(tmp)/'queue'):
            f=r.ROOT/'MEMORY.md'
            f.write_bytes(b'0')
            change={f.name:(b'0',b'1')}
            self.assertFalse(r.commit('A',change))
            self.assertFalse(r.commit('A',change))
            self.assertTrue(r.commit('A',{f.name:(b'1',b'2')}))
            self.assertEqual(f.read_bytes(),b'1')
            self.assertTrue(r.commit('B',change | {f.name:(b'stale',b'3')}))
            self.assertTrue(r.QUEUE.exists())
            self.assertFalse(r.retry({f.name:(b'1',b'3')}))
            self.assertFalse(r.commit('A',change))
            self.assertEqual(f.read_bytes(),b'3')
            original=r.atomic
            def fail(path,data):
                if path.name=='.review-events.json':
                    raise PermissionError()
                original(path,data)
            with patch.object(r,'atomic',fail), self.assertRaises(PermissionError):
                r.commit('C',{f.name:(b'3',b'4')})
            self.assertTrue(r.QUEUE.exists())
            self.assertFalse(r.retry())
            self.assertEqual(set(r.events()),{'A','B','C'})
            self.assertFalse(r.QUEUE.exists())


if __name__ == '__main__':
    unittest.main()
