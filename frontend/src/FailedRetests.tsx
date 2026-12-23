import {labelFor} from './release';
import {useState} from 'react';
import {useNavigate} from 'react-router-dom';
import {Alert,Button,Checkbox,Input,Modal,Table,Tag,message} from 'antd';
import {api} from './api';
import {VersionSelection,initialVersions,checkedVersions,componentKinds} from './ExecutionVersions';

type Data=Record<string,any>;
export function FailedRetests({experiment}:{experiment:Data}){
 const [open,setOpen]=useState(false);const [versions,setVersions]=useState(initialVersions(experiment.config));
 const [name,setName]=useState('');const [errors,setErrors]=useState(true);const [items,setItems]=useState<Data[]>([]);
 const [selected,setSelected]=useState<string[]>([]);const [search,setSearch]=useState('');
 const [pending,setPending]=useState<Data|null>(null);const [busy,setBusy]=useState(false);const nav=useNavigate();
 const base='/experiments/'+experiment.id;
 const candidates=items.filter(r=>errors||r.kind!=='runtime_error');
 const visible=candidates.filter(r=>(r.task_id+' '+r.reason_for_call).toLowerCase().includes(search.toLowerCase()));
 async function begin(){setOpen(true);setBusy(true);setSearch('');setErrors(true);setItems([]);setSelected([]);setPending(null);setName(('错误任务重测 · '+experiment.name).slice(0,120));setVersions(initialVersions(experiment.config));try{const data=await api(base+'/failed-retest-candidates');setItems(data.items);setSelected(data.items.map((r:Data)=>r.task_id))}catch(error){message.error(String(error))}finally{setBusy(false)}}
 async function preview(){try{setBusy(true);const request={...versions,name:name.trim(),task_ids:selected,include_runtime_errors:errors};const check=await api(base+'/failed-retest-preflight',request);setPending({check,request:{...request,...checkedVersions(check)}})}catch(error){message.error(String(error))}finally{setBusy(false)}}
 async function start(){try{setBusy(true);const result=await api(base+'/failed-retests',pending?.request);setOpen(false);setPending(null);nav('/experiments/'+result.id)}catch(error){message.error(String(error));setPending(null)}finally{setBusy(false)}}
 return <><Button disabled={['running','stopping'].includes(experiment.status)||(!experiment.errors&&experiment.scored===experiment.passed)} onClick={begin}>错误任务一次重测</Button>
 <Modal width={1100} title="从失败题目创建重测实验" open={open} onCancel={()=>setOpen(false)} footer={<Button type="primary" loading={busy} disabled={!selected.length||!name.trim()} onClick={preview}>预检所选 {selected.length} 道题</Button>}>
  <p>选择要重测的失败题目和运行版本，每题运行一次，结果保存为新的独立实验。</p>
  <label htmlFor="failed-retest-name"><b>实验名称</b></label><Input id="failed-retest-name" aria-label="重测实验名称" value={name} maxLength={120} showCount onChange={e=>setName(e.target.value)} style={{margin:'8px 0 20px'}}/>
  <VersionSelection experiment={experiment} value={versions} onChange={setVersions}/>
  <div className="sectionhead" style={{marginTop:24}}><h3>选择失败题目 <small>已选 {selected.length} / {candidates.length}</small></h3><div className="actions"><Button size="small" onClick={()=>setSelected(candidates.map(r=>r.task_id))}>全选失败题</Button><Button size="small" onClick={()=>setSelected([])}>清空选择</Button></div></div>
  <div className="actions" style={{marginBottom:12}}><Input.Search aria-label="搜索失败题目" placeholder="按题目 ID 或需求搜索" value={search} onChange={e=>setSearch(e.target.value)} style={{maxWidth:400}}/><Checkbox checked={errors} onChange={e=>{setErrors(e.target.checked);if(!e.target.checked)setSelected(selected.filter(id=>items.find(r=>r.task_id===id)?.kind!=='runtime_error'))}}>包含运行出错的题目</Checkbox></div>
  <Table<Data> size="small" loading={busy&&!pending} rowKey="task_id" dataSource={visible} pagination={{pageSize:6,showSizeChanger:false,hideOnSinglePage:true}} rowSelection={{selectedRowKeys:selected,preserveSelectedRowKeys:true,onChange:keys=>setSelected(keys.map(String))}} columns={[
   {title:'题目',dataIndex:'task_id',width:150},
   {title:'原始结果',width:140,render:(_,r)=><Tag color="red">{r.kind==='runtime_error'?'运行出错':'评分未通过 · '+r.reward}</Tag>},
   {title:'用户需求',dataIndex:'reason_for_call',render:(text:string,r:Data)=><div style={{maxHeight:70,overflow:'auto',fontSize:12}}>{text||r.error||'—'}</div>},
   {title:'详情',width:85,render:(_,r)=><a target="_blank" rel="noreferrer" href={'/experiments/'+experiment.id+'?'+new URLSearchParams({case:r.task_id,trial:r.trial_key,view:'score'})}>原始结果</a>}
  ]}/>
  <p className="muted mini">同题多次失败按题目去重，继承最近失败记录的种子。模型、语言与步数沿用原实验；每道题的重测历史和完整轨迹独立保存。搜索和翻页不会清除选择。</p>
 </Modal>
 <Modal width={700} title="确认创建重测实验并调用模型？" open={!!pending} onCancel={()=>setPending(null)} onOk={start} confirmLoading={busy} okText="确认启动"><Alert type="warning" showIcon message={'将调用模型完成 '+(pending?.check.tasks||0)+' 道题，每题一次'} description={pending?.check.notice}/><p>实验名称：<b>{pending?.request.name}</b></p><p>客服 Agent：{pending&&labelFor(pending.check.agent_version)}</p><p>评测框架：{pending&&labelFor(pending.check.framework)}</p>{Object.entries(pending?.check.versions||{}).filter(([k])=>k==="tasks").map(([kind,v])=><p key={kind}>{componentKinds.find(x=>x[0]===kind)?.[1]}：{labelFor(v)}</p>)}<div style={{maxHeight:180,overflow:'auto'}}>{pending?.check.task_ids.map((id:string)=><Tag key={id}>{id}</Tag>)}</div></Modal></>
}
