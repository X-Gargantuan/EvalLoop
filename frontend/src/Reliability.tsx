import {useState} from 'react'
import {Button,Drawer,Input,Select,Space,Table,Tag} from 'antd'
import {failedDimensions,dimensionLabels} from './evaluation'
type D=Record<string,any>
const groups:D={stable:'全部通过',mixed:'波动失败',failed:'全部失败',incomplete:'评分未齐'}
const colors:D={stable:'green',mixed:'orange',failed:'red',incomplete:'default'}
const percent=(a:number,b:number)=>b?(100*a/b).toFixed(1)+'%':'—'
const text:D={pass:'通过',fail:'未通过',error:'异常',unknown:'未评分'}
function Metric({name,a,b,desc}:D){
 return <section style={{margin:0}}><b>{name}</b><h2 style={{fontSize:28,color:'#3459ce',margin:'12px 0'}}>{percent(a,b)}</h2><span>{a} / {b} · {desc}</span></section>
}
function Side({runs,start,inspect,Messages}:D){
 const [key,set]=useState(start.key)
 const r=runs.find((x:D)=>x.key===key)||start
 return <div style={{minWidth:0}}><Space wrap><Select style={{width:180}} value={r.key} onChange={set} options={runs.map((x:D)=>({value:x.key,label:'第 '+(x.trial+1)+' 次 · '+(x.reward_info?.reward===1?'通过':x.reward_info?.reward===0?'未通过':'未评分')}))}/><Button onClick={()=>inspect(r)}>评分详情</Button></Space>
 <p>种子 {r.seed??'—'}　消息 {r.messages?.length} 条　{failedDimensions(r).map(x=><Tag key={x} color="red">{dimensionLabels[x]||x}</Tag>)}</p>
 <div style={{height:'64vh',overflow:'auto',paddingRight:10,overflowWrap:'anywhere'}} key={r.key}><Messages messages={r.messages||[]}/></div></div>
}
export default function Reliability({d,inspect,Messages}:D){
 const [group,choose]=useState('all'),[search,filter]=useState(''),[id,open]=useState('')
 const s=d.reliability
 if(!s)return <section>等待统计数据</section>
 const n=s.complete,k=s.k,c=s.counts
 const runs:D[]=d.runs.filter((r:D)=>r.task_id===id).sort((a:D,b:D)=>a.trial-b.trial)
 const a=runs.find(x=>x.reward_info?.reward===1)||runs[0],b=runs.find(x=>x!==a&&x.reward_info?.reward===0)||runs.find(x=>x!==a)
 const rows=s.tasks.filter((t:D)=>(group==='all'||(group==='bad'?t.failed>0:t.group===group))&&t.id.toLowerCase().includes(search.trim().toLowerCase()))
 const filtered=(g:string)=>choose(g)
 return <>
 <div style={{display:'grid',gridTemplateColumns:'repeat(auto-fit,minmax(210px,1fr))',gap:14}}>
 <Metric name="平均试验通过率" a={s.passed} b={s.scored} desc="已评分试验"/>
 <Metric name={'Pass@'+k} a={s.any_pass} b={n} desc="至少通过一次"/>
 <Metric name={'Pass^'+k} a={s.all_pass} b={n} desc="每次都通过"/>
 <section style={{margin:0}}><b>Badcase · 去重题目</b><h2 style={{fontSize:28,color:'#c5483d',margin:'12px 0'}}>{c.bad||0}</h2><Button type="link" style={{padding:0}} onClick={()=>choose('bad')}>查看至少失败一次的题目</Button></section>
 </div>
 <section><div className="sectionhead"><h2>每题成功次数分布</h2><span>已取得全部 {k} 次评分的题目　{n} / {s.tasks.length}</span></div>
 <div style={{display:'flex',gap:12,overflowX:'auto'}}>{s.bins.map((num:number,i:number)=><div key={i} style={{flex:1,minWidth:54,textAlign:'center'}}><div style={{height:100,display:'flex',alignItems:'end',justifyContent:'center'}}><div style={{width:'70%',maxWidth:100,borderRadius:'6px 6px 0 0',background:i===0?'#dc5963':i===k?'#22a580':'#efac4c',height:num?Math.max(3,96*num/Math.max(1,...s.bins)):0}}/></div><div style={{borderTop:'1px solid #ddd',paddingTop:6}}><b>{num} 题</b><br/>{i}/{k} 次</div></div>)}</div>
 <p className="muted">Pass@{k} 和 Pass^{k} 只统计评分齐全的题。异常与未评分不算失败。{k===1?'本次每题仅跑一次，无法判断稳定性。':'波动失败表示同一题既通过过也失败过。'}</p></section>
 <section><Space wrap>{Object.entries({all:'全部',bad:'至少失败一次',...groups}).map(([v,label])=><Button key={v} type={group===v?'primary':'default'} onClick={()=>filtered(v)}>{String(label)} {v==='all'?s.tasks.length:c[v]||0}</Button>)}<Input.Search allowClear placeholder="搜索题号" onChange={e=>filter(e.target.value)}/></Space>
 <Table<D> style={{marginTop:16}} rowKey="id" dataSource={rows} pagination={{pageSize:12,showSizeChanger:false}} columns={[
 {title:'题号',dataIndex:'id',width:'21%',render:v=><span style={{overflowWrap:'anywhere'}}>{v}</span>},
 {title:'分类',render:(_,r)=><Tag color={colors[r.group]}>{groups[r.group]}</Tag>},
 {title:'通过 / 已评分',sorter:(a,b)=>a.passed/(a.passed+a.failed||1)-b.passed/(b.passed+b.failed||1),render:(_,r)=><>{r.passed}/{r.passed+r.failed} · {percent(r.passed,r.passed+r.failed)}</>},
 {title:'各次结果 · 点击查看评分',render:(_,r)=><Space wrap size={4}>{r.slots.map((x:D|null,i:number)=><Button size="small" key={i} title={x?text[x.state]:'尚无结果'} disabled={!x||!['pass','fail'].includes(x.state)} style={{color:x?.state==='pass'?'#07865d':x?.state==='fail'?'#cf344c':undefined}} onClick={()=>inspect({task_id:r.id,key:x?.key})}>{i+1} {x?text[x.state]:'—'}</Button>)}</Space>},
 {title:'复盘',render:(_,r)=><Button type="link" disabled={r.passed+r.failed<2} onClick={()=>open(r.id)}>对比轨迹</Button>}
 ]}/></section>
 <Drawer width="92%" title={'同题轨迹对比 · '+id} open={!!id} onClose={()=>open('')}>{a&&b&&<div key={id} className="twocol">{[a,b].map((r,i)=><Side key={i} runs={runs} start={r} Messages={Messages} inspect={(x:D)=>{open('');inspect(x)}}/>)}</div>}</Drawer>
 </>
}