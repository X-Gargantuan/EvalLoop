import json,os,tempfile,time,unittest
from pathlib import Path
from unittest.mock import patch
from common import STORE,read,dump
from db_analyst import build_context,DBFailureAnalyst,validate_analysis,start_analysis,read_analysis


def fixture():
    task=dict(user_scenario=dict(instructions=dict(reason_for_call="取消订单")),evaluation_criteria=dict(actions=[dict(name="cancel_pending_order",arguments=dict(order_id="#W1",reason="no longer needed"))]))
    run=dict(task_id="38",policy="取消原因只能使用业务允许的枚举。",raw_data="SHOULD_NOT_APPEAR",messages=[
        dict(role="user",content="不再需要了，请取消订单",raw_data="SECRET_REASONING"),
        dict(role="assistant",tool_calls=[dict(id="c1",name="cancel_pending_order",arguments=dict(order_id="#W1",reason="ordered by mistake"))]),
        dict(role="tool",id="c1",error=False,content='{"order_id":"#W1","status":"cancelled","cancel_reason":"ordered by mistake"}')],
        reward_info=dict(reward=0,db_check=dict(db_match=False)))
    diff=dict(status="complete",strict_replay=True,recorded_context_verified=True,differences=[dict(path='orders["#W1"].cancel_reason',expected="no longer needed",actual="ordered by mistake")])
    context=build_context(dict(domain="retail",language="zh"),task,run,diff)
    result=dict(conclusion="订单已取消，但记录的取消原因与参考终态不同。",conclusion_evidence_ids=["D1"],
        causes=[dict(title="取消原因参数不一致",explanation="实际调用使用ordered by mistake，而参考为no longer needed。",certainty="observed",evidence_ids=["D1","T1","R1"])],
        suggestions=[dict(action="调用前核对用户表达与原因枚举。",evidence_ids=["M1","T1"])],limitations=[])
    return task,run,diff,context,result


