import {labelFor,Semver} from './release';
import {AgentVersionPicker} from './AgentVersions';
import {useState} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Alert,Button,Form,Input,Modal,Select,Typography,message} from 'antd';

import {api} from './api';

type Data=Record<string,any>;
export const componentKinds=[['tasks','题目版本']] as const;
export const initialVersions=(c:Data):Data=>({agent_version:c.agent_version||'builtin-v1',framework_version:c.framework_version||'builtin-v1',tasks_version:c.tasks_version||'builtin-v1'});
export const checkedVersions=(check:Data)=>({agent_version_fingerprint:check.agent_version.fingerprint,version_fingerprints:Object.fromEntries(Object.entries(check.versions||{}).map(([k,v])=>[k,(v as Data).fingerprint]))});

export function ComponentVersionPicker({kind,domain,language,value='builtin-v1',onChange,id}:{kind:string,domain:string,language:string,value?:string,onChange?:(v:string)=>void,id?:string}){
 const scope=new URLSearchParams({domain,language});const client=useQueryClient();
 const query=useQuery({queryKey:['component-versions',kind,domain,language],queryFn:()=>api('/component-versions/'+kind+'?'+scope)});
 const [form]=Form.useForm();const [open,setOpen]=useState(false);const [busy,setBusy]=useState(false);const [base,setBase]=useState<Data|null>(null);
 const label=componentKinds.find(x=>x[0]===kind)?.[1]||kind;
 async function begin(){try{setBusy(true);const item=await api('/component-versions/'+kind+'/'+value+'?'+scope);setBase(item);form.setFieldsValue({name:'',semver:'',description:'',content:kind==='environment'?'':JSON.stringify(item.content,null,2),subsets:kind==='tasks'?JSON.stringify(item.subsets,null,2):undefined});setOpen(true)}catch(error){message.error(String(error))}finally{setBusy(false)}}
 async function save(){try{const fields=await form.validateFields();const content=fields.content?.trim()?JSON.parse(fields.content):null;const subsets=kind==='tasks'&&fields.subsets?.trim()?JSON.parse(fields.subsets):undefined;setBusy(true);const created=await api('/component-versions/'+kind,{domain,language,base_version:value,base_fingerprint:base?.fingerprint,semver:fields.semver,name:fields.name,description:fields.description,content,subsets});await client.invalidateQueries({queryKey:['component-versions',kind,domain,language]});await client.invalidateQueries({queryKey:['catalog']});onChange?.(created.id);setOpen(false);message.success('已保存完整独立版本')}catch(error){message.error(String(error))}finally{setBusy(false)}}
 return <div className="agent-version-picker"><div className="actions"><Select id={id} aria-label={label} style={{flex:1,minWidth:150}} value={value} loading={query.isFetching} onChange={onChange} options={(query.data||[]).map((v:Data)=>({value:v.id,label:labelFor(v),disabled:!v.available}))}/><Button onClick={begin} disabled={!query.data?.some((v:Data)=>v.id===value&&v.available)} loading={busy&&!open}>复制题集</Button></div>
 {query.error&&<Alert type="error" message={String(query.error)}/>}
 <Modal width={850} title={'创建'+label} open={open} onCancel={()=>setOpen(false)} onOk={save} confirmLoading={busy} okText="保存新版本">
 <Alert type="info" showIcon message="每个版本完整保存，未修改的内容也一起复制" description={kind==='tasks'?'修改一道题也会发布整个题集的新版本。选版本后只展示这个版本中的题目集。':kind==='standard'?'数据库评分、断言评分、其他评分维度及总分合成代码全部保存在新版本内，修改断言不会遗漏其他标准。':'新版本包含完整实现、配置与资源；缺少必要文件时会阻止执行。'}/>
 <p>适用范围：{domain} / {language}。复制已有版本后再修改，不覆盖原版本。</p>
 <Form form={form} name={'component-'+kind} layout="vertical">
 <Semver/><Form.Item name="name" label="改动摘要" rules={[{required:true,whitespace:true,max:80}]}><Input maxLength={80}/></Form.Item>
 <Form.Item name="description" label="修改说明"><Input.TextArea rows={2}/></Form.Item>
 <Form.Item name="content" label={kind==='environment'?'替换初始数据库 JSON（可选，留空复制原库）':kind==='tasks'?'题目 JSON（可只提交要修改的题目，其余题目完整保留）':'运行配置 JSON（未填写的配置沿用并写入新版本）'}><Input.TextArea rows={12}/></Form.Item>
 {kind==='tasks'&&<Form.Item name="subsets" label="该版本的题目集划分 JSON（名称 → 原始题目 ID 数组）"><Input.TextArea rows={7}/></Form.Item>}
 </Form><p className="muted mini">{kind==='user'?'extra_guidelines 为模拟用户附加行为规则。':kind==='standard'?'evaluation_type 控制评分模式，extra_judge_instructions 为裁判附加规则。':kind==='tasks'?'保持原题 ID 可用于单题重测；可新增自己的题目集。「version_all」表示该版本全部题目。':'工具代码可在新版本的 code/tau2/domains 中修改。'} 代码、配置和数据会随实验保存并实际执行。</p><Typography.Text code copyable>{base?.local_path}</Typography.Text></Modal></div>
}

