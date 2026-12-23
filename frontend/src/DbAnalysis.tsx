import React,{useState} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Alert,AutoComplete,Button,Drawer,Empty,InputNumber,Spin,Tag,message} from 'antd';
import {RobotOutlined} from '@ant-design/icons';
import {duration,quantity} from './Efficiency';
type D=Record<string,any>;
const certainty:D={observed:'已观察事实',inferred:'证据支持的推断',unknown:'仍无法确定'};
export function DbAnalysis({experimentId,trialKey}:{experimentId:string,trialKey:string}){
 const endpoint=`/api/experiments/${encodeURIComponent(experimentId)}/trials/${encodeURIComponent(trialKey)}/db-analysis`;
 const key=['db-analysis',experimentId,trialKey];
 const client=useQueryClient();const [model,setModel]=useState('');const [busy,setBusy]=useState(false);const [showContext,setShowContext]=useState(false);const [evidence,setEvidence]=useState<D|null>(null);
 const q=useQuery({queryKey:key,queryFn:async()=>{const r=await fetch(endpoint);const d=await r.json();if(!r.ok)throw new Error(d.detail||'读取归因失败');return d},refetchInterval:query=>query.state.data?.status==='running'?1500:false,retry:false});
 const catalog=useQuery({queryKey:['catalog'],queryFn:async()=>{const r=await fetch('/api/catalog');return r.json()}});
 const d=q.data,record=d?.record,result=record?.analysis;
 const running=busy||d?.status==='running';
 const [budget,setBudget]=useState(8192);
 async function generate(){
  setBusy(true);
  try{const r=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({model:model||d?.default_model,force:!!record,max_tokens:budget})});const v=await r.json();if(!r.ok)throw new Error(v.detail||'生成归因失败');await client.invalidateQueries({queryKey:key});}
  catch(e){message.error(String(e))}finally{setBusy(false)}
 }
 function refs(ids:string[]){return <div className="analysis-refs">{ids.map(id=><Button type="link" size="small" key={id} onClick={()=>setEvidence((d.record_context||d.context).evidence.find((e:D)=>e.id===id))}>{id}</Button>)}</div>}
 return <div className="db-analysis"><div className="analysis-heading"><div><div className="eyebrow">INDEPENDENT ANALYST</div><h3><RobotOutlined/> DB 失败自然语言归因</h3></div><Tag color="purple">独立 Agent · 只读分析</Tag></div>
 <p className="muted mini">使用独立提示词和证据上下文解释字段差异，不复用客服会话。断言失败直接查看原裁判理由。</p>
 <div className="analysis-actions"><AutoComplete value={model||d?.default_model||''} onChange={setModel} disabled={running} style={{minWidth:240}} options={(catalog.data?.models||[]).map((v:string)=>({value:v,label:v}))}/><InputNumber aria-label="归因输出Token预算" title="输出Token预算（包含模型思考）" disabled={running} min={2048} max={32768} step={1024} value={budget} onChange={v=>setBudget(v||8192)} addonBefore="输出预算"/><Button type="primary" icon={<RobotOutlined/>} loading={running} disabled={!d?.context} onClick={generate}>{running?'正在分析':record?'重新生成归因':'生成归因'}</Button><Button disabled={!d?.context} onClick={()=>setShowContext(true)}>查看独立上下文</Button></div>
 <p className="muted mini">输出预算包含模型思考 Token。点击生成后调用所选模型，结果缓存；不会自动重试。归因用量单列，不计入客服执行指标。</p>
 {q.isLoading&&<Spin/>}{q.error&&<Alert type="error" message={String(q.error)}/>}
 {d?.status==='running'&&<Alert type="info" showIcon message="独立分析 Agent 正在阅读本次试验的证据" description="生成完毕后自动显示；客服对话与原评分不会变化。"/>}
 {d?.status==='stale'&&<Alert type="warning" message="归因配置或证据已更新，请重新生成。已有记录和用量保留。"/>}
 {(record?.reason||['error','invalid','blocked','skipped','interrupted'].includes(d?.status))&&<Alert type={record?.status==='error'||record?.status==='invalid'?'error':'warning'} showIcon message={record?.reason||d?.reason||'归因暂不可用'}/>}
 {result?<div className="analysis-result"><div className="analysis-conclusion"><strong>失败结论</strong><p>{result.conclusion}</p>{refs(result.conclusion_evidence_ids)}</div>
 <h4>原因与证据</h4>{result.causes.map((c:D,i:number)=><div className="analysis-cause" key={i}><Tag color={c.certainty==='observed'?'blue':c.certainty==='inferred'?'orange':'default'}>{certainty[c.certainty]}</Tag><b>{c.title}</b><p>{c.explanation}</p>{refs(c.evidence_ids)}</div>)}
 {!!result.suggestions.length&&<><h4>改进建议</h4>{result.suggestions.map((s:D,i:number)=><div className="analysis-suggestion" key={i}><p>{i+1}. {s.action}</p>{refs(s.evidence_ids)}</div>)}</>}
 {!!result.limitations.length&&<Alert type="warning" showIcon message="分析局限" description={<ul>{result.limitations.map((v:string,i:number)=><li key={i}>{v}</li>)}</ul>}/>}
 </div>:d?.status==='idle'?<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚未生成自然语言归因，字段差异已可直接查看。"/>:null}
 {record&&<div className="analysis-meta"><Tag>{record.model}</Tag><span>归因耗时 {duration(record.duration_s)}</span><span>输入 {quantity(record.usage?.prompt_tokens)} / 输出 {quantity(record.usage?.completion_tokens)} Token</span><span>其中思考 {quantity(record.reasoning_tokens??record.usage?.completion_tokens_details?.reasoning_tokens)}</span><span>停止原因 {record.finish_reason||'旧记录未采集'}</span><span>模型估算费用 {typeof record.cost_usd==='number'?'$'+record.cost_usd.toFixed(5):'未知'}</span></div>}
 <Drawer width="75%" title="独立归因 Agent 的证据上下文" open={showContext} onClose={()=>setShowContext(false)}><Alert type="info" message="该上下文独立于客服 Agent；证据编号可追溯到原始消息、实际工具、参考操作和字段差异。"/><p className="muted mini">上下文指纹 {d?.context_hash}</p><pre>{JSON.stringify({system:d?.system_prompt,context:d?.context},null,2)}</pre></Drawer>
 <Drawer width={700} title={'归因证据 · '+evidence?.id} open={!!evidence} onClose={()=>setEvidence(null)}><pre>{JSON.stringify(evidence,null,2)}</pre></Drawer>
 </div>;
}
