import React,{useState} from 'react';
import {Alert,Button,Checkbox,Drawer,Empty,Input,Select,Table,Tag} from 'antd';
import {ApiOutlined,CheckCircleOutlined,CloseCircleOutlined,ToolOutlined} from '@ant-design/icons';
import {duration,quantity} from './Efficiency';
type D=Record<string,any>;
const pct=(v:any)=>typeof v==='number'?(v*100).toFixed(1)+'%':'—';
function Json({value}:{value:any}){return <pre>{typeof value==='string'?value:JSON.stringify(value,null,2)}</pre>}
const when=(value:any)=>typeof value==='number'?new Date(value*1000).toLocaleString('zh-CN'):value?value.replace('T',' '):'—';
export function ToolAnalytics({data,trial=false,onInspect,userSide=false}:{userSide?:boolean,data?:D,trial?:boolean,onInspect?:(r:D)=>void}){
 const [onlyErrors,setOnlyErrors]=useState(false),[tool,setTool]=useState<string>(),[search,setSearch]=useState('');
 const [selected,setSelected]=useState<D|null>(null);
 if(!data)return <Empty description="尚无工具调用记录"/>;
 const s=data.summary,calls:D[]=data.calls||[];
 const rows=calls.filter(c=>(!onlyErrors||c.status==='failed')&&(!tool||c.name===tool)&&(!search||`${c.task_id} ${c.error||''} ${JSON.stringify(c.arguments)}`.toLowerCase().includes(search.toLowerCase())));
 function openRecovery(record:D){const linked=calls.find(c=>c.key===record.key&&c.call_id===record.recovery?.call_id);if(linked)setSelected(linked)}
 return <div className="tool-module"><div className="eff-section-title"><div><div className="eyebrow">TOOL OPERATIONS / {trial?'TRIAL':'EXPERIMENT'}</div><h2>{trial?'本次工具调用':'工具调用分析'}</h2></div><Tag color="blue">{data.version} · 交互阶段</Tag></div>
 <div className="tool-kpis">
 <div><ApiOutlined/><span>调用次数 / 工具种类</span><strong>{s.total} <small>/ {s.distinct_tools}</small></strong></div>
 <div><CheckCircleOutlined/><span>成功 / 失败</span><strong className="tool-status-count"><i>{s.success}</i> / <em>{s.failed}</em></strong></div>
 <div><CloseCircleOutlined/><span>工具调用失败率</span><strong>{pct(s.failure_rate)}</strong><small>仅已返回结果的调用</small></div>
 <div><ToolOutlined/><span>失败后修复率 · 规则候选</span><strong>{pct(s.recovery_rate)}</strong><small>{s.recovered} / {s.recovery_evaluated} 次失败 · 需复核证据</small></div>
 </div>
 <Alert type="info" showIcon message="调用成功与任务通过分别统计；修复是规则识别的后续成功候选，不新增判分。" description={`尚未找到修复 ${s.unresolved} 次，等待后续处理 ${s.recovery_pending} 次，调用结果未返回 ${s.pending} 次。修复可包含用户补充或修正信息，不等同于 Agent 自主修复。`}/>
 <section className="tool-section"><div className="sectionhead"><h2>按工具汇总 <small>{s.distinct_tools} 种</small></h2><Button size="small" onClick={()=>{setTool(undefined);setOnlyErrors(false);setSearch('')}}>清除筛选</Button></div>
 <Table<D> rowKey="name" size="small" pagination={false} dataSource={s.tools} scroll={{x:680}} columns={[
 {title:'工具',dataIndex:'name',render:v=><Button className="tool-name" type="link" onClick={()=>setTool(v)}>{v}</Button>},
 {title:'调用次数',dataIndex:'total',sorter:(a,b)=>a.total-b.total},
 {title:'成功',dataIndex:'success',render:v=><span className="text-success">{v}</span>},
 {title:'失败',dataIndex:'failed',render:(v,r)=><Button danger type="link" disabled={!v} onClick={()=>{setTool(r.name);setOnlyErrors(true)}}>{v}</Button>},
 {title:'未返回',dataIndex:'pending'},{title:'失败率',dataIndex:'failure_rate',render:pct},
 {title:'修复候选 / 已评估失败',render:(_,r)=>`${r.recovered} / ${r.recovery_evaluated}`},
 {title:'修复率 · 规则',dataIndex:'recovery_rate',render:pct}
 ]}/></section>
 {!!s.errors.length&&<div className="tool-error-chips">{s.errors.map((e:D)=><span key={e.name}>{e.name}<b>{e.count}</b></span>)}</div>}
 <section className="tool-section"><div className="sectionhead"><h2>逐次调用 <small>筛选后 {rows.length} / {calls.length}</small></h2></div><div className="tool-filters"><Select allowClear placeholder="全部工具" value={tool} onChange={setTool} style={{width:290}} options={s.tools.map((t:D)=>({value:t.name,label:t.name}))}/><Input allowClear placeholder="搜索题目、参数或报错内容" value={search} onChange={e=>setSearch(e.target.value)} style={{width:260}}/><Checkbox checked={onlyErrors} onChange={e=>setOnlyErrors(e.target.checked)}>仅看失败调用</Checkbox></div>
 <Table<D> rowKey="id" size="small" dataSource={rows} pagination={{pageSize:10,showSizeChanger:true}} scroll={{x:950}} columns={[
 ...(!trial?[{title:'题目 / 次数',width:145,render:(_:any,r:D)=><Button type="link" onClick={()=>onInspect?.(r)}>{r.task_id}<div className="muted mini">第 {r.trial+1} 次</div></Button>}]:[]),
 {title:'调用位置',width:110,render:(_,r)=><><b>调用 #{r.position}</b><div className="muted mini">{r.message_index?`消息 #${r.message_index}`:`事件 #${r.event_seq??'—'}`}</div></>},
 {title:'工具 / 时间',width:260,render:(_,r)=><><b className="tool-name-label">{r.name}</b><div className="muted mini">{when(r.started_at)}</div></>},
 {title:'结果',width:90,render:(_,r)=><Tag color={r.status==='success'?'green':r.status==='failed'?'red':'blue'}>{r.status==='success'?'成功':r.status==='failed'?'失败':'未返回'}</Tag>},
 {title:'耗时',width:90,render:(_,r)=>duration(r.duration_ms==null?null:r.duration_ms/1000)},
 {title:'失败原因 / 修复',render:(_,r)=>r.status==='failed'?<><div className="tool-error-text">{r.error||'结果标记为失败，未提供原因'}</div><Tag color={r.recovery?'cyan':'default'}>{r.recovery?'后续成功候选':r.recovery_status==='pending'?'等待后续处理':'未找到修复'}</Tag>{r.recovery&&<span className="muted mini">→ 调用 #{r.recovery.position}</span>}</>:<span className="muted">—</span>},
 {title:'证据',width:80,render:(_,r)=><Button type="link" onClick={()=>setSelected(r)}>详情</Button>}
 ]}/></section>
 <Drawer width={Math.min(window.innerWidth-30,760)} title="工具调用证据" open={!!selected} onClose={()=>setSelected(null)}>{selected&&<>
 <div className="tool-detail-header"><Tag>{selected.task_id} · 第 {selected.trial+1} 次</Tag><Tag color={selected.status==='failed'?'red':'green'}>{selected.status==='failed'?'失败':selected.status==='success'?'成功':'未返回'}</Tag><h2>{selected.name}</h2><p className="muted">调用 #{selected.position} · 消息 #{selected.message_index??'未知'} · call_id: {selected.call_id}</p></div>
 <h3>调用时间与耗时</h3><p>{when(selected.started_at)} → {when(selected.finished_at)} · {duration(selected.duration_ms==null?null:selected.duration_ms/1000)}</p>
 <h3>请求参数</h3><Json value={selected.arguments}/><h3>{selected.status==='failed'?'工具错误返回':'工具返回'}</h3><Json value={selected.result??'尚无结果'}/>
 {selected.status==='failed'&&<><h3>失败后修复情况</h3>{selected.recovery?<><Alert showIcon type="info" message="规则识别到后续成功调用，待人工核对" description={selected.recovery.reason}/><p>后续调用 #{selected.recovery.position}：<b>{selected.recovery.name}</b></p><p>是否有用户补充信息：{selected.recovery.user_intervened==null?'未知':selected.recovery.user_intervened?'有':'未发现'}</p><h3>参数变化</h3><Json value={selected.recovery.changes}/><Button onClick={()=>openRecovery(selected)}>查看后续成功调用</Button></>:<Alert type="warning" message={selected.recovery_status==='pending'?'试验尚未结束，等待后续处理':'本次试验内未找到符合规则的修复证据'}/>}</>}
 <p className="muted mini">{userSide?'只统计模拟用户在交互阶段发起的工具调用。':'只统计客服在交互阶段发起的工具调用；评分器重放、顾客工具调用不混入。'}同一失败链可有多次失败对应一次后续成功，因此修复次数不是额外成功调用数。</p>
 </>}</Drawer></div>;
}