function FrameworkPicker({domain,language,value='builtin-v1',onChange,id}:Data){
 const scope=new URLSearchParams({domain,language})
 const q=useQuery({queryKey:['frameworks',domain,language],queryFn:()=>api('/frameworks?'+scope)})
 const [base,setBase]=useState<Data|null>(null),[busy,setBusy]=useState(false)
 const [form]=Form.useForm()
 async function begin(){
 try{setBusy(true);const b=await api('/frameworks/'+value+'?'+scope);setBase(b)
 form.setFieldsValue({...b,name:'',semver:'',environment:'',user:b.user.extra_guidelines,standard:JSON.stringify(b.standard,null,2)})
 }catch(e){message.error(String(e))}finally{setBusy(false)}}
 async function save(){
 try{const v=await form.validateFields();setBusy(true)
 const result=await api('/frameworks',{...v,domain,language,parent:base?.id,fingerprint:base?.fingerprint,user:{extra_guidelines:v.user||''},standard:JSON.parse(v.standard),environment:v.environment?.trim()?JSON.parse(v.environment):null})
 await q.refetch();onChange(result.id);setBase(null)
 }catch(e){message.error(String(e))}finally{setBusy(false)}}
 return <><div className="actions"><Select aria-label="评测框架版本" id={id} style={{flex:1,minWidth:150}} loading={q.isFetching} value={value} onChange={onChange} options={q.data?.map((x:Data)=>({value:x.id,label:labelFor(x)}))}/><Button loading={busy&&!base} onClick={begin}>复制框架</Button></div>
 {q.error&&<Alert type="error" message={String(q.error)}/>}
 <small>含模拟用户、评测环境和评分标准</small>
 <Modal title="发布新评测框架" width={800} open={!!base} onCancel={()=>setBase(null)} confirmLoading={busy} onOk={save} okText="保存完整框架">
 <p>基于 {base?.name} · {domain} / {language}。未修改的模块也会完整复制。</p>
 <Form form={form} layout="vertical"><Semver/><Form.Item name="name" label="改动摘要" rules={[{required:true}]}><Input maxLength={80}/></Form.Item>
 {Object.entries({user:'模拟用户附加指令',environment:'替换环境数据库（完整 JSON，留空沿用）',standard:'评分设置（JSON）'}).map(([k,v])=><Form.Item key={k} name={k} label={v}><Input.TextArea rows={3}/></Form.Item>)}</Form></Modal></>
}

export function ExecutionVersionFields({domain,language}:{domain:string,language:string}){
 return <><Form.Item name="agent_version" label="客服 Agent 版本（含业务政策）"><AgentVersionPicker key={domain+language} domain={domain} language={language}/></Form.Item><Form.Item name="framework_version" label="评测框架版本"><FrameworkPicker key={domain+language} domain={domain} language={language}/></Form.Item>{componentKinds.map(([kind,label])=><Form.Item key={kind} name={kind+'_version'} label={label} rules={[{required:true}]}><ComponentVersionPicker kind={kind} domain={domain} language={language}/></Form.Item>)}</>
}

export function VersionSelection({experiment,value,onChange}:{experiment:Data,value:Data,onChange:(v:Data)=>void}){
 const props={domain:experiment.config.domain,language:experiment.config.language};
 return <div className="version-selection-grid"><div><b>客服 Agent 版本（含业务政策）</b><AgentVersionPicker {...props} value={value.agent_version} onChange={v=>onChange({...value,agent_version:v})}/></div><div><b>评测框架版本</b><FrameworkPicker {...props} value={value.framework_version} onChange={(v:string)=>onChange({...value,framework_version:v})}/></div>{componentKinds.map(([kind,label])=><div key={kind}><b>{label}</b><ComponentVersionPicker {...props} kind={kind} value={value[kind+'_version']} onChange={v=>onChange({...value,[kind+'_version']:v})}/></div>)}</div>
}
