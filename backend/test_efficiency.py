"""Offline metric contracts: no API credentials, network, or judge required."""
import unittest
from efficiency import trial_metrics, aggregate, priced_usage


def event(seq, kind, at, phase="interaction", **payload):
    return dict(seq=seq, type=kind, timestamp=1000+at, monotonic=at,
                trial="task__0", phase=phase, payload=payload)


class EfficiencyTests(unittest.TestCase):
    def test_configured_prices_cached_tokens_and_missing_cache(self):
        price=dict(input=2,output=4,cached_input=.2)
        usage=dict(prompt_tokens=100,completion_tokens=20,prompt_tokens_details=dict(cached_tokens=30))
        self.assertAlmostEqual(priced_usage(usage,price),.000226)
        self.assertIsNone(priced_usage(dict(prompt_tokens=100,completion_tokens=20),price))
        self.assertAlmostEqual(priced_usage(usage,dict(input=2,output=4)),.00028)
    def sample(self):
        events = [
            event(1,"trial_started",0),
            event(2,"model_call_started",1,call_id="u",role="user_simulator_response"),
            event(3,"model_call_finished",2,call_id="u",duration_ms=1000,message=dict(role="user",content="换货",usage=dict(prompt_tokens=10,completion_tokens=2),cost=.01)),
            event(4,"model_call_started",2,call_id="a",role="agent_response"),
            event(5,"model_request_started",2,call_id="a",request_id="r1"),
            event(6,"model_request_finished",3,call_id="a",request_id="r1",usage=dict(prompt_tokens=100,completion_tokens=20),cost=.1),
            event(7,"model_request_started",3,call_id="a",request_id="r2"),
            event(8,"model_request_finished",4,call_id="a",request_id="r2",usage=dict(prompt_tokens=110,completion_tokens=30,prompt_tokens_details=dict(cached_tokens=20)),cost=.2),
            event(9,"model_call_finished",4,call_id="a",duration_ms=2000,message=dict(role="assistant",content="请提供订单号，以便为您核实换货。",usage=dict(prompt_tokens=210,completion_tokens=50),cost=.3)),
            event(10,"tool_call_started",5,call=dict(requestor="assistant"),retry=True),
            event(11,"tool_call_finished",6,result=dict(error=None),duration_ms=1000),
            event(12,"scoring_started",10,phase="scoring"),
            event(13,"model_call_started",10,phase="scoring",call_id="j",role="nl_assertions_eval"),
            event(14,"model_call_finished",11,phase="scoring",call_id="j",duration_ms=1000,message=dict(usage=dict(prompt_tokens=50,completion_tokens=5),cost=.02)),
            event(15,"trial_finished",12),
        ]
        events.extend([
            event(2.1,"model_request_started",1,call_id="u",request_id="u1"),
            event(2.2,"model_request_finished",2,call_id="u",request_id="u1",usage=dict(prompt_tokens=10,completion_tokens=2),cost=.01),
            event(13.1,"model_request_started",10,phase="scoring",call_id="j",request_id="j1"),
            event(13.2,"model_request_finished",11,phase="scoring",call_id="j",request_id="j1",usage=dict(prompt_tokens=50,completion_tokens=5),cost=.02),
        ])
        return events

    def test_separate_roles_retries_and_no_double_count(self):
        m=trial_metrics(dict(reward_info=dict(reward=1)),self.sample())
        self.assertEqual(m["end_to_end_s"],10)
        self.assertEqual(m["first_feedback_s"],4)
        self.assertEqual(m["scoring_s"],2)
        self.assertEqual(m["models"]["agent"]["total_tokens"],260)
        self.assertEqual(m["models"]["agent"]["requests"],2)
        self.assertEqual(m["models"]["agent"]["retries"],1)
        self.assertEqual(m["models"]["judge"]["total_tokens"],55)
        self.assertEqual(m["models"]["user"]["total_tokens"],12)
        self.assertEqual(m["tool_retries"],1)
        self.assertAlmostEqual(m["reported_cost_usd"],.33)
        self.assertTrue(m["cost_complete"])

    def test_unknowns_and_missing_usage_are_never_zero(self):
        m=trial_metrics(dict(messages=[dict(role="assistant",content="完成")]))
        self.assertIsNone(m["end_to_end_s"])
        self.assertIsNone(m["models"]["agent"]["total_tokens"])
        self.assertIsNone(m["models"]["agent"]["requests"])
        self.assertFalse(m["cost_complete"])
        m=trial_metrics(dict(messages=[dict(role="assistant",usage=dict(prompt_tokens=100,completion_tokens=20),cost=0)]))
        self.assertIsNone(m["reported_cost_usd"])
        events=self.sample()
        events[7]["payload"]["usage"]=None
        events[7]["payload"]["cost"]=None
        m=trial_metrics(dict(reward_info=dict(reward=1)),events)
        self.assertFalse(m["cost_complete"])
        self.assertIsNone(aggregate([m])["cost_per_success_usd"])

    def test_success_cost_includes_failed_trials_and_percentiles(self):
        good=trial_metrics(dict(reward_info=dict(reward=1)),self.sample())
        bad=trial_metrics(dict(reward_info=dict(reward=0)),self.sample())
        bad["end_to_end_s"]=20
        s=aggregate([good,bad])
        self.assertAlmostEqual(s["cost_per_success_usd"],.66)
        self.assertEqual(s["end_to_end"]["p50"],15)
        self.assertEqual(s["end_to_end"]["p95"],19.5)
        self.assertEqual(s["durations_by_outcome"]["failure"]["n"],1)
        self.assertIsNone(aggregate([bad])["cost_per_success_usd"])

    def test_conversation_rounds_and_first_feedback_filter(self):
        messages=[dict(role="user",content="换货"),dict(role="assistant",tool_calls=[{}]),
                  dict(role="tool",content="订单"),dict(role="assistant",content="您的订单号？"),
                  dict(role="assistant",content="请提供。"),dict(role="user",content="123"),
                  dict(role="assistant",content="已提交。"),dict(role="user",content="###STOP###")]
        events=self.sample()
        events[8]["payload"]["message"]["content"]="好的。"
        m=trial_metrics(dict(messages=messages),events)
        self.assertEqual(m["rounds"],2)
        self.assertIsNone(m["first_feedback_s"])

    def test_error_timeout_and_empty_experiment(self):
        m=trial_metrics({},[event(1,"trial_started",2),event(2,"trial_failed",5)],dict(error="failed"))
        self.assertEqual(m["outcome"],"error")
        self.assertEqual(m["end_to_end_s"],3)
        m=trial_metrics(dict(termination_reason="max_steps",reward_info=dict(reward=0)))
        self.assertEqual(m["outcome"],"timeout")
        self.assertIsNone(aggregate([])["end_to_end"]["p95"])


if __name__ == "__main__":unittest.main()
