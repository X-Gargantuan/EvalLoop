import React from 'react';
import {useQuery} from '@tanstack/react-query';
import {Alert,Button,Empty,Spin,Table,Tag} from 'antd';
import {DbAnalysis} from './DbAnalysis';
type D=Record<string,any>;
const kindLabels:D={changed:'值不同',type_changed:'类型 / 空值不同',missing_actual:'实际缺少',extra_actual:'实际多出'};
function Value({value,exists}:{value:any,exists:boolean}){
 return exists?<pre className="db-diff-value">{JSON.stringify(value,null,2)}</pre>:<Tag color="orange">字段 / 元素不存在</Tag>;
}
export function DbDiff({experimentId,trialKey}:{experimentId:string,trialKey:string}){
 const endpoint=`/api/experiments/${encodeURIComponent(experimentId)}/trials/${encodeURIComponent(trialKey)}/db-diff`;
 const [refresh,setRefresh]=React.useState(0);
 const q=useQuery({queryKey:['db-diff',experimentId,trialKey,refresh],queryFn:async()=>{
  const r=await fetch(endpoint+(refresh?'?refresh=true':''));const value=await r.json();if(!r.ok)throw new Error(value.detail||'终态比较失败');return value;
 },staleTime:Infinity,retry:false});
 const d=q.data;
 return <div className="db-diff"><div className="sectionhead"><h3>数据库终态字段差异</h3><Button size="small" disabled={q.isFetching} onClick={()=>setRefresh(x=>x+1)}>重新比较</Button></div>
 <p className="muted mini">仅 DB 检查失败时执行。分别重放参考路径和实际轨迹，比较隔离环境中的最终数据；不调用模型，不改原评分。</p>
 {q.isLoading&&<div className="db-diff-loading"><Spin/><span>正在严格重放两套环境并逐字段比较…</span></div>}
 {q.error&&<Alert type="error" message="未能完成字段比较" description={String(q.error)}/>}
 {d?.status==='complete'&&<><div className="db-diff-badges"><Tag color="red">发现 {d.count} 处字段差异{d.truncated?'（已截断）':''}</Tag><Tag color="green">严格重放完成</Tag><Tag color={d.recorded_context_verified?'green':'orange'}>{d.recorded_context_verified?'已校验原语言 / 数据版本':'缺少原版本记录 · 请复核来源'}</Tag></div>
 <Table<D> rowKey="path" size="small" pagination={{pageSize:10}} dataSource={d.differences} scroll={{x:640}} columns={[
 {title:'差异字段路径',dataIndex:'path',width:'40%',render:v=><code className="db-diff-path">{v}</code>},
 {title:'差异类型',dataIndex:'kind',width:110,render:v=><Tag color="orange">{kindLabels[v]||v}</Tag>},
 {title:'标准终态 · 期望值',width:'25%',render:(_,r)=><Value value={r.expected} exists={r.expected_exists}/>},
 {title:'实际终态 · 运行值',width:'25%',render:(_,r)=><Value value={r.actual} exists={r.actual_exists}/>}
 ]}/>{!d.count&&<Empty description="哈希不同但未定位到字段差异，请核对序列化规则。"/>}
 {!!d.count&&<DbAnalysis key={trialKey+':'+d.revision} experimentId={experimentId} trialKey={trialKey}/>}
 </>}
 {d&&d.status!=='complete'&&<Alert type={d.status==='error'?'error':'warning'} message={d.status==='not_reproduced'?'未复现原DB不一致':d.status==='skipped'?'已跳过字段比较':'无法可靠生成字段差异'} description={d.reason}/>}
 {!!d?.warnings?.length&&<details className="db-diff-warning"><summary>参考路径执行提示（{d.warnings.length} 条）</summary><p className="muted mini">参考操作也可能包含预期失败的查询。这里与原评分器一样记录异常后继续执行，供复核。</p><pre>{JSON.stringify(d.warnings,null,2)}</pre></details>}
 {d?.hashes&&<details><summary>标准 / 实际终态哈希</summary><pre>{JSON.stringify(d.hashes,null,2)}</pre></details>}
 </div>;
}
