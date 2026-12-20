import unittest
import tempfile
from datetime import date,timedelta
from pathlib import Path
from unittest.mock import patch
import review as r

D = date(2030,1,1)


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
