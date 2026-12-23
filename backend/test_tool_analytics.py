import json
import unittest
from tool_analytics import trial_tools,analyze


def call(ident,name,args):
    return dict(id=ident,name=name,arguments=args,requestor="assistant")


def pair(c,failed=False):
    return [dict(role="assistant",tool_calls=[c]),
            dict(role="tool",id=c["id"],content="Error: User not found" if failed else "record",error=failed)]


class ToolAnalyticsTests(unittest.TestCase):
    def test_repair_chain_parameter_changes_and_user_input(self):
        messages=pair(call("a","find_user_id_by_name_zip",dict(first_name="宋",last_name="浩然",zip="1")),True)
        messages+=pair(call("b","find_user_id_by_name_zip",dict(first_name="浩然",last_name="宋",zip="1")),True)
        messages+=[dict(role="user",content="邮编改成2")]
        messages+=pair(call("c","find_user_id_by_name_zip",dict(first_name="浩然",last_name="宋",zip="2")))
        data=trial_tools(dict(task_id="68",messages=messages),key="68__0",terminal=True)
        s=data["summary"]
        self.assertEqual((s["total"],s["failed"],s["success"],s["recovered"]),(3,2,1,2))
        self.assertEqual(s["recovery_rate"],1)
        recovery=data["calls"][0]["recovery"]
        self.assertEqual(recovery["call_id"],"c")
        self.assertTrue(recovery["user_intervened"])
        self.assertEqual(recovery["changes"]["zip"],dict(before="1",after="2"))

    def test_unrelated_success_is_not_repair(self):
        messages=pair(call("a","get_order_details",dict(order_id="#A")),True)+pair(call("b","get_order_details",dict(order_id="#B")))
        d=trial_tools(dict(messages=messages),key="1__0",terminal=True)
        self.assertEqual(d["summary"]["recovered"],0)
        self.assertEqual(d["summary"]["unresolved"],1)
        self.assertEqual(d["summary"]["recovery_rate"],0)

    def test_order_format_and_cross_tool_repair(self):
        messages=pair(call("a","get_order_details",dict(order_id="W1")),True)+pair(call("b","get_order_details",dict(order_id="#W1")))
        messages+=pair(call("c","get_product_details",dict(product_id="12")),True)+pair(call("d","get_item_details",dict(item_id="12")))
        d=trial_tools(dict(messages=messages),key="1__0",terminal=True)
        self.assertEqual(d["summary"]["recovered"],2)
        self.assertEqual(d["summary"]["distinct_tools"],3)

    def test_events_enrich_not_duplicate_and_exclude_judge_and_user(self):
        c=call("a","query",{})
        messages=pair(c)
        events=[dict(type="tool_call_started",phase="interaction",seq=1,timestamp=1,payload=dict(call=c)),
            dict(type="tool_call_finished",phase="interaction",seq=2,timestamp=2,payload=dict(call=c,result=dict(content="record",error=False),duration_ms=1000)),
            dict(type="tool_call_started",phase="scoring",seq=3,payload=dict(call=call("judge","query",{}))),
            dict(type="tool_call_started",phase="interaction",seq=4,payload=dict(call=dict(id="u",requestor="user")))]
        d=trial_tools(dict(messages=messages),events,key="1__0",terminal=True)
        self.assertEqual(d["summary"]["total"],1)
        self.assertEqual(d["calls"][0]["duration_ms"],1000)

    def test_pending_and_trial_isolation(self):
        c=call("a","query",{})
        events=[dict(trial="1__0",type="tool_call_started",seq=1,payload=dict(call=c)),
                dict(trial="1__0",type="tool_call_finished",seq=2,payload=dict(call=c,error="TimeoutError"))]
        data=analyze([dict(key="2__0",messages=pair(call("b","query",{})))],[],events)
        a=next(t for t in data["trials"] if t["key"]=="1__0")
        self.assertEqual(a["calls"][0]["recovery_status"],"pending")
        self.assertIsNone(a["summary"]["recovery_rate"])
        self.assertEqual(data["summary"]["recovered"],0)
        data=analyze([],[],events,True)
        self.assertEqual(data["summary"]["unresolved"],1)
        self.assertIsNone(trial_tools(dict(messages=pair(c)),key="1__0",terminal=True)["summary"]["recovery_rate"])


if __name__=="__main__":unittest.main()
