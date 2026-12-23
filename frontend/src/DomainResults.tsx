import {Button,Table,Tag,Progress,Empty} from 'antd'
import {DbDiff} from './DbDiff'
import {ToolAnalytics} from './Tools'
type D=Record<string,any>
const verdict=(v:any)=>v==null?<Tag>无判定</Tag>:v?<Tag color="green">通过</Tag>:<Tag color="red">未通过</Tag>
const side=(s:string)=>s==='user'?'用户端':'客服端'
function Rate({title,rows}:{title:string,rows:D[]}){
 const n=rows.filter(x=>x.met!=null).length,ok=rows.filter(x=>x.met===true).length
 return <section><b>{title}</b><h2>{n?ok+' / '+n:'暂无检查'}</h2>{!!n&&<Progress percent={Math.round(100*ok/n)} strokeColor="#4263eb"/>}<small>已判定中通过 {ok} 项 · 未通过 {n-ok} 项{rows.length>n?' · 缺少判定 '+(rows.length-n)+' 项':''}</small></section>
}
function Review({rows,inspect}:{rows:D[],inspect:(r:D)=>void}){
 return <section><h2>未通过试验</h2><Table<D> size="small" rowKey="key" pagination={{pageSize:8}} dataSource={rows.filter(r=>r.reward_info?.reward===0)} columns={[{title:'题号',dataIndex:'task_id',ellipsis:true},{title:'次数',render:(_,r)=>r.trial+1},{title:'未通过维度',render:(_,r)=>(r.reward_info.reward_basis||[]).filter((k:string)=>r.reward_info.reward_breakdown?.[k]===0).join(' · ')||'查看原始评分'},{title:'复盘',render:(_,r)=><Button type="link" onClick={()=>inspect(r)}>定位评分与轨迹</Button>}]}/></section>
}
function Comms({items,inspect}:{items:D[],inspect?:(r:D)=>void}){
 return <Table<D> size="small" pagination={{pageSize:8}} rowKey={r=>String(items.indexOf(r))} dataSource={items} locale={{emptyText:'没有要求传达的指定信息'}} columns={[...(inspect?[{title:'试验',render:(_:any,r:D)=><Button type="link" onClick={()=>inspect(r)}>{r.task_id} · 第 {r.trial+1} 次</Button>}]:[]),{title:'要求传达',dataIndex:'info'},{title:'判定',dataIndex:'met',render:verdict},{title:'裁判依据',render:(_,r)=>r.reason||'未记录'}]}/>
}
export function AirlineOverview({d,inspect}:D){
 const checks=d.airline.checks
 return <><div className="twocol"><Rate title="预订数据库终态 · 按试验" rows={d.runs.filter((r:D)=>r.reward_info?.reward_basis?.includes('DB')).map((r:D)=>({met:r.reward_info.db_check?.db_match}))}/><Rate title="关键信息传达 · 按要求" rows={checks}/></div>
 <section><h2>航空服务 · 信息传达明细</h2><p>仅统计题目明确要求传达的内容。没有沟通条件的试验不计入分母。</p><Comms items={checks} inspect={inspect}/></section><Review rows={d.runs} inspect={inspect}/></>
}
export function AirlineScore({d,run}:D){
 const r=run.reward_info,b=r.reward_basis||[]
 return <><div className="scorebanner">航空服务 · 最终奖励 <strong>{r.reward}</strong>{b.join(' × ')}</div>
 {b.includes('DB')&&<section><h3>预订数据库终态　{verdict(r.db_check?.db_match)}</h3>{r.db_check?.db_match===false&&<DbDiff experimentId={d.id} trialKey={run.key}/>}</section>}
 {b.includes('COMMUNICATE')&&<section><h3>关键信息传达</h3><Comms items={d.airline.checks.filter((x:D)=>x.key===run.key)}/><details><summary>核对客服原话</summary>{run.messages?.map((m:D,i:number)=>m.role==='assistant'&&m.content?<p key={i}>#{i+1}　{m.content}</p>:null)}</details></section>}
 <details><summary>原始评分</summary><pre>{JSON.stringify(r,null,2)}</pre></details></>
}
function Checks({items,actions=false,inspect}:D){
 return <Table<D> rowKey={r=>String(items.indexOf(r))} size="small" pagination={{pageSize:8}} dataSource={items} columns={[...(inspect?[{title:'试验',width:100,render:(_:any,r:D)=><Button type="link" title={r.task_id} onClick={()=>inspect(r)}>定位试验</Button>}]:[]),{title:'对象',width:90,render:(_,r)=>side(r.side)},{title:actions?'必要操作':'环境断言',render:(_,r)=><div style={{overflowWrap:'anywhere'}}>{r.name}<br/>{r.message}</div>},{title:actions?'要求参数':'检查条件与期望返回',render:(_,r)=><code style={{overflowWrap:'anywhere'}}>{JSON.stringify(r.expected)}{!actions&&' → '+JSON.stringify(r.target)}</code>},{title:'判定',width:90,render:(_,r)=>verdict(r.met)}]}/>
}
export function TelecomOverview({d,inspect}:D){
 const t=d.telecom
 return <><div className="twocol"><Rate title="环境状态 · 按断言" rows={t.tests}/><Rate title="必要操作 · 仅计入 ACTION 的题目" rows={t.actions}/></div>
 <section><h2>双端协作</h2><p>客服调用 {d.tool_analytics.calls.length} 次　用户操作 {t.user_tools.calls.length} 次</p><h3>未通过的环境断言</h3>{t.frequent.map(([k,n]:[string,number])=><Tag key={k} color="orange">{k} × {n}</Tag>)}<Checks items={t.tests.filter((x:D)=>!x.met)} inspect={inspect}/></section>
 {t.actions.length>0&&<section><h2>必要操作核验</h2><Checks actions items={t.actions} inspect={inspect}/></section>}<Review rows={d.runs} inspect={inspect}/></>
}
export function TelecomScore({d,run}:D){
 const t=d.telecom,r=run.reward_info,b=r.reward_basis||[],same=(x:D)=>x.key===run.key
 return <><div className="scorebanner">电信服务 · 最终奖励 <strong>{r.reward}</strong>{b.join(' × ')}</div>
 {b.includes('ENV_ASSERTION')&&<section><h3>设备与服务状态</h3><p>下表列出期望条件。实际观测值以双方工具返回为准，断言失败无法推算实际读数。</p><Checks items={t.tests.filter(same)}/></section>}
 {b.includes('ACTION')&&<section><h3>必要操作核验</h3><Checks actions items={t.actions.filter(same)}/></section>}
 <details><summary>原始评分</summary><pre>{JSON.stringify(r,null,2)}</pre></details></>
}
export function DeviceHistory({messages}:D){
 const rows=messages.map((m:D,i:number)=>({...m,no:i+1})).filter((m:D)=>m.role==='tool')
 if(!rows.length)return <Empty description="尚未记录工具返回"/>
 return <section><h3>双端操作记录</h3><p>按对话顺序展示实际工具返回。仅在工具提供状态时可核对设备变化。</p>{rows.map((m:D)=><details key={m.no} className="scoreitem"><summary>#{m.no}　<Tag color={m.requestor==='user'?'cyan':'blue'}>{side(m.requestor)}</Tag>{m.name||m.id}　{m.error?'失败':'已返回'}</summary><pre>{m.content}</pre></details>)}</section>
}