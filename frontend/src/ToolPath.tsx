import React,{useState} from 'react';
import {Alert,Button,Empty,Tag} from 'antd';
type D=Record<string,any>;
const canonical=(v:any):string=>Array.isArray(v)?'['+v.map(canonical).join(',')+']':v&&typeof v==='object'?'{'+Object.keys(v).sort().map(k=>JSON.stringify(k)+':'+canonical(v[k])).join(',')+'}':JSON.stringify(v);
export function alignToolPaths(reference:D[],actual:D[]){
 const n=reference.length,m=actual.length;
 const dp=Array.from({length:n+1},()=>Array(m+1).fill(0));
 const weight=(a:D,b:D)=>a.name!==b.name?-1:canonical(a.arguments||{})===canonical(b.arguments||{})?4:1;
 for(let i=n-1;i>=0;i--)for(let j=m-1;j>=0;j--)dp[i][j]=Math.max(dp[i+1][j],dp[i][j+1],weight(reference[i],actual[j])<0?-1:weight(reference[i],actual[j])+dp[i+1][j+1]);
 const rows:D[]=[];let i=0,j=0;
 while(i<n||j<m){
  if(i<n&&j<m&&weight(reference[i],actual[j])>=0&&dp[i][j]===weight(reference[i],actual[j])+dp[i+1][j+1]){
   rows.push({ref:reference[i],actual:actual[j],refIndex:i+1,actualIndex:j+1,kind:weight(reference[i],actual[j])===4?'exact':'arguments'});i++;j++;
  }else if(j<m&&(i===n||dp[i][j+1]>=dp[i+1][j])){rows.push({actual:actual[j],actualIndex:j+1,kind:'extra'});j++;}
  else{rows.push({ref:reference[i],refIndex:i+1,kind:'missing'});i++;}
 }
 return rows;
}
export function ToolPathCompare({reference,actual}:{reference:D[],actual:D[]}){
 const [allArgs,setAllArgs]=useState(false);
 const ref=reference.filter(a=>(a.requestor||'assistant')==='assistant');
 const rows=alignToolPaths(ref,actual);
 const labels:D={exact:'同名同参数',arguments:'同名 · 参数不同',extra:'实际额外 / 顺序不同',missing:'参考步骤未对齐'};
 return <div className="tool-path"><div className="eff-section-title"><div><div className="eyebrow">REFERENCE / ACTUAL</div><h2>工具调用链路对比</h2></div><Button size="small" onClick={()=>setAllArgs(!allArgs)}>{allArgs?'收起参数':'展开全部参数'}</Button></div>
 <Alert type="info" showIcon message="参考路径是一种解决方案，链路差异不代表任务失败。" description="按工具名和参数进行保序对齐，同名同参数优先。只读查询增减、顺序变化、编号格式和替代工具都可能产生差异；判断任务是否通过请查看原始评分。这里只对比客服工具调用。"/>
 <div className="path-summary"><Tag color="blue">参考 {ref.length} 步</Tag><Tag color="purple">实际 {actual.length} 次</Tag><Tag color="green">同名同参数 {rows.filter(r=>r.kind==='exact').length}</Tag><Tag color="orange">对齐后参数不同 {rows.filter(r=>r.kind==='arguments').length}</Tag><Tag color="red">实际失败 {actual.filter(c=>c.status==='failed').length} 次</Tag></div>
 {!ref.length&&<Alert style={{margin:'15px 0'}} type="warning" message="本题没有参考工具操作；空参考也可能是无需修改数据的任务，不能据此认定实际调用多余。"/>}
 {!rows.length?<Empty description="暂无可比较的工具调用"/>:<><div className="path-column-titles"><b>题目参考解决路径</b><b>Agent 实际执行路径</b></div><div className="path-rows">{rows.map((row,index)=>{
 const keys=row.ref&&row.actual?[...new Set([...Object.keys(row.ref.arguments||{}),...Object.keys(row.actual.arguments||{})])].filter(k=>canonical(row.ref.arguments?.[k])!==canonical(row.actual.arguments?.[k])):[];
 return <div className={'path-row '+row.kind} key={index}>
 {[['ref','refIndex'],['actual','actualIndex']].map(([field,idx])=>{
 const item=row[field];return <div className={'path-node '+(item?'':'empty')} key={field}>{item?<><div className="path-node-top"><span className="path-step">{row[idx]}</span><b>{item.name}</b>{field==='actual'&&<Tag color={item.status==='failed'?'red':item.status==='success'?'green':'blue'}>{item.status==='failed'?'失败':item.status==='success'?'成功':'未返回'}</Tag>}</div>
 <div className="path-node-meta">{field==='ref'?`参考 action_id: ${item.action_id||'—'}`:`消息 #${item.message_index??'—'} · call_id: ${item.call_id}`}</div>
 {item.error&&<p className="tool-error-text">{item.error}</p>}{field==='actual'&&item.recovery&&<Tag color="cyan">后续修复候选 → 实际调用 #{item.recovery.position}</Tag>}
 <details open={allArgs||row.kind==='arguments'}><summary>调用参数{keys.length>0?' · 差异字段：'+keys.join('、'):''}</summary><pre>{JSON.stringify(item.arguments||{},null,2)}</pre></details></>:<span>此处无对齐步骤</span>}</div>
 })}<div className="path-match-label"><Tag color={row.kind==='exact'?'green':row.kind==='arguments'?'orange':'default'}>{labels[row.kind]}</Tag></div>
 </div>})}</div></>}
 <p className="muted mini">“同参数”采用结构化精确比较，忽略对象键顺序，保留数组顺序；不同位置的同一工具也可能因序列对齐而显示未对齐。此结果不替代 τ 的 DB、ACTION 或其他判分。</p>
 </div>;
}