class AnalystTests(unittest.TestCase):
    def test_own_context_has_evidence_but_not_raw_reasoning(self):
        _,run,_,context,_=fixture()
        text=json.dumps(context,ensure_ascii=False)
        self.assertNotIn("SHOULD_NOT_APPEAR",text);self.assertNotIn("SECRET_REASONING",text)
        self.assertEqual({e['id'] for e in context['evidence']},{'D1','R1','T1','M1','P1'})
        self.assertIn('raw_data',run)

    def test_single_independent_call_schema_usage_and_prices(self):
        _,_,_,context,result=fixture();calls=[]
        def complete(**kwargs):
            calls.append(kwargs)
            return dict(model='mock',choices=[dict(message=dict(content=json.dumps(result,ensure_ascii=False)))],usage=dict(prompt_tokens=100,completion_tokens=50))
        output=DBFailureAnalyst('mock/model',dict(input=2,output=4),complete).analyze(context)
        self.assertEqual(output['status'],'complete');self.assertEqual(len(calls),1)
        self.assertEqual([m['role'] for m in calls[0]['messages']],['system','user'])
        self.assertNotIn('tools',calls[0]);self.assertEqual(calls[0]['num_retries'],0)
        self.assertAlmostEqual(output['cost_usd'],.0004)
        self.assertEqual(output['usage']['prompt_tokens'],100)

    def test_invalid_references_rejected_with_usage_retained(self):
        _,_,_,context,result=fixture();result['causes'][0]['evidence_ids']=['T999']
        with self.assertRaises(ValueError):validate_analysis(result,context)
        def complete(**kwargs):return dict(choices=[dict(message=dict(content=json.dumps(result)))],usage=dict(prompt_tokens=1,completion_tokens=2))
        output=DBFailureAnalyst('mock',completion=complete).analyze(context)
        self.assertEqual(output['status'],'invalid');self.assertEqual(output['usage']['completion_tokens'],2)

    def test_length_finish_is_truncation_not_generic_json_error(self):
        _,_,_,context,_=fixture();calls=[]
        def complete(**kwargs):
            calls.append(kwargs)
            return dict(choices=[dict(finish_reason='length',message=dict(content='{"conclusion":"没写完'))],usage=dict(prompt_tokens=100,completion_tokens=8192,completion_tokens_details=dict(reasoning_tokens=7500)))
        output=DBFailureAnalyst('mock',completion=complete).analyze(context)
        self.assertEqual(output['error_kind'],'output_truncated')
        self.assertEqual(output['finish_reason'],'length')
        self.assertEqual(output['reasoning_tokens'],7500)
        self.assertEqual(calls[0]['max_tokens'],8192)
        self.assertEqual(len(calls),1)
        self.assertNotIn('Unterminated',output['reason'])

    def test_legacy_budget_exhaustion_has_friendly_reason(self):
        _,_,_,context,_=fixture()
        prepared=dict(status='ready',context=context,model='deepseek/deepseek-flash',config={},context_hash='ctx',prompt_hash='prm')
        with tempfile.TemporaryDirectory(prefix='analyst-unit-',dir=STORE) as name:
            root=Path(name);self.assertTrue(root.resolve().is_relative_to(STORE.resolve()))
            dump(root/'53__0.db-analysis.json',dict(status='invalid',context_hash='ctx',prompt_hash='prm',request=dict(max_tokens=3000),usage=dict(completion_tokens=3000),reason='Unterminated string'))
            with patch('db_analyst.prepare',return_value=prepared):
                record=read_analysis(root,'53__0')['record']
                self.assertEqual(record['error_kind'],'output_truncated')
                self.assertIn('3000',record['reason'])
                self.assertIn('未保存停止原因',record['reason'])

    def test_budget_and_missing_version_limitations(self):
        task,run,diff,_,result=fixture();diff['recorded_context_verified']=False
        context=build_context({},task,run,diff,limit=200)
        self.assertTrue(context['coverage']['omitted_ids'])
        _,_,_,context,_=fixture();context['coverage']['complete']=False;context['replay']['version_verified']=False
        self.assertEqual(len(validate_analysis(result,context)['limitations']),2)

    def test_background_cache_dedup_and_read_has_no_model_call(self):
        _,_,_,context,result=fixture()
        prepared=dict(status='ready',context=context,model='deepseek/deepseek-flash',config={},context_hash='context',prompt_hash='prompt')
        with tempfile.TemporaryDirectory(prefix='analyst-unit-',dir=STORE) as name:
            root=Path(name);self.assertTrue(root.resolve().is_relative_to(STORE.resolve()))
            with patch('db_analyst.prepare',return_value=prepared),patch.dict(os.environ,{'DEEPSEEK_API_KEY':'offline-test'}),patch.object(DBFailureAnalyst,'analyze',return_value=dict(status='complete',analysis=result,usage=dict(prompt_tokens=1,completion_tokens=1))) as model:
                self.assertEqual(read_analysis(root,'38__0')['status'],'idle');model.assert_not_called()
                start_analysis(root,'38__0')
                for _ in range(100):
                    record=read(root/'38__0.db-analysis.json',{})
                    if record.get('status')=='complete':break
                    time.sleep(.01)
                self.assertEqual(record['status'],'complete')
                self.assertEqual(start_analysis(root,'38__0')['status'],'complete')
                self.assertEqual(model.call_count,1)
                self.assertEqual(read_analysis(root,'38__0')['status'],'complete')
                self.assertTrue((root/'38__0.db-analysis.context.json').exists())

    def test_non_db_failure_skips_model(self):
        with patch('db_analyst.prepare',return_value=dict(status='skipped')),patch.object(DBFailureAnalyst,'analyze') as model:
            self.assertEqual(start_analysis(STORE,'unused')['status'],'skipped')
            model.assert_not_called()


if __name__=='__main__':unittest.main()
