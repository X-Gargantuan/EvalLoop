import {labelFor} from './release';
import {useState} from 'react';
import {Link,useNavigate} from 'react-router-dom';
import {useQuery} from '@tanstack/react-query';
import {Alert,Button,Input,Modal,Table,Tag,message} from 'antd';
import {VersionSelection,initialVersions,checkedVersions} from './ExecutionVersions';
import {api} from './api';

type Data=Record<string,any>;
const status:Data={running:'运行中',completed:'已完成',failed:'运行失败',stopped:'已停止',stopping:'停止中',interrupted:'已中断'};
const caseLink=(id:string,task:string)=>'/experiments/'+id+'?'+new URLSearchParams({case:task,view:'score'});

export function Retests({experiment,taskId,trialKey}:{experiment:Data,taskId:string,trialKey?:string}){
 const nav=useNavigate();
 const [versions,setVersions]=useState(initialVersions(experiment.config));
 const [name,setName]=useState(('单题重测 · '+taskId+' · '+experiment.name).slice(0,120));
 const [busy,setBusy]=useState(false);const [pending,setPending]=useState<Data|null>(null);
 const base='/experiments/'+experiment.id+'/tasks/'+encodeURIComponent(taskId);
 const history=useQuery({queryKey:['retests',experiment.id,taskId],queryFn:()=>api(base+'/retests'),refetchInterval:3000});
 const canRun=!!trialKey&&(experiment.runs.some((r:Data)=>r.key===trialKey)||experiment.trial_errors.some((r:Data)=>r.key===trialKey));
 async function preview(){
  try{setBusy(true);const request={trial_key:trialKey,name:name.trim(),...versions};const check=await api(base+'/retest-preflight',request);setPending({check,request:{...request,...checkedVersions(check)}})}catch(error){message.error(String(error))}finally{setBusy(false)}
 }
 async function launch(){
  try{setBusy(true);const result=await api(base+'/retests',pending?.request);setPending(null);nav(caseLink(result.id,taskId))}catch(error){message.error(String(error));setPending(null)}finally{setBusy(false)}
 }
 return <div className="retest-panel">
  <div className="eyebrow">CASE RETEST</div><h2>单题重测</h2>
  <p className="muted">仅重跑当前题目一次。每次重测独立保存，不覆盖原结果；对话、工具环境和评分重新初始化。</p>
  <label htmlFor="single-retest-name"><b>实验名称</b></label><Input id="single-retest-name" aria-label="单题重测实验名称" value={name} maxLength={120} onChange={e=>setName(e.target.value)} style={{margin:'8px 0 20px'}}/>
  <VersionSelection experiment={experiment} value={versions} onChange={setVersions}/><p><Button type="primary" size="large" loading={busy} disabled={!canRun||!name.trim()} onClick={preview}>预检单题重测</Button></p>
  <p className="muted mini">继承模型：客服 {experiment.config.agent_model} · 顾客 {experiment.config.user_model}。模型、语言、步数与随机种子继承原试验；以上版本可独立切换，版本变化会记录为实验条件差异。</p>
  {!canRun&&<Alert type="info" showIcon message="请先选择一次已结束的试验；运行失败的试验也可重测。"/>}
  <div className="sectionhead" style={{marginTop:28}}><h2>重测历史 <small>{history.data?.items?.length||0} 次</small></h2>{history.data&&<Link to={caseLink(history.data.root_experiment_id,history.data.root_task_id)}>查看原始题目</Link>}</div>
  {history.error&&<Alert type="error" message={String(history.error)}/>}
  <Table<Data> size="small" rowKey="id" loading={history.isLoading} dataSource={history.data?.items||[]} pagination={{pageSize:6}} locale={{emptyText:'这道题还没有重测记录'}} columns={[
   {title:'时间',dataIndex:'created',render:v=>new Date(v*1000).toLocaleString()},
   {title:'实验名称',dataIndex:'name'},
   {title:'客服 Agent',render:(_,r)=>labelFor(r.agent_version_info)},{title:'评测框架版本',render:(_,r)=><><b>{labelFor(r.framework)}</b></>},
   {title:'状态',render:(_,r)=><Tag color={r.status==='running'?'blue':r.errors?'red':r.reward===1?'green':'default'}>{status[r.status]||r.status}</Tag>},
   {title:'本题奖励',render:(_,r)=>r.case_reward==null?'—':r.case_reward.toFixed(2)},
   {title:'操作',render:(_,r)=><div className="actions"><Link to={caseLink(r.id,taskId)}>完整结果</Link><Link to={'/compare?ids='+experiment.id+','+r.id}>与本次比较</Link></div>}
  ]}/>
  <Modal title="确认启动单题重测？" open={!!pending} onCancel={()=>setPending(null)} onOk={launch} confirmLoading={busy} okText="确认并调用模型">
   <p>实验：<b>{pending?.check.config.name}</b></p><p>题目：<b>{taskId}</b>；仅运行一次。</p><p>客服 Agent：{pending&&labelFor(pending.check.agent_version)}</p><p>评测框架：<b>{pending&&labelFor(pending.check.framework)}</b></p>
   {Object.entries(pending?.check.versions||{}).filter(([k])=>k==="tasks").map(([kind,v])=><p key={kind}>题目版本：{labelFor(v)}</p>)}
   <p>客服模型：{pending?.check.config.agent_model}<br/>模拟顾客：{pending?.check.config.user_model}<br/>沟通裁判：{pending?.check.config.judge_model}<br/>断言裁判：{pending?.check.config.assertion_model}<br/>随机种子：{pending?.check.config.seed}</p>
   <Alert type="info" showIcon message="将产生新的模型调用费用" description={pending?.check.notice}/>
  </Modal>
 </div>
}
