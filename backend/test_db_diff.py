import copy,json,tempfile,unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from db_diff import field_differences,replay_pair,cached_diagnosis
from common import STORE,dump


class DBDiffTests(unittest.TestCase):
    def test_nested_field_differences_and_missing_vs_null(self):
        expected={"orders":{"#W1":{"status":"cancelled","reason":None,"items":[1,2]}},"a":None}
        actual={"orders":{"#W1":{"status":"pending","reason":"wrong","items":[1]}},"extra":3}
        rows,truncated=field_differences(expected,actual)
        self.assertEqual(len(rows),5)
        self.assertFalse(truncated)
        absent=next(r for r in rows if r['path']=='$["a"]')
        self.assertTrue(absent['expected_exists'])
        self.assertFalse(absent['actual_exists'])
        self.assertEqual(absent['expected'],None)

    def test_types_limits_and_unchanged(self):
        rows,_=field_differences({"a":True},{"a":1})
        self.assertEqual(rows[0]['kind'],'type_changed')
        self.assertEqual(field_differences({"a":[1]},{"a":[1]}),([],False))
        rows,truncated=field_differences([1,2,3],[4,5,6],limit=1)
        self.assertEqual(len(rows),1);self.assertTrue(truncated)

    def test_passing_db_never_replays_even_when_reward_failed(self):
        with tempfile.TemporaryDirectory(prefix='db-diff-unit-',dir=STORE) as name:
            root=Path(name)
            self.assertTrue(root.resolve().is_relative_to(STORE.resolve()))
            dump(root/'case__0.result.json',dict(task_id='case',reward_info=dict(reward=0,db_check=dict(db_match=True))))
            with patch('db_diff.diagnose') as replay:
                result=cached_diagnosis(root,'case__0')
                self.assertEqual(result['status'],'skipped')
                replay.assert_not_called()
            self.assertFalse(list(root.glob('*.db-diff.json')))
            with self.assertRaises(KeyError):cached_diagnosis(root,'../../unknown')

    def test_replay_isolation_initial_state_and_reference_warnings(self):
        baseline={"x":0}
        instances=[]
        class FakeDB:
            def __init__(self):self.value=copy.deepcopy(baseline)
            def model_dump(self,**kwargs):return copy.deepcopy(self.value)
        class FakeEnv:
            def __init__(self,**kwargs):
                self.tools=SimpleNamespace(db=FakeDB());self.user_tools=None;instances.append(self)
            def set_state(self,**kwargs):
                assert kwargs['strict'] is True
                self.tools.db.value['x']=kwargs['initialization_data']['x']
                for message in kwargs['message_history']:self.tools.db.value['x']=message['x']
            def make_tool_call(self,tool_name,requestor,**arguments):
                if tool_name=='error':raise ValueError('reference failure')
                self.tools.db.value['x']=arguments['x']
            def get_db_hash(self):return json.dumps(self.tools.db.value)
            def get_user_db_hash(self):return None
        actions=[SimpleNamespace(name='error',requestor='assistant',arguments={},action_id='0'),
                 SimpleNamespace(name='write',requestor='assistant',arguments={'x':3},action_id='1')]
        state=SimpleNamespace(initialization_data={'x':1},initialization_actions=None,message_history=[])
        task=SimpleNamespace(initial_state=state,evaluation_criteria=SimpleNamespace(actions=actions))
        expected,actual,hashes,warnings=replay_pair(FakeEnv,task,[{'x':2}])
        self.assertEqual(expected['agent_db']['x'],3)
        self.assertEqual(actual['agent_db']['x'],2)
        self.assertEqual(baseline['x'],0)
        self.assertEqual(len(warnings),1)
        self.assertIsNot(instances[0].tools.db,instances[1].tools.db)


if __name__=='__main__':unittest.main()
