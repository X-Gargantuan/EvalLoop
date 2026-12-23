import {labelFor,Semver} from './release';
import {useState} from 'react';
import {useQuery,useQueryClient} from '@tanstack/react-query';
import {Alert,Button,Form,Input,Modal,Select,Tag,message} from 'antd';
import {api} from './api';

type Data=Record<string,any>;
export function AgentVersionPicker({value='builtin-v1',onChange,id,domain='retail',language='zh'}:{value?:string,onChange?:(id:string)=>void,id?:string,domain?:string,language?:string}){
 const query=useQuery({queryKey:['agent-versions',domain],queryFn:()=>api('/agent-versions?domain='+domain)});
 const client=useQueryClient();const [form]=Form.useForm();
 const [open,setOpen]=useState(false);const [busy,setBusy]=useState(false);
 const versions:Data[]=query.data||[];const current=versions.find(v=>v.id===value);
 async function save(){
  try{
   const fields=await form.validateFields();setBusy(true);
   const version=await api('/agent-versions',{...fields,domain,policies:{[language+'/'+domain]:fields.policy},base_version:value,base_fingerprint:current?.fingerprint});
   await client.invalidateQueries({queryKey:['agent-versions',domain]});
   await client.invalidateQueries({queryKey:['catalog']});
   onChange?.(version.id);setOpen(false);message.success('已创建独立 Agent 版本');
  }catch(error){message.error(String(error))}finally{setBusy(false)}
 }
 return <div className="agent-version-picker">
  <div className="actions"><Select id={id} aria-label="客服 Agent 版本" style={{flex:1,minWidth:160}} value={value} loading={query.isFetching} onChange={onChange} options={versions.map(v=>({value:v.id,label:labelFor(v),disabled:!v.available}))}/>
   <Button disabled={!current?.available} onClick={async()=>{try{const policy=await api('/agent-versions/'+value+'/policy?'+new URLSearchParams({domain,language}));form.setFieldsValue({name:'',semver:'',description:'',instructions:current?.instructions||'',policy:policy.content});setOpen(true)}catch(error){message.error(String(error))}}}>复制客服</Button></div>
  {current&&<div className="muted mini" style={{marginTop:8,overflowWrap:'anywhere'}}>{current.description}</div>}
  {query.error&&<Alert type="error" message={String(query.error)}/>}
  <Modal title="创建客服 Agent 版本" open={open} onCancel={()=>setOpen(false)} onOk={save} confirmLoading={busy} okText="保存新版本">
   <p>复制 <Tag>{current?.name}</Tag> 的代码与资源，生成独立版本 ID；不修改原版本。</p>
   <Form name="agent-version" form={form} layout="vertical">
    <Semver/><Form.Item name="name" label="改动摘要" rules={[{required:true,whitespace:true,max:80}]}><Input maxLength={80}/></Form.Item>
    <Form.Item name="description" label="改动说明"><Input.TextArea rows={2} maxLength={2000}/></Form.Item>
    <Form.Item name="instructions" label="附加系统指令（可选）"><Input.TextArea rows={6} maxLength={20000} placeholder="例如明确操作确认步骤。留空则不额外添加指令。"/></Form.Item>
    <Form.Item name="policy" label={'业务政策 · '+domain+' / '+language+'（新客服引用此副本）'}><Input.TextArea rows={10}/></Form.Item>
   </Form>
   <p className="muted mini">也支持代码版本：新版本保存在 agents/{domain}/版本ID 中，可在 agent.py 实现自己的客服逻辑。实验启动时保存代码和指令快照；已使用的版本请再复制后修改。</p>
  </Modal>
 </div>
}
