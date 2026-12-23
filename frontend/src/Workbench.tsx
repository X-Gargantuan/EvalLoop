import {SearchOutlined,DatabaseOutlined,CheckCircleOutlined,WarningOutlined,ExperimentOutlined,ShoppingOutlined,SendOutlined,PhoneOutlined,ArrowRightOutlined,DownloadOutlined} from '@ant-design/icons'
import React,{useState,useEffect} from 'react'
import {useQuery} from '@tanstack/react-query'
import {Link,useLocation,useNavigate} from 'react-router-dom'
import {Button,Card,Drawer,Form,Input,InputNumber,Modal,Select,Space,Table,Tag,Alert,message,Spin,Empty,Tabs,Progress,Row,Col} from 'antd'
import './iteration.css'
type D=Record<string,any>
const base='/api/iteration'
const roles:D={diagnosis:'归因',clustering:'聚类',repair:'修复',audit:'独立审查',report:'报告'}
const options=(vs:any[])=>vs.map(value=>({value,label:value}))
async function request(path:string,body?:D){
 const r=await fetch(base+path,body?{method:'POST',headers:{'Content-Type':'application/json','x-local':'1'},body:JSON.stringify({...body,token:crypto.randomUUID()})}:{})
 if(!r.ok)throw Error((await r.json().catch(()=>({}))).detail||'请求失败')
 return r.json()
}
function json(x:any){return <pre className="it-json">{typeof x==='string'?x:JSON.stringify(x,null,2)}</pre>}
function status(s:string){return <Tag color={/异常|取消/.test(s)?'red':s==='带待办完成'?'orange':s==='完成'?'green':['已修复','已解决','通过','已接受','FIXED','完成'].includes(s)?'green':s==='不通过'?'red':s==='存疑'?'orange':/失败|争议|未通过|拒绝|复发|REPRODUCED/.test(s)?'red':/暂停|人工|阻|待办/.test(s)?'orange':'blue'}>{s}</Tag>}
const failures=(x:D)=>x.scores.filter((n:unknown)=>n===0).length
const failureColumn={title:'失败次数',width:145,sorter:(a:D,b:D)=>failures(a)-failures(b),render:(_:unknown,x:D)=><Tag color={failures(x)===x.scores.length?'red':'orange'}>{failures(x)} / {x.scores.length} 次</Tag>}
function dots(scores:any[]){return <Space wrap size={3}>{scores.map((n,i)=><Tag style={{margin:0}} key={i} color={n===1?'green':n===0?'red':'default'}>{i+1} · {n===1?'通过':n===0?'失败':'缺失'}</Tag>)}</Space>}
function box(label:string,value:any,sub?:string){return <div className="it-box"><span>{label}</span><strong>{value}</strong><small>{sub}</small></div>}
function time(t:number){return new Date(t*1000).toLocaleString()}
function WorkflowTabs({items,counts}:{items:{key:string,label:string,children:React.ReactNode}[],counts:string[]}){
 const [active,select]=useState('cases')
 const stages=['cases','issues','groups','repair','validation','reports']
 const rows=[stages,['suite','manual','find-roots','find-suite','config','log']]
 return <><nav className="it-flow" aria-label="迭代流程">{rows.map((keys,index)=><div key={index}>{keys.map((key,i)=>{
 const item=items.find(r=>r.key===key)
 return item&&<button key={key} type="button" aria-pressed={active===key} onClick={()=>select(key)}>{index===0?<><b>0{i+1}</b>{item.label}<small>{counts[i]}</small></>:item.label}</button>
 })}</div>)}</nav>{items.find(r=>r.key===active)?.children}</>
}
function Context({data,id}:{data:D,id:string}){
 const [context,setContext]=useState<any>()
 const list=data.trials as D[]
 const [left,setLeft]=useState(Math.max(0,list.findIndex(x=>x.score.reward===0)))
 const [right,setRight]=useState(Math.max(0,list.findIndex(x=>x.score.reward===1)))
 function side(i:number,set:(i:number)=>void){
 const x=list[i]
 if(!x)return <Empty/>
 return <div><Select style={{width:'100%'}} value={i} options={list.map((v,n)=>({value:n,label:'第 '+(v.trial+1)+' 次 · 得分 '+v.score.reward+' · Seed '+v.seed}))} onChange={set}/>
 <Button onClick={async()=>setContext(await request('/jobs/'+id+'/context?tid='+encodeURIComponent(data.task.id)+'&trial='+x.trial))}>模型请求上下文</Button>
 <details><summary>原始评分与领域检查</summary>{json(x.score)}</details>
 {x.db&&<details open><summary>终态差异 · {x.db.count??x.db.status}</summary>{json(x.db.differences||x.db)}</details>}
 <div className="it-trace">{x.messages.map((m:D,k:number)=><section key={k}><Tag color={m.role==='user'?'blue':m.role==='tool'?'orange':'purple'}>#{k} {m.role}</Tag>{m.content&&json(m.content)}{m.tool_calls&&json(m.tool_calls)}{m.error&&json(m.error)}</section>)}</div></div>}
 return <><Drawer title="原始模型请求" open={!!context} width="65%" onClose={()=>setContext(null)}>{json(context)}</Drawer><details><summary>题目、用户剧本与参考操作</summary>{json(data.task)}</details><div className="it-pair">{side(left,setLeft)}{side(right,setRight)}</div></>
}
export default function Iteration(){
 const [deleting,setDeleting]=useState<string>()
 const [modal,modalHolder]=Modal.useModal()
 const [notice,noticeHolder]=message.useMessage()
 const nav=useNavigate(),loc=useLocation(),target=new URLSearchParams(loc.search).get('source')
 const [term,setTerm]=useState('')
 const [area,setArea]=useState('')
 const [,,tab,id,collection]=loc.pathname.split('/')
 const [saving,setSaving]=useState(false),[evidence,setEvidence]=useState<any>(),[editing,setEditing]=useState<D>(),[q,setQ]=useState('')
 const query=useQuery({queryKey:['iteration-v2'],queryFn:()=>request('/api'),refetchInterval:tab==='analysis'||tab==='jobs'||(tab==='setup'&&!!loc.search)?5000:false})
 const s=useQuery({queryKey:['source-v2',id],queryFn:()=>request('/source/'+id),enabled:tab==='setup'})
 const detail=useQuery({queryKey:['iter-job',id],queryFn:()=>request('/jobs/'+id),enabled:(tab==='jobs'||tab==='analysis'||tab==='unresolved')&&!!id,refetchInterval:x=>x.state.data?.busy?5000:false})
 const job=detail.data
 useEffect(()=>{if(!job?.busy)return;const es=new EventSource(base+'/jobs/'+id+'/events')
 let timer=0
 es.onmessage=()=>{if(!timer)timer=window.setTimeout(()=>{timer=0;detail.refetch()},750)}
 es.addEventListener('closed',()=>{es.close();detail.refetch()})
 return ()=>{es.close();clearTimeout(timer)}
 },[id,job?.busy])
 useEffect(()=>{setEvidence(undefined);setTerm("");setArea("");setQ("")},[loc.pathname])
 if(query.error||detail.error)return <Alert type="error" message={String(query.error||detail.error)}/>
 if(!query.data)return <Spin/>
 const {sources,jobs,legacy}=query.data
 const inputId=new URLSearchParams(loc.search).get('analysis')
 const input=jobs.find((x:D)=>x.id===inputId&&x.source===id&&x.reusable)
 const repairLink=(r:D)=>'/iteration/setup/'+r.source+'?analysis='+r.id
 const repairList=jobs.filter((x:D)=>x.stage!=='analysis')
 const analysisList=jobs.filter((x:D)=>x.stage==='analysis'||x.reusable)
 
 const locked=!!(job?.busy||saving)
 async function act(action:string,args:D={}){
  setSaving(true)
  try{const v=await request('/op',{id,rev:job?.rev,action,...args});await query.refetch();if(job)await detail.refetch();return v}
  catch(err){notice.error(String(err));if(job)detail.refetch()}finally{setSaving(false)}
 }
 async function view(path:string,text=false){try{setEvidence(text?await (await fetch(base+path)).text():await request(path))}catch(err){notice.error(String(err))}}
 function confirm(action:string,title:string,content:string){modal.confirm({title,content,okText:'确认',cancelText:'取消',onOk:()=>act(action)})}
 const list=target?sources.filter((x:D)=>x.origin===target):sources
 function pauseButton(x:D){
  const running=['分析中','迭代中'].includes(x.state)
  if(!running)return null
  return <Button disabled={saving||!running} onClick={()=>act('pause',{id:x.id})}>{x.state==='暂停'?(x.busy?'暂停中':'已暂停'):'暂停'}</Button>
 }
 function archive(){
 const path='/iteration/unresolved'
 const finished:D[]=repairList.filter((r:D)=>!r.busy&&['完成','带待办完成'].includes(r.state))
 if(!id)return <Card title="已结束的迭代实验" extra={toolbar}>
 <Table rowKey="id" pagination={{hideOnSinglePage:true}} dataSource={filtered(finished)} scroll={{x:870}} columns={[
 {title:'实验',render:(_,x:D)=><><Link to={path+'/'+x.id}>{x.name}</Link><div className="muted">{x.id}</div></>},
 {title:'领域',dataIndex:'domain'},{title:'状态',render:(_,x:D)=>status(x.state)},
 {title:'已解决 / Badcase',render:(_,x:D)=>x.resolved+' / '+x.total},
 {title:'自动修复率',render:(_,x:D)=>x.total?(100*x.resolved/x.total).toFixed(1)+'%':'—'},
 {title:'创建时间',render:(_,x:D)=>time(x.created)},
 {title:'',render:(_,x:D)=><Link to={path+'/'+x.id}>查看问题集 →</Link>}]}/></Card>
 if(!job)return <Spin/>
 if(!finished.some(r=>r.id===id))return <Alert message="仅展示已完成且未删除的实验" action={<Link to={path}>返回列表</Link>}/>
 const home=path+'/'+id
 const manual:D[]=Object.values<D>(job.issues).filter(x=>x.status==='待人工')
 const sets=[
 {key:'manual',title:'上报人工的题目',rows:manual,desc:'查看上报理由、原始归因和修复建议。'},
 {key:'roots',title:'新根因题目合集',rows:(job.findings?.roots||[]) as D[],desc:'原问题改善后，单点验证发现其他失败原因。'},
 {key:'suite',title:'评测集问题合集',rows:(job.findings?.suite||[]) as D[],desc:'所有完整集失败记录，包含已采纳版本。失败原因仍需分析。'}]
 const selected=sets.find(x=>x.key===collection)
 const count=(rows:D[])=>new Set(rows.map(r=>r.tid)).size
 return <>
 <Space wrap style={{marginBottom:16}}><Link to={path}>已结束的迭代实验</Link> / <Link to={home}>{job.name} · {id}</Link>{selected&&<> / {selected.title}</>}<Link to={'/iteration/jobs/'+id}>原实验 ↗</Link></Space>
 {!selected?<Card title="问题集" extra={<Tag>{job.domain} · {job.language}</Tag>}>
 <Table rowKey="key" pagination={false} dataSource={sets} columns={[
 {title:'问题集',render:(_,x)=><Link to={home+'/'+x.key}>{x.title}</Link>},
 {title:'题目数',render:(_,x)=>job.flow!==4&&x.key!=='manual'?'未记录':count(x.rows)+' 道'},
 {title:'记录数',render:(_,x)=>job.flow!==4&&x.key!=='manual'?'—':x.rows.length},
 {title:'收录范围',dataIndex:'desc'},{title:'',render:(_,x)=><Link to={home+'/'+x.key}>查看详情 →</Link>}]}/>
 <p className="muted">题目按题号去重，同一道题可能出现在多个集合中。不同候选版本的失败记录分别保留。</p></Card>:
 <Card title={selected.title} extra={<Link to={home}>返回三个问题集</Link>}>
 {selected.key!=='manual'&&job.flow!==4?<Empty description="旧版实验未记录该集合"/>:<>
 <p>{selected.desc}　{count(selected.rows)} 道题 · {selected.rows.length} 条记录</p>
 {selected.key==='manual'?<Table rowKey="id" dataSource={manual} scroll={{x:840}} columns={[
 {title:'题号',width:86,render:(_,x:D)=>'#'+x.tid},
 {title:'归属与批次',width:'24%',render:(_,x:D)=><><Tag>{x.owner}</Tag>{x.category}<p className="muted">{x.group}</p></>},
 {title:'上报原因',render:(_,x:D)=><>{x.handoff||x.why||x.reason}<details><summary>归因与建议</summary><p>{x.reason}</p>{x.suggestion}</details></>},
 {title:'证据',width:130,render:(_,x:D)=><Button onClick={()=>view('/jobs/'+id+'/case?tid='+encodeURIComponent(x.tid))}>原始轨迹</Button>}]}/>:
 <><a href={base+'/jobs/'+id+'/findings/'+selected.key} download={id+'-'+selected.key+'.json'}>下载题目、轨迹和版本增量</a>
 <Table style={{marginTop:12}} rowKey={(r:D)=>r.version+'-'+r.tid} dataSource={selected.rows} scroll={{x:880}} columns={[
 {title:'题号',width:86,render:(_,r:D)=>'#'+r.tid},
 {title:'候选版本与批次',width:'27%',render:(_,r:D)=><>{r.version} {status(r.state)}<p>{r.group}</p></>},
 {title:selected.key==='suite'?'完整集结果':'新根因',render:(_,r:D)=><>{r.reason}<details><summary>版本与修改内容</summary>{json({版本:r.versions,修改:job.history.find((h:D)=>h.id===r.version)?.patch})}</details></>},
 {title:'查看验证轨迹',width:195,render:(_,r:D)=><Space wrap>{r.trials.map((v:D)=><Button key={v.key} size="small" danger={v.score===0} onClick={()=>view('/jobs/'+id+'/trial?run='+v.run+'&key='+v.key)}>第 {v.trial+1} 次 · {v.score===1?'通过':'失败'}</Button>)}</Space>} ]}/></>}
 </>}</Card>}
 </>
 }
 function jobsView(){
 if(!job)return <Spin/>
 const analysis=job.stage==='analysis'
 const repair=job.stage==='repair'
 const current=jobs.find((x:D)=>x.id===job.id)
 const ready=job.stage==='analysis'&&job.state==='完成'&&!!job.batch_plan?.length
 const issues:D[]=Object.values(job.issues)
 const tasks=Object.keys(job.cases).map(tid=>({tid,...job.cases[tid]}))
 const history:D[]=job.history.slice().reverse()
 const pending=job.state==='评分暂停'
 const opts=job.options
 const usage:D[]=Object.values(job.trialUsage||{})
 const inspect=(tid:string)=>view('/jobs/'+id+'/case?tid='+encodeURIComponent(tid))
 const matches=(x:D)=>!q||JSON.stringify(x).toLowerCase().includes(q.toLowerCase())
 const search=<Input.Search allowClear value={q} style={{maxWidth:370,marginBottom:12}} placeholder="筛选题号、分类、状态或关键词" onChange={e=>setQ(e.target.value)}/>
 const links=(vs:string[])=>vs.map(k=><Tag key={k}>{job.issues[k]?.tid} / {k.split('-').pop()}</Tag>)
 const issuesView=(data:D[],editable=true,filter=true)=><Table rowKey="id" size="small" dataSource={filter?data.filter(matches):data} pagination={{pageSize:8}} columns={[
 {title:'问题 / 题号',width:124,render:(_,x:D)=><><Button type="link" onClick={()=>editable?inspect(x.tid):setEvidence(x)}>#{x.tid} · I{x.id.split('-').pop()}</Button>{status(job.flow&&x.status==='待人工'?'已上报人工':x.status)}</>},
 {title:'归属与修复批次',width:230,render:(_,x:D)=><><Tag>{x.owner}</Tag>{x.category}<div className="muted">{x.group||'未分组'}</div></>},
 {title:'根因与验收证据',render:(_,x:D)=><>{x.reason}{x.suggestion&&<p>建议 · {x.suggestion}</p>}{x.handoff&&<Alert type="warning" message={x.handoff}/>}<details><summary>{job.flow?'归因证据与建议':'专项验收卡 · '+x.confidence}</summary>{json(x)}</details></>},
 {title:'操作',width:164,render:(_,x:D)=>!job.flow&&editable&&!job.reg[x.id]&&<Space wrap>
 {x.status==='已搁置'?<Button onClick={()=>act('restore',{key:x.id})} disabled={locked}>恢复处理</Button>:<>
 <Button disabled={locked||pending} onClick={()=>setEditing(x)}>分发</Button>
 {x.owner==='评分'?<Tag color="red">须复核</Tag>:['待人工','待修复','待分组'].includes(x.status)&&<Button disabled={locked} onClick={async()=>{if(await act('skip',{key:x.id}))notice.success('已搁置，可在「已搁置」中恢复')}}>跳过</Button>}
 </>}
 </Space>}]}/>
 function trial(v:D){return <Button size="small" danger={v.score===0} onClick={()=>view('/jobs/'+id+'/trial?run='+v.run+'&key='+v.key)}>τ {v.score} ↗</Button>}
 function gates(h:D){return Object.entries(h.gates).map(([stage,g]:[string,any])=><details key={stage}><summary>{stage}　{status(g.state)} {g.ids.length} 题 × {g.n} 次　{g.reason} {g.note}</summary>
 {g.metrics&&<div className="it-grid">{Object.entries(g.metrics).map(([k,v]:[string,any])=> <React.Fragment key={k}>{box(({initial:'初始',parent:'父版',candidate:'候选'} as D)[k],(100*v.rate).toFixed(1)+'%','全过 '+(100*v.stable).toFixed(1)+'% · '+v.n+' 次')}</React.Fragment>)}</div>}
 <Table size="small" rowKey={(r:D)=>r.candidate.run+r.candidate.key} dataSource={g.rows} columns={[
 {title:'题号 / 次',render:(_,r:D)=>r.candidate.tid+' / '+(r.candidate.trial+1)},
 ...job.flow===4?[]:[{title:'父版',render:(_:unknown,r:D)=>r.parent?trial(r.parent):"—"}],{title:'候选',render:(_,r:D)=>trial(r.candidate)},
 {title:job.flow===4?'框架判分':'独立专项判定',render:(_,r:D)=><>{Object.entries(r.candidate.assessment?.cards||{}).map(([k,x]:[string,any])=><div key={k}>{status(x.verdict)}{x.reason}</div>)}{r.candidate.assessment?.reason||(r.candidate.score===1?'通过':'未通过')}<details><summary>试验记录</summary>{json(r)}</details></>} ]}/></details>)}
 const clusters=Array.from(new Set(issues.map(x=>x.group).filter(Boolean))).map(name=>{
 const members=issues.filter(x=>x.group===name)
 const order=(job.batch_plan||[]).findIndex((ids:string[])=>ids.includes(members[0].id))
 return {name,members,order,runs:job.history.filter((h:D)=>h.group===name) as D[]}
 })
 const queue=clusters.filter(c=>c.order>=0).sort((a,b)=>a.order-b.order)
 const accepted=history.filter(h=>h.state==='已接受').length
 function renderTabs(items:React.ComponentProps<typeof WorkflowTabs>['items']){
 return analysis?<Tabs items={items.filter(x=>['cases','issues','groups','manual','config','log'].includes(x.key))}/>:job.flow===4?<WorkflowTabs key={id} items={items} counts={[tasks.length+' 道来源题',issues.length+' / '+tasks.length+' 已归因',clusters.length+' 批 · '+queue.length+' 批自动',history.length+' 个候选版本',accepted+' 个已采纳',job.summary_md?'已汇总':Object.keys(job.reports||{}).length+' 份批次报告']}/>:<Tabs items={items}/>
 }
 function batchState(c:typeof clusters[number]){
 const x=c.members[0]
 return x.status==='待人工'?'已上报人工':x.status==='已修复'?'已采纳':job.cases[x.tid]?.status||x.status
 }
 const diagnosis=<><h3>逐题归因 · {issues.length} 条 Issue</h3>{search}
 <Table rowKey="id" dataSource={issues.filter(matches)} scroll={{x:900}} columns={[
 {title:'题号 / Issue',width:128,render:(_,x:D)=><Button type="link" onClick={()=>inspect(x.tid)}>#{x.tid} · I{x.id.split('-').pop()}</Button>},
 {title:'归属与位置',width:200,render:(_,x:D)=><><Tag color="blue">{x.owner}</Tag>{x.category}<div className="muted">{x.component}</div></>},
 {title:'失败原因与证据',render:(_,x:D)=><>{x.reason}<p>{x.fault_evidence}</p>{x.evidence?.map((e:D,i:number)=><Tag key={i}>第 {e.trial+1} 次 · 消息 #{e.message}</Tag>)}<Button size="small" onClick={()=>inspect(x.tid)}>对照轨迹</Button>{x.notes&&<details><summary>其他观察</summary>{json(x.notes)}</details>}</>},
 {title:'修复建议',width:'28%',dataIndex:'suggestion'}]}/></>
 const dispatch=<><h3>分发结果 · {clusters.length} 批</h3>
 <p className="muted">自动修复 {queue.length} 批 · 直接上报 {clusters.filter(c=>c.order<0&&c.members[0].status==='待人工').length} 批 · 误报关闭 {clusters.filter(c=>c.members[0].status==='误报已关闭').length} 批。分发去向按聚类结束时的决定展示。</p>
 <Table rowKey="name" dataSource={clusters} scroll={{x:850}} columns={[
 {title:'批次与归属',width:'26%',render:(_,c)=><><Tag>{c.members[0].owner}</Tag>{c.name}</>},
 {title:'包含的问题',width:156,render:(_,c)=>c.members.map(x=><Button type="link" key={x.id} onClick={()=>inspect(x.tid)}>#{x.tid} · I{x.id.split('-').pop()}</Button>)},
 {title:'聚类与分发依据',render:(_,c)=>c.members[0].why},
 {title:'初始分发',width:155,render:(_,c)=>c.order>=0?<Tag color="blue">自动修复 · 第 {c.order+1} 批</Tag>:<Tag color="orange">{c.members[0].status==='待人工'?'直接上报':'误报关闭'}</Tag>},
 {title:'当前结果',width:135,render:(_,c)=>status(batchState(c))}]}/></>
 const repairPanel=queue.length?queue.map(c=>{
 const attempts:string[]=job.attempts?.[c.name]||[]
 return <Card className="it-repair" key={c.name} size="small" title={'第 '+(c.order+1)+' 批 · '+c.name} extra={status(batchState(c))}>
 <Space wrap><Tag>{c.members[0].owner}</Tag>{links(c.members.map(x=>x.id))}尝试 {attempts.length} / {opts.limit} 次 · 生成 {c.runs.length} 个候选</Space>
 {!attempts.length&&<p>{batchState(c)}</p>}
 {attempts.map((attempt,i)=>{
 const h=c.runs.find(r=>r.id===attempt)
 if(!h)return <p key={i}><Tag color="orange">第 {i+1} 次 · 未生成版本</Tag>{attempt}</p>
 const target=h.owner==='客服'?'agent':h.owner==='模拟用户'?'framework':'tasks'
 return <section key={i}><Space wrap><strong>第 {i+1} 次 · {h.parent[target]} → {h.id}</strong>{status(h.state)}</Space>
 <p>{h.reason}</p>
 {h.audit?.old&&<><b>原指令</b>{json(h.audit.old)}</>}
 <b>{target==='tasks'?'修订后的题目':h.audit?.operation==='DELETE'?'删除上述指令':h.audit?.old?'替换为':'新增指令'}</b>
 {h.patch&&json(h.patch)}
 {h.feedback&&<p>{h.feedback}</p>}
 <details><summary>提交前检查与版本信息</summary>{json({审查:h.audit,生效前:h.parent,候选:h.version})}</details></section>
 })}
 {c.members[0].handoff&&<Alert type="warning" message={c.members[0].handoff}/>}</Card>
 }):<Empty description={job.queued?'没有可自动修复的批次':'等待聚类与分发'}/>
 return <>
 <Card className="job-summary"><Space wrap>{status(job.state)}<Tag>实验 {job.id}</Tag><Tag>{job.domain} · {job.language}</Tag>{Object.values(job.active).join('  /  ')}<Link to={'/experiments/'+job.source.slice(3)}>来源实验 ↗</Link></Space>
 {analysis?<div className="it-grid">{box('已归因',issues.length+' / '+tasks.length)}{box('聚类批次',clusters.length)}{box('自动修复批次',queue.length)}{box('直接上报',issues.filter(x=>x.status==='待人工').length)}</div>:<div className="it-grid">{box('已解决题目' ,tasks.filter(x=>x.status==='已解决').length+' / '+tasks.length,'来源共 '+(job.source_bad_count??tasks.length)+' 道 Badcase')}{repair?box('自动修复率',tasks.length?(100*tasks.filter(x=>x.status==='已解决').length/tasks.length).toFixed(1)+'%':'—','已解决题目 / 本次选题'):box('问题修复',issues.filter(x=>x.status==='已修复').length+' / '+issues.length,'独立根因')}{box(job.flow?'上报问题':'待人工',issues.filter(x=>x.status==='待人工').length,job.flow?'涉及 '+tasks.filter(x=>x.status==='已上报人工').length+' 道题':'另有 '+issues.filter(x=>x.status==='已搁置').length+' 个已搁置')}{box('采纳版本',history.filter(x=>x.state==='已接受').length+' / '+history.length,'已接受 / 候选')}</div>}
 <Space wrap>
 {(current?.reusable||ready)&&<Link to={repairLink(job)}>基于该分析新建修复实验</Link>}
 {repair&&<Link to={'/iteration/jobs/'+job.analysis_id}>来源分析 · {job.analysis_id}</Link>}
 {job.flow?<>{!['完成','带待办完成','取消'].includes(job.state)&&<Button type="primary" disabled={locked||(!analysis&&!job.selected.length)||!tasks.length||!job.exact||!!job.missing_reg.length||['完成','带待办完成','取消'].includes(job.state)} onClick={()=>confirm('analyze',analysis?'开始归因聚类？':repair?'开始修复审查？':'开始自动迭代？',analysis?'只运行归因和聚类，调用模型会产生费用。':'将运行候选修复与验证，模型调用产生费用。')}>{job.busy?'运行中':(job.phase?'继续':'启动')+(analysis?'归因聚类':repair?'修复审查':'自动迭代')}</Button>}<Tag color="blue">{job.phase||'待启动'}</Tag></>:<> <Button disabled={locked||pending||!job.selected.length||!tasks.length||!job.exact||job.state==='取消'} onClick={()=>confirm('analyze','开始或继续归因？','将调用真实模型分析未处理题目并聚类。最多 '+opts.calls+' 次智能体请求，可能产生费用。')}>归因与聚类</Button>
 <Button type="primary" disabled={locked||pending||!tasks.length||!job.batches.length||!job.selected.length||job.state==='取消'} onClick={()=>confirm('optimize','确认分组并启动自动迭代？','真实模型及验证将计费。每批最多 '+opts.limit+' 次，验证试验总上限 '+opts.trials+'，含父版和保护集。')}>启动 / 继续迭代</Button>
 {!job.flow&&job.busy&&<Tag>如需跳过问题，请先暂停或等待本轮结束</Tag>}
</>}
 {pauseButton(job)}
 {job.busy&&<Button danger onClick={()=>confirm('cancel','取消作业？','将保留记录，不再继续派发。')}>取消</Button>}
 {pending&&<Button danger onClick={()=>{const reason=prompt('仅当复核确认原判分可信时填写理由。若标准有误，请在修正后由新实验导入。');if(reason)act('review',{reason})}}>确认原判分可信</Button>}
 <Button type={['完成','带待办完成'].includes(job.state)?'primary':'default'} onClick={()=>view('/jobs/'+id+'/report',true)}>查看报告</Button>
 <a href={base+'/jobs/'+id+'/report'} download={id+'.md'}>下载 MD</a>
 {!analysis&&!job.delta?.tasks&&<Button disabled={locked||!!job.published||!!job.delta?.tasks||!history.some(x=>x.state==='已接受')||!['完成','带待办完成'].includes(job.state)} onClick={()=>confirm('publish','发布到评测台版本库？','仅发布最终已接受的增量和回归卡，新建版本，不替换已有版本。')}>人工发布</Button>}
 {!job.flow&&history.some(x=>x.state==='已接受')&&!job.published&&<Button disabled={locked} onClick={()=>confirm('rollback','回滚最近已接受版本？','活动版本和回归库将退回父版，保留历史验证记录。')}>回滚</Button>}
 </Space>
 {job.busy&&<p>{job.events.at(-1)?.[2]}　{history.at(-1)?.progress}</p>}
 {!analysis&&(!job.selected.length||!tasks.length)&&<Alert type="warning" message="缺少必选题目，无法启动实验" description={<Link to={'/iteration/setup/'+job.source}>重新配置 Badcase 和完整评测集</Link>}/>}
 {pending&&<Alert type="error" message="评分可信度待复核，当前作业已暂停" description={job.dispute?.result?.reason}/>}
 {job.flow&&<div className="it-grid">{['客服','模拟用户','题目'].map(owner=><React.Fragment key={owner}>{box(owner+'已修复',issues.filter(x=>x.owner===owner&&x.status==='已修复').length+' / '+issues.filter(x=>x.owner===owner).length,'按独立问题统计')}</React.Fragment>)}</div>}
 {job.delta?.tasks&&<Alert message="含题目修订的组合版本仅保存在当前实验"/>}
 {job.published&&<Alert type="success" message={'已发布 '+JSON.stringify(job.published)}/>}
 {job.missing_reg.length>0&&<Alert type="warning" message="来源缺少部分历史回归题，不能自动采纳"/>}
 </Card>
 <Card>{renderTabs([
 ...(['roots','suite'] as const).filter(()=>job.flow===4).map(kind=>{
 const rows:D[]=job.findings?.[kind]||[]
 return {key:'find-'+kind,label:(kind==='roots'?'新根因 Badcase':'评测集问题集')+' · '+new Set(rows.map(r=>r.tid)).size,children:<>
 <p>{kind==='roots'?'保留出现新根因的候选版本与单点轨迹，供后续手动配置。未自动采纳或重跑。':'记录所有完整集失败，包括已采纳版本。失败原因待分析，可能来自客服、模拟用户、题目或评分。'}</p>
 <a href={base+'/jobs/'+id+'/findings/'+kind} download={id+'-'+kind+'.json'}>下载问题集 JSON（含题目、轨迹与版本增量）</a>
 <Table rowKey={(r:D)=>r.version+'-'+r.tid} dataSource={rows} columns={[
 {title:'题号',dataIndex:'tid'},{title:'修复批次',dataIndex:'group'},{title:'候选版本',render:(_,r:D)=><>{r.version} {status(r.state)}</>},
 {title:'记录原因',dataIndex:'reason'},{title:'试验轨迹',render:(_,r:D)=><Space wrap>{r.trials.map((v:D)=><span key={v.key}>{trial(v)}</span>)}</Space>}]}/></>}
 }),
 ...(job.flow===4?[{key:'reports',label:'迭代报告',children:<><h3>实验总结</h3>{json(job.summary_md||'全部批次结束后自动汇总')}{Object.entries(job.reports||{}).map(([name,md])=><details key={name}><summary>{name}</summary>{json(md)}</details>)}</>}]:[]),
 {key:'cases',label:'Badcase',children:<>{search}<Table rowKey="tid" dataSource={tasks.filter(matches)} expandable={{expandedRowRender:(x:D)=>issuesView(issues.filter(i=>i.tid===x.tid))}} columns={[
 {title:'题号',dataIndex:'tid'},failureColumn,{title:'来源试验',render:(_,x:D)=>dots(x.scores)},{title:'状态',render:(_,x:D)=><>{status(job.flow&&x.status==='待人工'?'已上报人工':x.status)}{!!x.skipped&&x.status!=='已搁置'&&<Tag>搁置 {x.skipped}</Tag>}</>},{title:'问题已修 / 全部',render:(_,x:D)=>x.count?x.done+' / '+x.count:'—'},{title:'最近验证',dataIndex:'version'},{title:'',render:(_,x:D)=><Space><Button onClick={()=>inspect(x.tid)}>多轨迹对照</Button>{!job.flow&&!history.length&&x.count>0&&<Button disabled={locked||pending} onClick={()=>act('recheck',{tid:x.tid})}>退回归因</Button>}</Space>} ]}/></>},
 ...(job.flow===4?[{key:'issues',label:repair?'来源归因':'归因分析',children:diagnosis},{key:'groups',label:repair?'输入批次':'聚类与分发',children:dispatch},{key:'repair',label:'自动修复',children:repairPanel}]:[
 {key:'issues',label:'问题与分发',children:<>{search}{issuesView(issues)}</>},
 {key:'groups',label:'修复批次',children:(job.batch_plan||job.batches).length?(job.batch_plan||job.batches).map((ids:string[])=>{const x=job.issues[ids[0]];return <Card size="small" key={x.id} title={x.owner+' · '+x.group}>{links(ids)}<p>{x.why}</p>{issuesView(ids.map(k=>job.issues[k]))}</Card>}):<Empty description="暂无待处理批次"/>},
 ]),
 {key:'validation',label:repair?'审查与验证':job.flow===4?'验证结果':'版本与验证',children:history.length?history.map(h=><Card size="small" key={h.id} title={job.id+'/'+h.id+' · '+h.group} extra={status(h.state)}>{links(h.issues)}{job.flow===4?null:h.reason}<p>{h.feedback}</p>{h.state==='待人工审批'&&<Button disabled={locked||!!job.published||h.issues.some((k:string)=>job.issues[k]?.status!=='待人工')} onClick={()=>{const reason=prompt('请审阅修改范围，说明批准原因。批准后仍需点击继续迭代，执行三关验证。');if(reason)act('approve',{key:h.id,reason})}}>批准进入验证</Button>}<details><summary>修改内容与校验记录</summary>{json({父版:h.parent,候选:h.version,变更:h.patch,审查:h.audit})}</details>{repair&&<><h4>独立审查</h4>{!Object.keys(h.reviews||{}).length&&<span>{h.state==='已拒绝'?'无审查记录':'等待审查结果'}</span>}{Object.entries(h.reviews||{}).map(([tid,v]:[string,any])=><div key={tid}>#{tid}　{status(v.verdict)}{v.summary}<p>{v.advice}</p>{v.existing_issues?.length>0&&<details><summary>无关的既有问题（仅记录）</summary><ul>{v.existing_issues.map((note:string,i:number)=><li key={i}>{note}</li>)}</ul></details>}<details><summary>逐维度证据 · {v.model}</summary>{json(v.checks)}</details></div>)}</>}{gates(h)}</Card>):<Empty description="尚无候选"/>},
 {key:'suite',label:'回归测试集',children:<><h3>回归测试集 · {Object.keys(job.reg).length} 条记录</h3>{issuesView(Object.values(job.reg),false,false)}<h3>完整评测集 · {job.selected.length} 道</h3>{job.selected.map((x:string)=><Tag key={x}>{x}</Tag>)}</>},
 {key:'manual',label:'人工上报 · '+issues.filter(x=>x.status==='待人工').length,children:<><Alert type="info" message= {job.flow?'已按题号退出自动队列，无需确认。其他批次继续运行。':'工具和代码问题仅上报。评分争议必须复核。'}/>{issuesView(issues.filter(x=>x.status==='待人工'),true,false)}</>},
 ...(!job.flow?[{key:'skipped',label:'已搁置 · '+issues.filter(x=>x.status==='已搁置').length,children:<><Alert message="恢复后回到跳过前的状态，不会自动调用模型。"/>{issuesView(issues.filter(x=>x.status==='已搁置'),true,false)}</>}]:[]),
 {key:'config',label:'配置与用量',children:<><div className="it-grid">{box('智能体请求',job.calls+' / '+opts.calls)}{box('验证试验预留',job.spent+' / '+opts.trials)}{box('验证模型 Token',usage.reduce((n,x)=>n+x.tokens,0))}{box('验证费用 USD',usage.length&&usage.every(x=>x.cost!=null)?usage.reduce((n,x)=>n+x.cost,0).toFixed(4):'未知')}{box('智能体 Token',job.usage.reduce((n:number,x:D)=>n+(x.tokens||0),0))}</div>
 <Button disabled={locked} onClick={()=>act('budget',{calls:opts.calls+100,trials:opts.trials+100,minutes:opts.minutes+60})}>增加 100 次请求、100 次试验与 60 分钟</Button>{json({基线:job.baseline,配置:opts,调用:job.usage})}</>},
 {key:'log',label:'运行记录',children:job.events.slice().reverse().map(([seq,t,x]:any[])=><p key={seq}><span className="muted">{time(t)}</span>　{x}</p>)}
 ])}</Card>
 {editing&&<Modal open footer={null} title={'分发问题 · '+editing.id} onCancel={()=>setEditing(undefined)}><Form layout="vertical" initialValues={{...editing,reason:''}} onFinish={async v=>{if(await act('route',{...v,key:editing.id}))setEditing(undefined)}}>
 <Form.Item name="owner" label="责任归属"><Select options={options(['客服','模拟用户','题目','评分','待确认'])}/></Form.Item>
 <Form.Item name="category" label="二级分类"><Input/></Form.Item><Form.Item name="group" label={'修复批次 · 同组件同名合并（'+editing.component+'）'}><Input/></Form.Item>
 <Form.Item name="depends" label="依赖问题"><Select mode="multiple" options={issues.filter(x=>x.id!==editing.id).map(x=>({value:x.id,label:x.id+' · '+x.category}))}/></Form.Item>
 <Form.Item name="reason" label="复核原因" rules={[{required:true}]}><Input.TextArea/></Form.Item><Button type="primary" htmlType="submit">保存分发</Button></Form></Modal>}
 </>
 }
 const ready=list.filter((x:D)=>x.ready)
 const sum=(key:string)=>ready.reduce((a:number,x:D)=>a+Number(x[key]||0),0)
 const domains:D={retail:'零售',airline:'航空',telecom:'电信'}
 const icons:D={retail:<ShoppingOutlined/>,airline:<SendOutlined/>,telecom:<PhoneOutlined/>}
 const filtered=(rows:D[])=>rows.filter(x=>(!area||x.domain===area)&&[x.name,x.id,x.origin,x.domain,domains[x.domain],x.state].join(' ').toLowerCase().includes(term.trim().toLowerCase()))
 const toolbar=<div className="filters"><Input allowClear prefix={<SearchOutlined/>} value={term} placeholder="搜索实验名称或 ID" onChange={e=>setTerm(e.target.value)}/><Select aria-label="业务领域" value={area} onChange={setArea} options={[{label:'全部领域',value:''},...Object.keys(domains).map(value=>({value,label:domains[value]}))]}/></div>
 const title=tab==='unresolved'?'未解决问题':tab==='setup'?(inputId?'新建修复审查实验':'新建归因聚类实验'):tab==='analysis'?'归因聚类实验':tab==='jobs'?job?.name||'修复审查实验':'Badcase 集'
 const back=tab==='setup'?(inputId?'/iteration/analysis':'/iteration'):tab==='jobs'&&id?(job?.stage==='analysis'?'/iteration/analysis':'/iteration/jobs'):''
 return <div className="iter">{modalHolder}{noticeHolder}<div className="heading"><div><h1>{title}</h1>
 {!tab&&<p>从已结束的评测实验中导入失败任务，开展归因与聚类。导入快照不调用模型。</p>}
 {tab==='jobs'&&!id&&<p>复用归因聚类结果，跟踪每个批次的修复、审查与验证。</p>}
 {tab==='analysis'&&<p>按根因归类失败任务，将可用同一方案修复的问题合并为批次。</p>}
 </div>{back?<Link className="back" to={back}>← 返回列表</Link>:!tab&&target?<Link to="/iteration">查看全部来源</Link>:null}</div>
 {!tab&&<>
 <div className="metrics">{[[<ExperimentOutlined/>,'来源实验',list.length],[<DatabaseOutlined/>,'已导入快照',ready.length],[<CheckCircleOutlined/>,'全部通过的题目',sum('ok')],[<WarningOutlined/>,'Badcase 题目',sum('bad')]].map(([icon,label,n])=><div key={String(label)}><i>{icon}</i><div>{label}<strong>{n}</strong></div></div>)}</div>
 <Card className="sources" title="评测实验" extra={toolbar}><Table rowKey="id" scroll={{x:900}} pagination={{hideOnSinglePage:true}} dataSource={filtered(list)} columns={[
 {title:'实验名称',render:(_,x:D)=><div className="source-name"><i className={x.domain}>{icons[x.domain]||<ExperimentOutlined/>}</i><div><b>{x.name}</b><div className="muted">{time(x.at)}</div></div></div>},
 {title:'领域 / 语言',render:(_,x:D)=><>{domains[x.domain]||x.domain}　<Tag>{String(x.language).toUpperCase()}</Tag></>},
 {title:'试验规模',render:(_,x:D)=>x.n+' 题 × '+x.k+' 次'},
 {title:'题目分布',render:(_,x:D)=>x.ready?<div className="split"><span>全过 {x.ok}</span><b>失败 {x.bad}</b><div><div style={{width:(100*x.ok/(x.ok+x.bad||1))+'%'}}/></div></div>:<span className="muted">未导入</span>},
 {title:'操作',align:'right',render:(_,x:D)=><Button type={x.ready?'primary':'default'} disabled={saving||!!(x.ready&&!x.bad)} onClick={async()=>{if(!x.ready&&!await act('import',{id:x.id}))return;nav('/iteration/setup/'+x.id)}}>{x.ready?x.bad?<>配置归因聚类 <ArrowRightOutlined/></>:'无失败任务':<><DownloadOutlined/>导入快照</>}</Button>} ]}/></Card></>}
 {tab==='setup'&&(s.error?<Alert message="加载题集失败"/>:s.data?inputId&&!input?<Alert type='error' message='分析记录不可用'/>:<Setup input={input} key={id+inputId} m={s.data} locked={locked} view={view} submit={async(d:D)=>{const v=await act('create',d);if(v)nav('/iteration/jobs/'+v.id)}}/>:<Spin/>)}
 {tab==='analysis'&&<Card title="分析实验与可复用的历史结果" extra={<Space wrap>{toolbar}<Button type="primary" onClick={()=>nav("/iteration")}>＋ 新建归因实验</Button></Space>}>
 <Table rowKey="id" pagination={{hideOnSinglePage:true}} scroll={{x:960}} dataSource={filtered(analysisList)} columns={[
 {title:'实验',render:(_,x:D)=><><Link to={'/iteration/jobs/'+x.id}><b>{x.name}</b></Link><div className="muted">{x.id}</div></>},
 {title:'类型',render:(_,x:D)=>x.stage==='analysis'?'独立分析':'历史快照'},
 {title:'状态',render:(_,x:D)=>status(x.state)},
 {title:'已归因 / 题数',render:(_,x:D)=>x.issues+' / '+x.total},
 {title:'自动批次',dataIndex:'batches_count'},
 {title:'创建时间',render:(_,x:D)=>time(x.created)},
 {title:'操作',render:(_,x:D)=><Space>{x.stage==='analysis'&&pauseButton(x)}{x.reusable?<Link to={repairLink(x)}>新建修复实验</Link>:<Link to={'/iteration/jobs/'+x.id}>查看分析</Link>}</Space>}]}/></Card>}
 {tab==='jobs'&&!id&&<Card title="修复审查与历史迭代记录" extra={<Space wrap>{toolbar}<Button type="primary" onClick={()=>nav("/iteration/analysis")}>＋ 新建修复实验</Button></Space>}><Table rowKey="id" pagination={{hideOnSinglePage:true}} scroll={{x:1080}} dataSource={filtered(repairList)} columns={[{title:'类型',render:(_,x:D)=>x.stage==='repair'?<Tag color='blue'>修复审查</Tag>:<Tag>历史迭代</Tag>},{title:'实验',render:(_,x:D)=><><Link to={'/iteration/jobs/'+x.id}><b>{x.name}</b></Link><div className="muted">{x.id}</div></>},{title:'领域',dataIndex:'domain'},{title:'状态',render:(_,x:D)=>status(x.state)},{title:'已解决 / Badcase',render:(_,x:D)=><>{x.resolved} / {x.total}<Progress size='small' percent={x.total?Number((100*x.resolved/x.total).toFixed(1)):0}/></>},{title:'未解决',render:(_,x:D)=>x.total-x.resolved},{title:'创建时间',render:(_,x:D)=>time(x.created)},{title:'操作',render:(_,x:D)=><Space><Link to={'/iteration/jobs/'+x.id}>查看详情</Link>{pauseButton(x)}<div>{deleting===x.id?<Space direction="vertical" size={4}>
 <span>仅移除此实验，保留本地归档和来源评测。</span>
 <Space><Button danger type="primary" loading={saving} onClick={async()=>{
 if(await act('delete',{id:x.id,rev:x.rev})){setDeleting(undefined);notice.success('实验已移除')}
 }}>确认删除</Button><Button disabled={saving} onClick={()=>setDeleting(undefined)}>取消</Button></Space>
 </Space>:<Button type="text" danger disabled={saving||x.busy||['分析中','迭代中'].includes(x.state)} onClick={()=>setDeleting(x.id)}>删除</Button>}</div></Space>}]}/>{legacy.map((x:D)=><Button key={x.id} onClick={()=>view('/legacy/'+x.id)}>旧版只读 · {x.name}</Button>)}</Card>}
 {tab==='unresolved'&&archive()}
 {tab==='jobs'&&id&&jobsView()}
 <Drawer open={!!evidence} width="85%" title={evidence?.trials?'对照原始试验':'证据与报告'} onClose={()=>setEvidence(undefined)}>{evidence?.trials?<Context data={evidence} id={id}/>:json(evidence)}</Drawer></div>
}
function Setup({m,input,locked,view,submit}:{m:D,input?:D,locked:boolean,view:(path:string)=>void,submit:(d:D)=>void}){
 const repair=!!input
 const modelRoles=Object.entries(roles).filter(([k])=>repair!==['diagnosis','clustering'].includes(k))
 const [badKeys,setBad]=useState<React.Key[]>([]),[filter,setFilter]=useState(0),[term,setTerm]=useState('')
 const rows:D[]=m.bad.filter((x:D)=>(!filter||failures(x)===filter)&&(x.id+' '+x.summary).toLowerCase().includes(term))
 const [keys,setKeys]=useState<React.Key[]>([]),[q,setQ]=useState('');
 const [form]=Form.useForm()
 const rate=Form.useWatch("minFullPercent",form)??95

 const ids:string[]=m.good.filter((r:D)=>!m.excluded.includes(r.id)).map((r:D)=>r.id);
 function random(){const n=Number(prompt('随机选取题数'));if(!Number.isInteger(n)||n<1||n>ids.length)return;const pool=[...ids];for(let i=pool.length-1;i>0;i--){const k=Math.floor(Math.random()*(i+1));[pool[i],pool[k]]=[pool[k],pool[i]]}setKeys(pool.slice(0,n))}
 const cols=[{title:'题号',dataIndex:'id',width:90},{title:'用户需求',dataIndex:'summary'},{title:'执行结果',render:(_:unknown,x:D)=>dots(x.scores)},{title:'耗时 (s)',dataIndex:'seconds',width:100},{title:'',width:90,render:(_:unknown,x:D)=><Button onClick={()=>view('/source/'+m.id+'/task?tid='+encodeURIComponent(x.id))}>详情</Button>}];
 return <Form layout="vertical" form={form} initialValues={{name:m.name+(repair?' · 修复审查':' · 归因聚类'),minFullPercent:95,repeat:3,limit:3,regression:2,calls:300,trials:500,minutes:180,concurrency:3,models:Object.fromEntries(Object.keys(roles).map(k=>[k,'deepseek/deepseek-flash']))}} onFinish={v=>submit({...v,stage:repair?"repair":"analysis",analysis_id:input?.id,source:m.id,selected:keys,badcase_ids:badKeys})}>
 <Card title={m.name}><Space><Tag color="green">通过 {m.good.length}</Tag><Tag color="red">失败 {m.bad.length}</Tag>不完整 {m.unknown.length+m.bad.filter((x:D)=>x.scores.includes(null)).length}</Space>
 <details><summary>锁定的客服、框架和模型配置</summary>{json(m.config)}</details>
 <div className="it-grid">{box('稳定通过',m.good.length)}{box('混合结果',m.bad.filter((x:D)=>x.scores.includes(1)&&!x.scores.includes(null)).length)}{box('全部失败',m.bad.filter((x:D)=>x.scores.every((n:number)=>n===0)).length)}{box('失败试验',m.bad.reduce((a:number,x:D)=>a+x.scores.filter((n:number)=>n===0).length,0))}</div>
 {!m.exact&&<Alert type="warning" message="快照不完整，仅可查看"/>}{!m.bad.length&&<Alert message="全部试验无有效失败，暂无可修复项"/>}</Card>
 {repair?<Alert type='info' message={'复用 '+input.name+' · '+input.id+' ｜ '+input.total+' 题 · '+input.batches_count+' 个自动批次'} description='从冻结的原始版本独立开始，不继承旧实验的修复和审查结论。'/>:<Card title={'本轮 Badcase · 已选 '+badKeys.length+' / '+m.bad.length+' 道'} extra={<Tag color="blue">覆盖 {m.bad.filter((x:D)=>badKeys.includes(x.id)).reduce((n:number,x:D)=>n+failures(x),0)} 次失败</Tag>}>
 <p className="muted">至少勾选一道。每题保留全部试验用于对照，缺失不计为失败。每轮从来源版本独立开始。</p>
 <Space wrap><Button onClick={()=>setBad(Array.from(new Set([...badKeys,...rows.map(x=>x.id)])))}>全选筛选结果</Button><Button onClick={()=>setBad([])}>清空选择</Button>
 <Select style={{width:155}} value={filter} onChange={setFilter} options={[0,...Array.from(new Set<number>(m.bad.map(failures))).sort((a,b)=>a-b)].map(n=>({value:n,label:n?'失败 '+n+' 次':'全部失败次数'}))}/>
 <Input.Search allowClear placeholder="搜索失败题号或需求" onChange={e=>setTerm(e.target.value.trim().toLowerCase())}/></Space>
 <Table rowKey="id" style={{marginTop:16}} rowSelection={{selectedRowKeys:badKeys,onChange:setBad,preserveSelectedRowKeys:true}} dataSource={rows} columns={[...cols.slice(0,2),failureColumn,...cols.slice(2)]}/></Card>}
 {repair&&<Card title={'完整评测集 · 已选 '+keys.length+' / '+ids.length}>
 <p className="muted">仅可选择原实验通过题，题目正文只供验证使用。选择按钮作用于全部成功题。</p>
 <Space wrap><Button onClick={()=>setKeys(ids)}>全选</Button><Button onClick={()=>setKeys([])}>取消全选</Button><Button onClick={()=>setKeys(ids.filter(k=>!keys.includes(k)))}>反选</Button><Button onClick={random}>随机 N 道</Button><Input.Search allowClear placeholder="按题号或需求搜索" onChange={ev=>setQ(ev.target.value.toLowerCase())}/></Space>
 <Table rowKey="id" style={{marginTop:16}} rowSelection={{selectedRowKeys:keys,onChange:setKeys,preserveSelectedRowKeys:true}} columns={cols} dataSource={m.good.filter((r:D)=>ids.includes(r.id)&&(r.id+' '+r.summary).toLowerCase().includes(q))}/></Card>}
 <Card title="角色与调用配置" extra="各角色独立上下文 · 使用本机 DeepSeek 连接">
 <Form.Item name="name" label="实验名称" rules={[{required:true}]}><Input/></Form.Item>
 <Row gutter={16}>{modelRoles.map(([k,v])=><Col key={k} span={6}><Form.Item name={['models',k]} label={v+' Agent'} rules={[{required:true}]}><Input/></Form.Item></Col>)}</Row>
 </Card>
 {repair?<Card title="验证门槛与资源上限" extra={<Select placeholder="套用预设" options={options(['快速','标准','严格'])} onChange={v=>{const [repeat,regression]=v==='严格'?[5,3]:v==='快速'?[1,1]:[3,2];form.setFieldsValue({repeat,regression})}}/>}>
 <Row gutter={16}>{Object.entries({minFullPercent:'完整集最低通过率（%）',repeat:'单点每题次数',regression:'回归次数',limit:'每批最大修复次数',concurrency:'验证并发',calls:'三角色总请求上限',trials:'验证试验上限',minutes:'运行时长上限（分钟）'}).map(([k,v])=><Col key={k} span={6}><Form.Item name={k} label={v} rules={[{required:true}]}><InputNumber style={{width:'100%'}} min={1} max={k==="minFullPercent"?100:undefined} precision={0}/></Form.Item></Col>)}</Row>
 <Alert type="info" message={'完整集 '+keys.length+' 题，每批每题一次，最多允许失败 ' + Math.floor(keys.length*(100-rate)/100) + ' 题。单点、回归须全过。题目修订只测单点。请求上限不含 τ 试验内部调用。'}/>
 <p>逐批先审查，审查通过后再验证，验证达标才采纳。存疑或不通过均反馈重修，达到上限或无法修复时上报。题目修订单独保存，工具、代码和评分问题整题上报。</p>

 </Card>:<Card title="分析资源上限"><Form.Item label="模型请求上限" name="calls" rules={[{required:true}]}><InputNumber min={1} max={10000}/></Form.Item><Form.Item label="运行时长（分钟）" name="minutes" rules={[{required:true}]}><InputNumber min={1} max={1440}/></Form.Item>分析完成后保存批次与分发结果，不自动启动修复。</Card>}
 <Button type="primary" htmlType="submit" disabled={locked||!m.exact||!(repair?keys.length:badKeys.length)}>{repair?'创建修复审查实验':'创建归因聚类实验'}</Button></Form>
}

