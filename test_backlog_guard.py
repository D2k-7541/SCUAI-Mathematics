import unittest
from datetime import date,timedelta
import review
import exam

start=date(2030,5,1)
end=date(2030,5,5)
mem='备考配置：{"id":"mock","start":"2030-05-01","exam":"2030-05-05","cap":45,"scope":"A1","sources":[],"topics":[]}\n正式复习完成日期：'
D=timedelta(days=1)
def sample(done=(),day=end+D,rest=()):
    text=mem+(','.join(map(str,done)) or '无')
    records={f'1.4 {i:02}':(start,2) for i in range(21)}
    records['2.1 新项']=(end+D,0)
    alert=review.backlog([(p,*r) for p,r in records.items()],day,rest=rest)
    return exam.backlog_guard(text,day,rest,records,alert)

class GuardTests(unittest.TestCase):
    def test_scope(self):
        self.assertIsNone(sample(day=start-D))
        self.assertEqual(sample(day=end)['window'],'sprint')
        self.assertEqual(sample()['target'],3)
        self.assertEqual(len(sample()['groups']['1.4']),3)
        self.assertNotIn('2.1 新项',sample(day=end+3*D)['points'])
    def test_recovery(self):
        done=[end+i*D for i in range(1,8)]
        self.assertIsNone(sample(done,end+8*D))
        self.assertEqual(sample(done,end+8*D,done[:1])['day'],7)
        self.assertEqual(sample(done*2,end+4*D)['day'],4)
        self.assertEqual(sample(rest=[end+D])['target'],0)
    def test_budget(self):
        guard=sample()
        policy=dict(mode='normal',cap=60,backlog_guard=guard)
        rows=[(p,3,5,2,start,0) for p in guard['points']]
        chosen,waiting,left=review.plan(rows+rows,policy=policy)
        self.assertEqual((len(chosen),len(waiting),left),(3,18,45))
        self.assertEqual(review.plan(rows,issued=56,policy=policy,approved_cap=180,cap=180)[0],[])
        self.assertEqual(review.plan(rows,policy=dict(policy,mode='rest'))[0],[])
        with self.assertRaises(ValueError):
            review.plan(rows,issued=59,locked=[rows[-1][0]],policy=policy)
    def test_mapped(self):
        rows=[('q1',3,5,2,start,0),('q2',3,5,2,start,0)]
        ctx=dict(mode='normal',cap=90,backlog_guard=sample())
        p={'q1':'1.4 19','q2':'2.1 新项'}
        self.assertEqual(review.plan(rows,policy=ctx,point_map=p)[0],['q2'])
        self.assertEqual(review.plan(rows,locked=['q1'],policy=ctx,point_map=p)[0],['q1','q2'])
    def test_merge(self):
        self.assertEqual(exam.merge_nodes([('A',3,6,1,start,0),('A',2,2,3,end,2)]),
                         [('A',2,6,3,start,2)])
        self.assertEqual(review.backlog([('A',end,0)],end)['count'],0)

    def test_no_formula_flood(self):
        guard=sample()
        rows=[(p,0,1,0,start,0) for p in guard['points']]
        policy=dict(mode='normal',cap=60,backlog_guard=guard)
        self.assertEqual(len(review.plan(rows,policy=policy)[0]),3)
        self.assertEqual(review.plan(rows[3:],policy=policy,issued=3)[0],[])

