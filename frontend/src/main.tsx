import Reliability from './Reliability';
import {labelFor} from './release';
import {AirlineOverview,AirlineScore,TelecomOverview,TelecomScore,DeviceHistory} from './DomainResults';
import React, {useState,useEffect,useRef} from 'react';
import {createRoot} from 'react-dom/client';
import {BrowserRouter,Navigate,NavLink,useLocation,Routes,Route,Link,useNavigate,useParams} from 'react-router-dom';
import {QueryClient,QueryClientProvider,useQuery,useQueryClient} from '@tanstack/react-query';
import {ConfigProvider,Button,Table,Tag,Select,AutoComplete,Input,InputNumber,Form,Modal,Tabs,Alert,Spin,Progress,Empty,Drawer,message,Checkbox} from 'antd';
import {CheckCircleOutlined,FieldTimeOutlined,BarChartOutlined,ApartmentOutlined,ToolOutlined,MenuFoldOutlined,MenuUnfoldOutlined,SearchOutlined,ExceptionOutlined,ExperimentOutlined,PlusOutlined,ArrowLeftOutlined,SwapOutlined,ImportOutlined,StopOutlined,ThunderboltOutlined} from '@ant-design/icons';
import * as echarts from 'echarts';
import './style.css';
import Iteration from './Iteration';
import './versions.css';
import {evaluationStatus, failedDimensions, failureReason, dimensionLabels} from './evaluation';
import {EfficiencyDashboard,TrialEfficiency,duration} from './Efficiency';
import {ToolAnalytics} from './Tools';
import {ToolPathCompare} from './ToolPath';
import {DbDiff} from './DbDiff';
import {api} from './api';
import {Retests} from './Retests';
import {ExperimentReport} from './ExperimentReport';
import {ExecutionVersionFields,checkedVersions} from './ExecutionVersions';
import {FailedRetests} from './FailedRetests';
type Data=Record<string,any>;
const queryClient=new QueryClient();
const percent=(n:number|null)=>n==null?'—':(n*100).toFixed(1)+'%';
const statusLabel:Data={running:'运行中',completed:'已完成',failed:'运行失败',stopped:'已停止',stopping:'正在停止',interrupted:'已中断'};
const fmt=(n:number)=>n<60? n.toFixed(1)+'s':(n/60).toFixed(1)+'min';
function Json({value}:{value:any}){return <pre>{JSON.stringify(value,null,2)}</pre>}
function Stat({label,value,sub}:{label:string,value:React.ReactNode,sub?:string}){return <div className="stat"><span>{label}</span><strong>{value}</strong>{sub&&<small>{sub}</small>}</div>}
function Chart({option}:{option:any}){
 const ref=useRef<HTMLDivElement>(null);
 useEffect(()=>{const chart=echarts.init(ref.current!);chart.setOption(option);const observer=new ResizeObserver(()=>chart.resize());observer.observe(ref.current!);return()=>{observer.disconnect();chart.dispose()}},[option]);
 return <div ref={ref} style={{height:240}}/>
}
import './workspace.css'
function Shell(){
 const {pathname,search}=useLocation()
 const [compact,toggle]=useState(false)
 useEffect(()=>{window.scrollTo(0,0)},[pathname])
 const route=pathname.split('/')[2]
 const page=pathname.startsWith('/iteration')?({jobs:'修复审查',analysis:'归因聚类',unresolved:'未解决问题',setup:search.includes('analysis=')?'配置修复审查':'配置归因聚类'} as Record<string,string>)[route]||'Badcase 集':pathname==='/'?'实验管理':pathname==='/compare'?'实验比较':pathname==='/new'?'新建实验':'实验详情'

 const iter=useLocation().pathname.startsWith('/iteration');
 const item=(url:string,icon:React.ReactNode,label:string,active:boolean)=><Link key={url} to={url} title={label} aria-current={active?'page':undefined} className={'nav'+(active?' active':'')}>{icon}<span>{label}</span></Link>
 return <div className={'shell'+(compact?' compact':'')}><aside>
 <Link className="brand" to="/" aria-label="EvalLoop"><svg width="36" height="36" viewBox="0 0 36 36"><rect width="36" height="36" rx="11" fill="#526bff"/><path d="M18 18C13 8 6 11 6 18S13 28 18 18 30 8 30 18 23 28 18 18Z" fill="none" stroke="white" strokeWidth="3.2"/><circle cx="29" cy="11" r="3.3" fill="#60ebce"/></svg><b>EvalLoop</b></Link>
 <div className="navlabel">评测平台</div>
 {item('/',<ExperimentOutlined/>,'实验管理',!iter&&pathname!='/compare')}
 {item('/compare',<SwapOutlined/>,'实验比较',pathname==='/compare')}
 <div className="navlabel">自动迭代</div>
 {item('/iteration',<ImportOutlined/>,'Badcase 集',iter&&!route)}
 {item('/iteration/analysis',<ApartmentOutlined/>,'归因聚类实验',iter&&(route==='analysis'||route==='setup'&&!search.includes('analysis=')))}
 {item('/iteration/jobs',<ToolOutlined/>,'修复审查实验',iter&&(route==='jobs'||route==='setup'&&search.includes('analysis=')))}
 {item('/iteration/unresolved',<ExceptionOutlined/>,'未解决问题',iter&&route==='unresolved')}
 <div className="sidefoot"><i/>本地工作区</div></aside>
 <main><div className="topline"><div><Button type="text" aria-label="切换侧栏" onClick={()=>toggle(!compact)} icon={compact?<MenuUnfoldOutlined/>:<MenuFoldOutlined/>}/><Link to={iter?'/iteration':'/'}>{iter?'自动迭代':'评测平台'}</Link><span>/</span><b>{page}</b></div>
 <Link className="switch-app" to={iter?'/':'/iteration'}><SwapOutlined/>{iter?'进入评测平台':'进入自动迭代'}</Link></div>
 <Routes><Route path="/iteration/audit/*" element={<Navigate replace to="/iteration/jobs"/>}/><Route path="/" element={<Home/>}/><Route path="/new" element={<NewExperiment/>}/><Route path="/experiments/:id" element={<Detail/>}/><Route path="/compare" element={<Compare/>}/><Route path="/iteration/*" element={<Iteration/>}/></Routes></main></div>
}
function Home(){
 const [keyword,search]=useState("")
 const nav=useNavigate();const client=useQueryClient();const [selected,setSelected]=useState<React.Key[]>([]);
 const q=useQuery({queryKey:['experiments'],queryFn:()=>api('/experiments'),refetchInterval:3000});
 const data:Data[]=q.data||[];
 return <><div className="heading"><div><div className="eyebrow">EXPERIMENTS</div><h1>实验管理</h1><p>配置实验，观察执行，逐题理解 Agent 的表现。</p></div><div className="actions"><Button type="primary" size="large" icon={<PlusOutlined/>} onClick={()=>nav('/new')}>新建实验</Button></div></div>
 <div className="metrics">{[[<ExperimentOutlined/>,'全部实验',data.length],[<FieldTimeOutlined/>,'运行中',data.filter(x=>x.status==='running').length],[<CheckCircleOutlined/>,'已完成实验',data.filter(x=>x.status==='completed').length],[<BarChartOutlined/>,'已评分试验',data.reduce((s,x)=>s+x.scored,0)]].map(([icon,label,n])=><div key={String(label)}><i>{icon}</i><div>{label}<strong>{n}</strong></div></div>)}</div>
 <section><div className="sectionhead"><h2>实验记录 <small>{data.length}</small></h2><div className="actions"><Input prefix={<SearchOutlined/>} style={{width:200}} placeholder="搜索实验名称" allowClear onChange={e=>search(e.target.value)}/><Button disabled={selected.length<2} onClick={()=>nav('/compare?ids='+selected.join(','))}>比较所选实验 {selected.length>0&&"("+selected.length+")"}</Button></div></div>
 {q.error&&<Alert type="error" message={String(q.error)}/>}<Table<Data> rowKey="id" loading={q.isLoading} className="home-table" scroll={{x:1100}} pagination={{hideOnSinglePage:true}} dataSource={data.filter(x=>x.name.toLowerCase().includes(keyword.trim().toLowerCase()))} rowSelection={{preserveSelectedRowKeys:true,selectedRowKeys:selected,onChange:setSelected}} columns={[
 {title:'实验',dataIndex:'name',render:(v,record)=><Link to={'/experiments/'+record.id}><b>{v}</b><div className="muted mini">{record.config.agent_model}</div></Link>},
 {title:'场景',render:(_,r)=><>{r.config.domain} <Tag>{r.config.language}</Tag></>},
 {title:'客服 Agent',render:(_,r)=>labelFor(r.agent_version_info)},{title:'评测框架版本',render:(_,r)=><>{labelFor(r.framework)}{r.origin&&<Tag color="purple">{r.origin.kind==='failed_batch'?'批量重测':'单题重测'}</Tag>}</>},
 {title:'状态',dataIndex:'status',render:v=><Tag color={v==='completed'?'green':v==='running'?'blue':'default'}>{statusLabel[v]||v}</Tag>},
 {title:'已评分 / 计划',render:(_,r)=>r.scored+' / '+r.planned},{title:'平均奖励',render:(_,r)=>percent(r.reward)},
 {title:'运行错误',dataIndex:'errors'},{title:'创建时间',dataIndex:'created',render:v=>new Date(v*1000).toLocaleString()}
 ]}/></section></>
}
function NewExperiment(){
 const [form]=Form.useForm();const nav=useNavigate();const [selection,setSelection]=useState<React.Key[]>([]);const [preview,setPreview]=useState<Data|null>(null);const [busy,setBusy]=useState(false);const [pending,setPending]=useState<Data|null>(null);
 const domain=Form.useWatch('domain',form)||'retail',language=Form.useWatch('language',form)||'zh',subset=Form.useWatch('subset',form)||'retail_50';
 const tasksVersion=Form.useWatch('tasks_version',form)||'builtin-v1';
 const c=useQuery({queryKey:['catalog',domain,language,tasksVersion],queryFn:()=>api('/catalog?'+new URLSearchParams({domain,language,tasks_version:tasksVersion}))});
 const t=useQuery({queryKey:['tasks',domain,language,subset,tasksVersion],queryFn:()=>api('/tasks?'+new URLSearchParams({domain,language,subset,tasks_version:tasksVersion}))});
 const subsetInfo=c.data?.subsets?.find((s:Data)=>s.name===subset&&s.domain===domain);
 useEffect(()=>setSelection([]),[domain,language,subset,tasksVersion]);
 useEffect(()=>{if(c.data&&!c.isFetching&&!c.data.subsets.some((s:Data)=>s.domain===domain&&s.name===subset))form.setFieldValue('subset',c.data.subsets.find((s:Data)=>s.count>0)?.name||'version_all')},[c.data,c.isFetching,domain,subset,form]);
 useEffect(()=>{for(const field of ['framework_version','tasks_version'])form.setFieldValue(field,'builtin-v1')},[domain,language]);
 async function launch(){
  try{const value=await form.validateFields();if(!selection.length){message.warning('请至少选择一道题目');return}
   const model_pricing:Data={};for(const [model,price] of Object.entries(value.model_pricing||{})){const p=price as Data;if(p.input==null&&p.output==null&&p.cached_input==null)continue;if(p.input==null||p.output==null){message.warning('配置单价时，请同时填写输入和输出单价');return}model_pricing[model]=p;}
   setBusy(true);const payload={...value,model_pricing,task_ids:selection};const check=await api('/preflight',payload);setBusy(false);
   setPending({payload:{...payload,...checkedVersions(check)},check});
  }catch(e){message.error(String(e));setBusy(false)}
 }
 const pricingValues=Form.useWatch([],form)||{};
 const pricingModels=[...new Set(['agent_model','user_model','judge_model','assertion_model','analysis_model'].map(k=>pricingValues[k]||'deepseek/deepseek-flash'))] as string[];
 const options=(c.data?.models||[]).map((v:string)=>({value:v,label:v}));
 return <><Link to="/"><ArrowLeftOutlined/> 返回实验</Link><div className="heading"><div><div className="eyebrow">NEW EXPERIMENT</div><h1>建立一次实验</h1><p>题目、Agent 与模型设置将随实验保存。</p></div><Button type="primary" size="large" loading={busy} onClick={launch}>预检并启动</Button></div>
 <Form form={form} layout="vertical" initialValues={{name:'零售客服实验',agent:'llm_agent',agent_version:'builtin-v1',framework_version:'builtin-v1',tasks_version:'builtin-v1',domain:'retail',language:'zh',subset:'retail_50',agent_model:'deepseek/deepseek-flash',user_model:'deepseek/deepseek-flash',judge_model:'deepseek/deepseek-flash',assertion_model:'deepseek/deepseek-flash',analysis_model:'deepseek/deepseek-flash',trials:1,concurrency:1,max_steps:200}}>
 <section><h2>实验设置</h2><div className="formgrid"><Form.Item name="name" label="实验名称" rules={[{required:true}]}><Input/></Form.Item>
 <Form.Item name="domain" label="业务领域"><Select onChange={v=>form.setFieldsValue({agent_version:'builtin-v1',framework_version:'builtin-v1',tasks_version:'builtin-v1',subset:v+'_50'})} options={(c.data?.domains||[]).map((d:Data)=>({value:d.name,label:d.name+(d.available?'':' · 待适配'),disabled:!d.available}))}/></Form.Item>
 <ExecutionVersionFields domain={domain} language={language}/>
 <Form.Item name="language" label="语言"><Select options={(c.data?.languages||[]).map((x:string)=>({value:x,label:x}))}/></Form.Item>
 <Form.Item name="subset" label="题目集"><Select loading={c.isFetching} options={(c.data?.subsets||[]).filter((s:Data)=>s.domain===domain).map((s:Data)=>({value:s.name,label:s.name+' · '+s.count+' 题'+(s.count!==s.original_count?'（当前语言 / 原始 '+s.original_count+' 题）':''),disabled:!s.count||!!s.error}))}/></Form.Item>
 <Form.Item name="trials" label="每题重复次数"><InputNumber min={1} max={20}/></Form.Item><Form.Item name="concurrency" label="并发试验"><InputNumber min={1} max={8}/></Form.Item><Form.Item name="max_steps" label="每次最大步数"><InputNumber min={1} max={500}/></Form.Item></div></section>
 <section><h2>模型配置</h2><p className="muted">当前凭据 {Object.entries(c.data?.credentials||{}).map(([k,v])=><Tag key={k} color={v?'green':'default'}>{k} {v?'已配置':'缺失'}</Tag>)}</p><div className="formgrid">
 {([['agent_model','客服模型'],['user_model','模拟顾客'],['judge_model','沟通裁判'],['assertion_model','自然语言断言裁判'],['analysis_model','独立DB归因模型（按需调用）']] as const).map(([key,label])=><Form.Item key={key} name={key} label={label} rules={[{required:true}]}><AutoComplete options={options} placeholder="选择或输入 provider/model"/></Form.Item>)}</div></section>
 <section><h2>模型费用单价 <Tag>可选 · USD / 百万 Token</Tag></h2><p className="muted">不填写时使用本地价格库。未知价格显示 —，不会当作免费。填写后随实验保存；缓存价留空表示全部输入按统一输入单价估算。</p>{pricingModels.map(model=><div key={model}><h3 className="mini">{model}</h3><div className="formgrid"><Form.Item name={['model_pricing',model,'input']} label="输入单价"><InputNumber min={0} precision={6} placeholder="例如 0.28"/></Form.Item><Form.Item name={['model_pricing',model,'output']} label="输出单价"><InputNumber min={0} precision={6} placeholder="按实际提供商填写"/></Form.Item><Form.Item name={['model_pricing',model,'cached_input']} label="缓存输入单价"><InputNumber min={0} precision={6} placeholder="可选，需API上报缓存量"/></Form.Item></div></div>)}</section>
 <section><div className="sectionhead"><h2>选择题目 <small>当前可用 {t.data?.length??'—'} · 已选 {selection.length}</small></h2><div className="actions"><Button disabled={t.isFetching||!t.data?.length} onClick={()=>setSelection((t.data||[]).slice(0,1).map((x:Data)=>x.id))}>第一题</Button><Button disabled={t.isFetching||!t.data?.length} onClick={()=>setSelection((t.data||[]).slice(0,5).map((x:Data)=>x.id))}>前五题</Button><Button disabled={t.isFetching||!t.data?.length} onClick={()=>setSelection((t.data||[]).map((x:Data)=>x.id))}>全部</Button></div></div>
 {c.error&&<Alert type="error" showIcon message={'题目集信息加载失败：'+String(c.error)}/>}
 {subsetInfo?.error?<Alert type="error" showIcon message={subsetInfo.error}/>:subsetInfo&&subsetInfo.count<subsetInfo.original_count&&<Alert type="warning" showIcon message={'当前语言 '+language+' 可用 '+subsetInfo.count+' / '+subsetInfo.original_count+' 道题'} description="所选题集按原始题目 ID 定义；当前语言数据只覆盖其中一部分，列表展示两者的交集。切换 en 可使用原始英文完整题集；不会自动混入其他语言的题目。" style={{marginBottom:16}}/>}
 {t.error&&<Alert type="error" message={String(t.error)}/>}<Table<Data> size="small" rowKey="id" loading={t.isLoading} dataSource={t.data||[]} rowSelection={{selectedRowKeys:selection,onChange:setSelection,preserveSelectedRowKeys:false}} columns={[{title:'题目 ID',dataIndex:'id',width:180},{title:'顾客需求',render:(_,r)=><span className="clamp">{r.task.user_scenario?.instructions?.reason_for_call||'查看题目详情'}</span>},{title:'',render:(_,r)=><Button type="link" onClick={()=>setPreview(r)}>预览</Button>}]} pagination={{pageSize:8}}/></section></Form>
 <Modal title="启动付费模型调用？" open={!!pending} confirmLoading={busy} okText="确认启动" cancelText="取消" onCancel={()=>setPending(null)} onOk={async()=>{setBusy(true);try{const result=await api('/experiments',pending?.payload);nav('/experiments/'+result.id)}catch(e){message.error(String(e));setPending(null)}finally{setBusy(false)}}}><p>{pending?.check.tasks} 道题，共 {pending?.check.calls} 通会话。</p><p>客服 Agent：{pending&&labelFor(pending.check.agent_version)}</p><p>评测框架：{pending&&labelFor(pending.check.framework)}</p><p>题目版本：{pending&&labelFor(pending.check.versions.tasks)}</p><p>{pending?.check.notice}</p></Modal><Drawer width={650} title="题目详情" open={!!preview} onClose={()=>setPreview(null)}><Json value={preview}/></Drawer></>
}
function Messages({messages}:{messages:Data[]}){
 const [filter,setFilter]=useState('all');
 return <><Select style={{width:160,marginBottom:16}} value={filter} onChange={setFilter} options={['all','user','assistant','tool'].map(x=>({value:x,label:({all:'全部事件',user:'顾客',assistant:'客服',tool:'工具'} as Data)[x]}))}/>
 {messages.filter(m=>filter==='all'||m.role===filter).map((m,i)=><div className={'event '+m.role} key={i}><div className="eventhead"><Tag color={m.role==='tool'?'orange':m.role==='user'?'blue':'purple'}>{({tool:'工具返回',user:'顾客',assistant:'客服',system:'系统'} as Data)[m.role]||m.role}</Tag><small>{m.timestamp||''}</small></div>
 {m.content&&<div className="content">{m.role==='tool'?<details><summary>展开工具返回</summary><pre>{prettyContent(m.content)}</pre></details>:m.content}</div>}
 {m.tool_calls?.map((call:Data)=><details open key={call.id}><summary><b>{call.name}</b></summary><Json value={call.arguments}/></details>)}</div>)}</>
}
function prettyContent(value:string){try{return JSON.stringify(JSON.parse(value),null,2)}catch{return value}}
function Score({reward,experimentId,trialKey}:{reward:Data,experimentId?:string,trialKey?:string}){
 const basis=reward.reward_basis||[];
 const rows=[['DB','数据库终态匹配结果',reward.db_check],['ENV_ASSERTION','环境断言',reward.env_assertions],['COMMUNICATE','必要沟通',reward.communicate_checks],['NL_ASSERTION','自然语言断言',reward.nl_assertions],['ACTION','参考操作匹配',reward.action_checks]];
 return <><div className="scorebanner"><span>最终奖励</span><strong>{reward.reward}</strong><small>计分维度 {basis.join(' × ')}</small></div>
 {rows.map(([key,label,value])=><details className="scoreitem" key={String(key)} open><summary>{label as string} <Tag color={basis.includes(key)?'blue':'default'}>{basis.includes(key)?'参与总分':'诊断 / 未计分'}</Tag>{basis.includes(key)&&typeof reward.reward_breakdown?.[key as string]==='number'&&<Tag color={reward.reward_breakdown[key as string]===1?'green':'red'}>{reward.reward_breakdown[key as string]===1?'通过':'未通过'}</Tag>}<span>{reward.reward_breakdown?.[key as string]??'—'}</span></summary>
 {!value||(Array.isArray(value)&&!value.length)?<p className="muted">{Array.isArray(value)?'无适用条件；本项未进行实质检查。':'无执行数据；请核对计分规则。'}</p>:<Json value={value}/>}
 {key==='DB'&&reward.db_check?.db_match===false&&experimentId&&trialKey&&<DbDiff experimentId={experimentId} trialKey={trialKey}/>}</details>)}<details><summary>原始评分及解释</summary><Json value={reward}/></details></>
}
function Detail(){
 const {id}=useParams();const client=useQueryClient();const [caseId,setCaseId]=useState(new URLSearchParams(location.search).get('case')||'');const [trialKey,setTrialKey]=useState(new URLSearchParams(location.search).get('trial')||'');const [snapshot,setSnapshot]=useState<Data|null>(null);
 const [mainTab,setMainTabState]=useState(new URLSearchParams(location.search).get('tab')==='report'?'report':new URLSearchParams(location.search).get('case')?'cases':'default');const [caseTab,setCaseTab]=useState(['efficiency','tools','path','score','retest'].includes(new URLSearchParams(location.search).get('view')||'')?new URLSearchParams(location.search).get('view')!:'trace');const [onlyFailed,setOnlyFailed]=useState(false);
 function setMainTab(value:string){setMainTabState(value);const params=new URLSearchParams(location.search);if(value==='report')params.set('tab','report');else params.delete('tab');history.replaceState(null,'',location.pathname+(params.size?'?'+params.toString():'')+(value==='report'?location.hash:''))}
 useEffect(()=>{const params=new URLSearchParams(location.search);setCaseId(params.get('case')||'');setTrialKey(params.get('trial')||'');setMainTab(params.get('tab')==='report'?'report':params.get('case')?'cases':'default');setCaseTab(params.get('view')||'trace');setOnlyFailed(false)},[id]);
 const q=useQuery({queryKey:['experiment',id],queryFn:()=>api('/experiments/'+id),refetchInterval:(q)=>['running','stopping'].includes(q.state.data?.status)?5000:false});
 useEffect(()=>{let source:EventSource|undefined;if(q.data?.status==='running'){source=new EventSource('/api/experiments/'+id+'/events?after='+(q.data.events.at(-1)?.seq||0));let last=Date.now();source.onmessage=()=>{if(Date.now()-last>3500&&!client.isFetching({queryKey:['experiment',id]})){last=Date.now();client.invalidateQueries({queryKey:['experiment',id]})}};source.addEventListener('finished',()=>{source?.close();client.invalidateQueries({queryKey:['experiment',id]})})}return()=>source?.close()},[id,q.data?.status]);
 if(q.error&&!q.data)return <Alert type='error' message={String(q.error)}/>;if(!q.data)return <Spin/>;
 const d=q.data;const tel=d.config.domain==='telecom',air=d.config.domain==='airline';const selected=d.tasks.find((t:Data)=>t.id===(caseId||d.tasks[0]?.id));const caseRuns=d.runs.filter((r:Data)=>r.task_id===selected?.id);
 const caseMetrics=(d.efficiency_trials||[]).filter((r:Data)=>r.task_id===selected?.id);const currentMetric=caseMetrics.find((r:Data)=>r.key===trialKey)||caseMetrics[0];
 const run=currentMetric?caseRuns.find((r:Data)=>r.key===currentMetric.key):caseRuns[0];
 const trialTools=d.tool_analytics?.trials?.find((t:Data)=>t.key===(currentMetric?.key||run?.key));
 const failures=d.runs.filter((r:Data)=>evaluationStatus(r)==='failed');
 const passedCount=d.runs.filter((r:Data)=>evaluationStatus(r)==='passed').length;
 const visibleTasks=onlyFailed?d.tasks.filter((t:Data)=>failures.some((r:Data)=>r.task_id===t.id)):d.tasks;
 function inspectFailure(record:Data){
  setCaseId(record.task_id);setTrialKey(record.key);setMainTab('cases');setCaseTab('score');
  const params=new URLSearchParams({case:record.task_id,trial:record.key,view:'score'});
  history.replaceState(null,'',location.pathname+'?'+params.toString());
 }
 function inspectEfficiency(record:Data){setCaseId(record.task_id);setTrialKey(record.key);setMainTab('cases');setCaseTab('efficiency');history.replaceState(null,'',location.pathname+'?'+new URLSearchParams({case:record.task_id,trial:record.key,view:'efficiency'}).toString())}
 function inspectTools(record:Data){setCaseId(record.task_id);setTrialKey(record.key);setMainTab('cases');setCaseTab('tools');history.replaceState(null,'',location.pathname+'?'+new URLSearchParams({case:record.task_id,trial:record.key,view:'tools'}).toString())}
 const events=d.events.filter((e:Data)=>e.trial===(currentMetric?.key||run?.key||selected?.id+'__0')&&e.phase!=='scoring');
 const liveMessages=events.filter((e:Data)=>e.type==='model_call_finished'||e.type==='tool_call_finished').map((e:Data)=>e.payload.message||e.payload.result);
 const toolEvents=d.events.filter((e:Data)=>e.type==='tool_call_finished'&&e.phase!=='scoring');
 const usage={agent:d.efficiency?.roles?.agent?.total_tokens,user:d.efficiency?.roles?.user?.total_tokens};
 return <><Link to="/"><ArrowLeftOutlined/> 实验记录</Link><div className="heading"><div><div className="eyebrow">EXPERIMENT / {id?.slice(0,8)}</div><h1>{d.name}</h1><Tag>{statusLabel[d.status]}</Tag><span className="muted">{d.config.domain} / {d.config.language} · 自定义评测配置</span></div><div className="actions">{["retail","airline","telecom"].includes(d.config.domain)&&d.status==="completed"&&<Link to={"/iteration?source="+id}><Button>转入自动迭代</Button></Link>}<FailedRetests experiment={d}/>{d.status==='running'&&<Button danger icon={<StopOutlined/>} onClick={async()=>{await api('/experiments/'+id+'/stop',{});client.invalidateQueries()}}>停止实验</Button>}</div></div>
 <div className="version-banner"><Tag color="purple">客服 · {labelFor(d.agent_version_info)}</Tag><Tag color="blue">框架 · {labelFor(d.framework)}</Tag><Tag>题集 · {labelFor(d.versions?.tasks)}</Tag>{d.origin&&<><Tag color="purple">{d.origin.kind==='failed_batch'?'错误任务批量重测':'单题重测'}</Tag><Link to={'/experiments/'+d.origin.experiment_id+(d.origin.task_id?'?'+new URLSearchParams({case:d.origin.task_id,trial:d.origin.trial_key,view:'retest'}):'')}>返回来源实验</Link></>}</div>
 <div className="stats"><Stat label="已评分 / 计划" value={d.scored+' / '+d.planned}/><Stat label="平均奖励" value={percent(d.reward)} sub="分母为已评分试验"/><Stat label="运行错误" value={d.errors}/><Stat label="实验耗时" value={fmt(d.elapsed)} sub="墙钟时间"/></div>
 <div className="outcome-summary"><Tag color="green">通过 {passedCount} 次</Tag><Button danger type="link" onClick={()=>setMainTab('stats')}>未通过 {failures.length} 次（{new Set(failures.map((r:Data)=>r.task_id)).size} 道题）</Button><span className="muted">运行错误 {d.errors} 次 · 未评分 {Math.max(0,d.planned-d.scored-d.errors)} 次</span></div>
 <Progress percent={Math.round((d.scored+d.errors)/d.planned*100)} strokeColor="#4263eb"/><p className="muted mini">当前范围 {d.config.task_ids.length} 道题；统计仅覆盖本次选择，完整官方评测范围需另行核对。</p>
 <Tabs activeKey={mainTab==='default'?(d.config.trials>1?'reliability':tel||air?'stats':'efficiency'):mainTab} onChange={setMainTab} items={[{key:'reliability',label:'多次评测与稳定性',children:<Reliability key={id} d={d} inspect={inspectFailure} Messages={Messages}/>},{key:'efficiency',label:'执行仪表盘',children:<EfficiencyDashboard summary={d.efficiency} trials={d.efficiency_trials||[]} onInspect={inspectEfficiency} onTools={()=>setMainTab('tools')}/>},{key:'tools',label:tel?'客服工具':'工具调用',children:<ToolAnalytics data={d.tool_analytics} onInspect={inspectTools}/>},...(tel?[{key:'userTools',label:'用户工具',children:<ToolAnalytics userSide data={d.telecom.user_tools} onInspect={r=>{inspectTools(r);setCaseTab('userTools')}}/>}]:[]),{key:'cases',label:'题目与轨迹',children:<div className="casegrid"><section className="caselist"><h2>题目 <small>{d.tasks.length}</small></h2><Checkbox checked={onlyFailed} onChange={e=>setOnlyFailed(e.target.checked)}>仅看未通过题目</Checkbox>{!visibleTasks.length&&<Empty description="没有未通过题目"/>}{visibleTasks.map((t:Data)=><button className={'casebutton '+(selected?.id===t.id?'active':'')} key={t.id} onClick={()=>{setCaseId(t.id);setTrialKey('');setCaseTab('trace')}}><b style={{overflowWrap:"anywhere"}}>{t.id}</b><span>{t.task.user_scenario?.instructions?.reason_for_call||'查看任务'}</span><small>{d.runs.filter((r:Data)=>r.task_id===t.id).length} 次已完成</small>{failures.some((r:Data)=>r.task_id===t.id)?<Tag color="red">未通过 {failures.filter((r:Data)=>r.task_id===t.id).length} 次</Tag>:d.runs.some((r:Data)=>r.task_id===t.id)?<Tag color="green">已评分均通过</Tag>:<Tag>等待评分</Tag>}</button>)}</section><section>
 <div className="sectionhead"><h2>{selected?.id||'等待任务'}</h2><div className="actions"><Button type="primary" ghost disabled={!selected} onClick={()=>setCaseTab('retest')}>单题重测</Button><Select style={{minWidth:160}} placeholder="执行次数" value={currentMetric?.key||run?.key} onChange={setTrialKey} options={caseMetrics.map((r:Data)=>({value:r.key,label:'第 '+(r.trial+1)+' 次 · '+({success:'通过',failure:'未通过',timeout:'超时',error:'错误',running:'运行中',unscored:'未评分'} as Data)[r.outcome]}))}/></div></div>
 <Tabs activeKey={caseTab} onChange={setCaseTab} items={[{key:'trace',label:tel?'双端对话轨迹':'对话轨迹',children:<><ExecutionTimeline events={events}/><Messages messages={run?.messages||liveMessages}/></>},
 {key:'efficiency',label:'执行效率',children:<TrialEfficiency metric={currentMetric||run?.efficiency} onTools={()=>setCaseTab('tools')}/>},
 {key:'tools',label:tel?'客服工具':'工具调用',children:<ToolAnalytics data={trialTools} trial/>},
 ...(tel?[{key:'userTools',label:'用户工具',children:<ToolAnalytics userSide trial data={d.telecom.user_tools.trials.find((t:Data)=>t.key===(currentMetric?.key||run?.key))}/>},{key:'device',label:'双端操作记录',children:<DeviceHistory messages={run?.messages||liveMessages}/>}]:[]),{key:'path',label:tel?'客服参考链路':'参考链路对比',children:<ToolPathCompare reference={selected?.task?.evaluation_criteria?.actions||[]} actual={trialTools?.calls||[]}/>},
 {key:'task',label:'题目详情',children:<><Alert message="评测分析材料 · 包含顾客私有目标与参考答案"/><Json value={selected?.task}/></>},
 {key:'retest',label:'单题重测',children:selected&&<Retests key={id+'/'+selected.id+'/'+(currentMetric?.key||run?.key||'')} experiment={d} taskId={selected.id} trialKey={currentMetric?.key||run?.key}/>},
 {key:'score',label:'评分详情',children:run?.reward_info?air?<AirlineScore d={d} run={run}/>:tel?<TelecomScore d={d} run={run}/>:<Score reward={run.reward_info} experimentId={id} trialKey={run.key}/>:<Empty description="尚未产生评分"/>},
 {key:'context',label:'模型请求 / 上下文',children:<>{events.filter((e:Data)=>e.type==='model_call_started').map((e:Data)=><div className="request" key={e.seq} onClick={()=>setSnapshot(e.payload)}><ThunderboltOutlined/> {e.payload.role||'模型请求'} <span>{e.payload.model}</span><Button type="link">查看快照</Button></div>)}{!events.length&&<Empty description="历史结果未采集逐次请求快照"/>}</>}]}/></section></div>},
 {key:'stats',label:air?'航空统计':tel?'电信统计':'统计概览',children:air?<AirlineOverview d={d} inspect={inspectFailure}/>:tel?<TelecomOverview d={d} inspect={inspectFailure}/>:<><section><div className="sectionhead"><h2>未通过试验 <small>{failures.length} 次 / {new Set(failures.map((r:Data)=>r.task_id)).size} 道题</small></h2></div><Table<Data> rowKey="key" dataSource={failures} pagination={{pageSize:10}} locale={{emptyText:'当前没有已评分但未通过的试验'}} columns={[{title:'题目 ID',dataIndex:'task_id'},{title:'执行次数',dataIndex:'trial',render:v=>'第 '+(v+1)+' 次'},{title:'奖励',render:(_,r)=>r.reward_info.reward},{title:'未通过维度',render:(_,r)=>failedDimensions(r).map(key=><Tag color="red" key={key}>{dimensionLabels[key]||key}</Tag>)},{title:'判分依据',render:(_,r)=><span className="failure-reason">{failureReason(r)}</span>},{title:'复盘',render:(_,r)=><Button type="link" onClick={()=>inspectFailure(r)}>查看评分与轨迹</Button>} ]}/><p className="muted mini">该列表列出已完成评分但未通过的试验。运行错误单独计数，数据库检查只提供匹配结论时显示该结论。</p></section><div className="twocol"><section><h2>执行状态</h2><Chart option={{tooltip:{},color:['#2f9e72','#e05260','#f59f00','#dee2e6'],series:[{type:'pie',radius:['48%','70%'],data:[{name:'通过',value:passedCount},{name:'未通过',value:failures.length},{name:'运行错误',value:d.errors},{name:'未评分',value:Math.max(0,d.planned-d.scored-d.errors)}]}]}}/></section><section><h2>工具与用量</h2><p>实际工具调用 {d.statistics.tool_calls} 次，工具错误 {d.statistics.tool_errors} 次。</p><p>试验平均耗时 {d.statistics.mean_duration==null?'未知':fmt(d.statistics.mean_duration)}</p><h2>计分维度覆盖</h2>{Object.entries(d.statistics.dimensions).map(([key,v])=><p key={key}>{key} · 通过 {(v as Data).passed} / 实质检查 {(v as Data).executed} · 未通过 {(v as Data).executed-(v as Data).passed} · 空条件 {(v as Data).empty}</p>)}<p>客服 Token {usage.agent||'未知'} · 顾客 Token {usage.user||'未知'}</p><p className="muted">完整的耗时、用量与成本覆盖请查看「执行仪表盘」；缺失数据不补算。</p></section></div></>},
 {key:'report',label:'实验分析报告',children:<ExperimentReport experimentId={id!}/>},
 {key:'config',label:'实验配置',children:<section><h2>评测框架</h2><Json value={d.framework}/><Json value={d.config}/><h2>客服版本及政策快照</h2><Json value={d.agent_version_info}/><h2>模拟用户 / 环境 / 题目 / 标准版本快照</h2><Json value={d.versions||{}}/><h2>来源</h2><Json value={d.source}/>{d.origin&&<><h2>重测来源</h2><Json value={d.origin}/></>}</section>},
 {key:'logs',label:'诊断日志',children:<section><Json value={d.trial_errors}/><pre>{d.log||'无错误日志'}</pre></section>}]}/>
 <Drawer width="75%" title="实际模型输入与工具定义" open={!!snapshot} onClose={()=>setSnapshot(null)}><Json value={snapshot}/></Drawer></>
}
function Compare(){
 const params=new URLSearchParams(location.search);const [ids,setIds]=useState<string[]>((params.get('ids')||'').split(',').filter(Boolean));
 const list=useQuery({queryKey:['experiments'],queryFn:()=>api('/experiments')});
 const a=useQuery({queryKey:['experiment',ids[0]],queryFn:()=>api('/experiments/'+ids[0]),enabled:!!ids[0]});
 const b=useQuery({queryKey:['experiment',ids[1]],queryFn:()=>api('/experiments/'+ids[1]),enabled:!!ids[1]});
 const [onlyCommon,setOnlyCommon]=useState(true);const [compared,setCompared]=useState<Data|null>(null);
 const left=a.data,right=b.data;if(left&&right&&left.config.domain!==right.config.domain)return <section><Alert type='warning' message='请选取相同业务领域的实验进行对比'/><Link to='/'>返回实验管理</Link></section>;
 const keyOf=(t:Data,d:Data)=>d.config.domain+'/'+d.config.language+'/'+t.canonical_id;
 const lt=new Map<string,Data>((left?.tasks||[]).map((t:Data)=>[keyOf(t,left),t]));
 const rt=new Map<string,Data>((right?.tasks||[]).map((t:Data)=>[keyOf(t,right),t]));
 const keys=[...new Set([...lt.keys(),...rt.keys()])].filter(k=>!onlyCommon||lt.has(k)&&rt.has(k));
 function mean(d:Data,t:Data|undefined){if(!d||!t)return null;const values=d.runs.filter((r:Data)=>r.task_id===t.id&&r.reward_info).map((r:Data)=>r.reward_info.reward);return values.length?values.reduce((s:number,v:number)=>s+v,0)/values.length:null}
 const rows=keys.map(k=>{const x=lt.get(k),y=rt.get(k),v=mean(left,x),w=mean(right,y);const compatible=!!x&&!!y&&x.fingerprint===y.fingerprint;
 return {key:k,left:v,right:w,status:!x||!y?'单侧题目':!compatible?'题目版本不同':v==null||w==null?'未评分':w>v?'改善':w<v?'退步':'持平',compatible,x,y}});
 const diffs=left&&right?Object.keys(left.config).filter(k=>JSON.stringify(left.config[k])!==JSON.stringify(right.config[k])):[];
 const valid=rows.filter(x=>x.compatible&&x.left!=null&&x.right!=null);
 const avg=(field:'left'|'right')=>valid.length?valid.reduce((s,x)=>s+(x[field]||0),0)/valid.length:null;
 return <><div className="heading"><div><div className="eyebrow">COMPARE</div><h1>实验比较</h1><p>先核对实验条件，再查看改善与退步。</p></div></div><section><div className="twocol">{[0,1].map(i=><Select key={i} placeholder={i?'选择对照实验':'选择基准实验'} value={ids[i]} onChange={v=>setIds(old=>i?[old[0],v]:[v,old[1]])} options={(list.data||[]).map((d:Data)=>({value:d.id,label:d.name}))}/>)}</div></section>
 {left&&right&&<><section><h2>配置差异</h2>{diffs.length?<Table<Data> size="small" pagination={false} rowKey="field" dataSource={diffs.map(k=>({field:k,left:JSON.stringify(left.config[k]),right:JSON.stringify(right.config[k])}))} columns={[{title:'配置',dataIndex:'field'},{title:'基准',dataIndex:'left'},{title:'对照',dataIndex:'right'}]}/>:<Tag color="green">实验配置一致</Tag>}<p className="muted">题目版本相同并且双方已评分时，纳入下方共同范围均值。模型或裁判不同属于实验条件差异。</p></section>
 <div className="stats"><Stat label="共同已评分题目" value={valid.length}/><Stat label="基准 · 逐题宏平均" value={percent(avg('left'))}/><Stat label="对照 · 逐题宏平均" value={percent(avg('right'))}/><Stat label="奖励变化" value={valid.length?(((avg('right')||0)-(avg('left')||0))*100).toFixed(1)+' pp':'—'}/></div>
 <section><div className="sectionhead"><h2>逐题对照</h2><Checkbox checked={onlyCommon} onChange={e=>setOnlyCommon(e.target.checked)}>仅共同题目</Checkbox></div><Table<Data> rowKey="key" dataSource={rows} columns={[{title:'题目',dataIndex:'key'},{title:'基准',dataIndex:'left',render:percent},{title:'对照',dataIndex:'right',render:percent},{title:'变化',dataIndex:'status',render:v=><Tag color={v==='改善'?'green':v==='退步'?'red':'default'}>{v}</Tag>},{title:'复盘',render:(_,r)=><Button type="link" onClick={()=>setCompared(r)}>并排查看</Button>} ]}/></section><Drawer width="95%" title={'逐题对照 · '+compared?.key} open={!!compared} onClose={()=>setCompared(null)}><div className="twocol">{[left,right].map((d:Data,i:number)=>{const t=i?compared?.y:compared?.x;const rr=d.runs.filter((r:Data)=>r.task_id===t?.id);return <section key={i}><h2>{d.name}</h2>{t?<><details><summary>题目与判分要求</summary><Json value={t.task}/></details>{rr.map((r:Data)=><div key={r.key}><h3>第 {r.trial+1} 次 · 奖励 {r.reward_info?.reward}</h3><details><summary>评分依据</summary><Score reward={r.reward_info||{}} experimentId={d.id} trialKey={r.key}/></details><Messages messages={r.messages||[]}/></div>)}</>:<Empty description="该实验未运行此题"/>}</section>})}</div></Drawer></>}
 </>
}
function ExecutionTimeline({events}:{events:Data[]}){
 const items=events.filter(e=>e.type==='model_call_finished'||e.type==='tool_call_finished');
 if(!items.length)return null;
 return <div className="executionstrip"><div className="timelinebars">{items.map(e=><div key={e.seq} title={(e.type==='tool_call_finished'?'工具':'模型')+' '+(e.payload.duration_ms/1000).toFixed(2)+'s'} style={{flex:Math.max(0.2,e.payload.duration_ms/1000),background:e.type==='tool_call_finished'?'#eda23c':'#9580cf'}}/>)}</div><small className="muted">模型调用与工具执行耗时 · 悬停查看 · 紫色为模型，橙色为工具</small></div>
}
createRoot(document.getElementById('root')!).render(<ConfigProvider theme={{token:{colorPrimary:'#405ce6',colorLink:'#3554d8',colorText:'#1b2942',colorTextSecondary:'#62718b',colorBorderSecondary:'#e6ebf3',controlHeight:36,borderRadius:9,fontFamily:'Inter, "Microsoft YaHei", sans-serif',colorBgLayout:'#f5f6f8'}}}><QueryClientProvider client={queryClient}><BrowserRouter><Shell/></BrowserRouter></QueryClientProvider></ConfigProvider>);


