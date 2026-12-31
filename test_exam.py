import unittest
import exam
import campus
import review
from unittest.mock import patch
from test_backlog_guard import start, end, D, mem

M = mem + '无'

class ExamTests(unittest.TestCase):
    def test_config(self):
        self.assertIsNone(exam.phase('', start, [], []))
        for text in (M+'\n'+M, M.replace('45','121'), M.replace('05-01','05-06')):
            with self.assertRaises(ValueError):
                exam.configs(text)

    def test_steps(self):
        self.assertTrue(exam.phase(M,end,[],[])['pause_assessment'])
        days=[end+i*D for i in range(1,5)]
        self.assertEqual([exam.phase(M,d,days,[])['cap'] for d in days[:3]],[60,90,120])
        self.assertIsNone(exam.phase(M,days[3],days,[]))
        self.assertEqual(exam.phase(M,days[3],days,days[:1])['cap'],120)

    def test_credit(self):
        record='\n备考顺延：{"point":"F","due":"2030-05-01","day":"2030-05-02"}'
        def credit(p,rest=(),threshold=5):
            return exam.credit(M+record*2,end,start-D,start,rest,threshold,p)
        self.assertEqual(credit('F'),1)
        self.assertEqual(credit('G'),0)
        self.assertEqual(credit('F',[start+D]),0)
        self.assertEqual(credit('F',threshold=1),0)

    def test_evidence(self):
        a=dict(id='Q',point='F',independent=True,result='pass')
        b=dict(a,point='G')
        c=dict(a,id='R',hint=True)
        self.assertEqual(exam.transfer([a,a,b,c],{'F'}),dict(formal=[a],fast=[b],guided=[c]))
        with self.assertRaises(ValueError):
            exam.transfer([a,dict(a,result='error')],{'F'})

    def test_budget(self):
        blank=(review.ROOT/'templates'/'MEMORY.md').read_text('utf8')
        with patch.object(campus,'_school_breaks',return_value=set()):
            policy=campus._local(blank+'\n'+M.splitlines()[0],start)[1]
            self.assertEqual(policy['cap'],45)
            self.assertNotIn('exam',campus._local(blank,start)[1])
