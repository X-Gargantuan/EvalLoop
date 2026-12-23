import React,{useEffect,useRef} from 'react';
import {Alert,Empty,Table,Tag,Tooltip,Button} from 'antd';
import {ClockCircleOutlined,MessageOutlined,ApiOutlined,DeploymentUnitOutlined,DollarOutlined,ThunderboltOutlined} from '@ant-design/icons';
import * as echarts from 'echarts';
type D=Record<string,any>;
export const quantity=(v:any)=>typeof v==='number'?v.toLocaleString('zh-CN',{maximumFractionDigits:1}):'—';
export const duration=(v:any)=>typeof v!=='number'?'—':v<1?Math.round(v*1000)+' ms':v<60?v.toFixed(2)+' s':(v/60).toFixed(2)+' min';
const money=(v:any)=>typeof v==='number'?'$'+v.toFixed(5):'—';
const roles:D={agent:'客服 Agent',user:'模拟顾客',judge:'评分裁判'};
const outcomes:D={success:'成功',failure:'判分失败',timeout:'超时 / 步数上限',error:'运行错误',unscored:'未评分',running:'执行中'};
function Plot({option}:{option:D}){
 const ref=useRef<HTMLDivElement>(null);
 useEffect(()=>{const c=echarts.init(ref.current!);c.setOption(option);const r=new ResizeObserver(()=>c.resize());r.observe(ref.current!);return()=>{r.disconnect();c.dispose()}},[option]);
 return <div className="eff-plot" ref={ref}/>;
}
function Metric({icon,label,value,note}:{icon:React.ReactNode,label:string,value:React.ReactNode,note:string}){
 return <div className="eff-card"><div className="eff-label"><span className="eff-icon">{icon}</span>{label}</div><strong>{value}</strong><small>{note}</small></div>;
}
function RoleTable({models}:{models:D}){
 return <Table<D> rowKey="key" size="small" pagination={false} scroll={{x:780}} dataSource={Object.entries(models).map(([key,v])=>({key,label:roles[key],...(v as D)}))} columns={[
 {title:'调用归属',dataIndex:'label'},{title:'模型调用',dataIndex:'logical_calls',render:quantity},
 {title:<Tooltip title="HTTP发送次数，包含失败、SDK重试和结构化回复重试；已有模型回复无法恢复此数量">实际请求</Tooltip>,dataIndex:'requests',render:quantity},
 {title:'重试',dataIndex:'retries',render:quantity},{title:'输入 Token',dataIndex:'input_tokens',render:quantity},
 {title:'输出 Token',dataIndex:'output_tokens',render:quantity},{title:'缓存输入',dataIndex:'cached_tokens',render:quantity},
 {title:'用量覆盖',render:(_,r)=>`${r.usage_known??0} / ${r.usage_expected??0}`},
 {title:'已知费用 · USD',dataIndex:'cost_usd',render:money}
 ]}/>;
}
export function TrialEfficiency({metric,onTools}:{metric?:D,onTools?:()=>void}){
 if(!metric)return <Empty description="尚未开始执行，暂无效率数据"/>;
 const m=metric,a=m.models.agent;
 const logical=Object.values(m.models).reduce((s:number,v:any)=>s+(v.logical_calls||0),0);
 const hasCalls=Object.values(m.models).some((v:any)=>v.logical_calls!==null);
 return <div className="efficiency"><div className="eff-section-title"><div><div className="eyebrow">TRIAL PERFORMANCE</div><h2>本次执行效率</h2></div><Tag color={m.source==='events'?'blue':'default'}>{m.source==='events'?'实时事件采集':m.source==='offline_replay'?'离线回放 · 非真实API开销':'历史结果 · 部分指标缺失'}</Tag></div>
 <div className="eff-cards">
 <Metric icon={<ClockCircleOutlined/>} label="端到端耗时" value={duration(m.end_to_end_s)} note="任务开始 → 交互结束；不含判分"/>
 <Metric icon={<MessageOutlined/>} label="首个有效反馈" value={duration(m.first_feedback_s)} note="非流式整条回复完成时间 · 规则识别"/>
 <Metric icon={<ApiOutlined/>} label="模型 / 工具调用" value={<button className="tool-metric-link" onClick={onTools}>{`${hasCalls?logical:'—'} / ${quantity(m.tool_calls)}`}</button>} note="模型包含客服、顾客与裁判"/>
 <Metric icon={<DeploymentUnitOutlined/>} label="交互轮数" value={quantity(m.rounds)} note="顾客发言 → 客服可见回复；工具循环不计轮"/>
 <Metric icon={<ThunderboltOutlined/>} label="客服 Token" value={quantity(a.total_tokens)} note={`输入 ${quantity(a.input_tokens)} · 输出 ${quantity(a.output_tokens)}`}/>
 <Metric icon={<DollarOutlined/>} label="本次已知模型费用" value={money(m.reported_cost_usd)} note={m.cost_complete?'USD · 按提供商用量估算':'部分或缺失 · 不等于完整任务费用'}/>
 </div>
 <div className="eff-two"><section><h2>阶段耗时</h2><div className="eff-facts"><div>客服模型累计<span>{duration(a.duration_s)}</span></div><div>模拟顾客模型累计<span>{duration(m.models.user.duration_s)}</span></div><div>工具执行累计<span>{duration(m.tool_duration_s)}</span></div><div>评分阶段墙钟<span>{duration(m.scoring_s)}</span></div><div>含判分总耗时<span>{duration(m.trial_total_s)}</span></div><div>工具错误 / 同参数失败重试<span>{quantity(m.tool_errors)} / {quantity(m.tool_retries)}</span></div></div><p className="muted mini">模型累计时间包含调用内部等待；并行时不能直接相加视为墙钟耗时。</p></section>
 <section><h2>首个反馈证据</h2>{m.first_feedback?<><Tag color="cyan">{m.first_feedback.method} · 待人工复核</Tag><span className="muted mini">事件 #{m.first_feedback.seq}</span><blockquote className="feedback-evidence">{m.first_feedback.text}</blockquote></>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="尚无符合规则的反馈，或历史数据缺少入口时间"/>}<p className="muted mini">排除空消息、工具调用、终止标记和纯问候 / 等待语。其余回复作为有效反馈候选，不新增模型判分。</p></section></div>
 <section><h2>模型调用与用量明细</h2><RoleTable models={m.models}/><p className="muted mini">请求重试已计入实际请求。用量覆盖为已上报用量的请求数 / 应记录请求数；无用量的失败请求开销未知。历史消息可能包含初始顾客消息，不能恢复完整调用次数。</p><p className="muted mini">{m.cost_scope}。缓存 Token 是输入 Token 的子集，不重复相加。</p></section></div>;
}
export function EfficiencyDashboard({summary,trials,onInspect,onTools}:{summary:D,trials:D[],onInspect:(r:D)=>void,onTools?:()=>void}){
 const s=summary;if(!s)return <Empty description="暂无执行统计"/>;
 const e=s.end_to_end,f=s.first_feedback;
 const entries:D[]=Object.entries(s.durations_by_outcome).map(([key,v])=>({key,label:outcomes[key],...(v as D)}));
 const distributions=trials.filter(t=>typeof t.end_to_end_s==='number').map(t=>({name:t.task_id+' · '+(t.trial+1),value:t.end_to_end_s,outcome:t.outcome}));
 const modelTotal=Object.values(s.roles).reduce((n:number,v:any)=>n+(v.total_tokens||0),0);
 const observed=s.roles.agent.logical_calls!=null;
 return <div className="efficiency"><div className="eff-hero"><div><div className="eyebrow">EXECUTION INTELLIGENCE</div><h2>每一次执行，都有迹可循。</h2><p>从首次反馈到最终交付，观察速度、交互与资源消耗。</p></div><div className="eff-coverage"><strong>{s.event_covered_trials}<span> / {s.completed}</span></strong><small>完成试验中的实时事件覆盖</small></div></div>
 <div className="eff-cards">
 <Metric icon={<ClockCircleOutlined/>} label="端到端 · P50" value={duration(e.p50)} note={`P95 ${duration(e.p95)} · ${e.n} 次有计时数据`}/>
 <Metric icon={<MessageOutlined/>} label="首个反馈 · P50" value={duration(f.p50)} note={`P95 ${duration(f.p95)} · 规则候选 ${f.n} 次`}/>
 <Metric icon={<ApiOutlined/>} label="模型 / 工具调用" value={<button className="tool-metric-link" onClick={onTools}>{`${observed?quantity(Object.values(s.roles).reduce((n:number,v:any)=>n+(v.logical_calls||0),0)):'—'} / ${quantity(s.tools_total)}`}</button>} note={`工具错误 ${s.tools_errors} 次 · 含执行中采集`}/>
 <Metric icon={<DeploymentUnitOutlined/>} label="平均交互轮数" value={quantity(s.rounds.mean)} note={`完成试验统计 · ${s.rounds.n} 次有对话`}/>
 <Metric icon={<ThunderboltOutlined/>} label="全部模型 Token" value={modelTotal||Object.values(s.roles).some((v:any)=>v.total_tokens===0)?quantity(modelTotal):'—'} note="客服、模拟顾客、裁判分别归属"/>
 <Metric icon={<DollarOutlined/>} label="每成功任务成本" value={money(s.cost_per_success_usd)} note={!s.success_count?'尚无成功试验':s.cost_complete?'所有完成试验模型成本 / 成功数 · USD':`费用覆盖 ${s.cost_covered_trials}/${s.completed}，无法完整计算`}/>
 </div>
 <div className="eff-two"><section><div className="eff-section-title"><h2>不同结果的耗时分布</h2><Tag>秒 · P50 / P95</Tag></div><Plot option={{tooltip:{trigger:'axis'},legend:{bottom:0},grid:{left:110,right:25,top:15,bottom:45},xAxis:{type:'value',splitLine:{lineStyle:{color:'#eef1f7'}}},yAxis:{type:'category',data:entries.map(x=>x.label),axisLine:{show:false},axisTick:{show:false}},series:[{name:'P50',type:'bar',barMaxWidth:12,itemStyle:{color:'#536dfe',borderRadius:[0,5,5,0]},data:entries.map(x=>x.p50)},{name:'P95',type:'bar',barMaxWidth:12,itemStyle:{color:'#27b8a6',borderRadius:[0,5,5,0]},data:entries.map(x=>x.p95)}]}}/><div className="eff-outcome-counts">{entries.map(x=><span key={x.key}>{x.label} <b>{x.n}</b></span>)}</div></section>
 <section><div className="eff-section-title"><h2>Token 用在哪里</h2><Tag>输入 / 输出</Tag></div><Plot option={{tooltip:{trigger:'axis'},legend:{bottom:0},grid:{left:95,right:20,top:25,bottom:45},xAxis:{type:'value',splitLine:{lineStyle:{color:'#eef1f7'}}},yAxis:{type:'category',data:Object.values(roles),axisLine:{show:false},axisTick:{show:false}},series:[{name:'输入',type:'bar',stack:'token',barWidth:24,itemStyle:{color:'#536dfe'},data:Object.values(s.roles).map((v:any)=>v.input_tokens)},{name:'输出',type:'bar',stack:'token',barWidth:24,itemStyle:{color:'#27b8a6',borderRadius:[0,5,5,0]},data:Object.values(s.roles).map((v:any)=>v.output_tokens)}]}}/><div className="eff-outcome-counts"><span>已知模型费用 <b>{money(s.reported_cost_usd)}</b></span><span>{s.cost_complete?'完成试验费用覆盖完整':'存在缺失，仅显示已知小计'}</span></div></section></div>
 <section><div className="eff-section-title"><h2>逐次执行耗时</h2><span className="muted mini">每个点是一次试验，按采集顺序展示</span></div>{distributions.length?<Plot option={{tooltip:{trigger:'axis'},grid:{left:60,right:25,top:15,bottom:60},xAxis:{type:'category',data:distributions.map(x=>x.name),axisLabel:{show:distributions.length<12}},yAxis:{type:'value',name:'秒',splitLine:{lineStyle:{color:'#eef1f7'}}},dataZoom:distributions.length>20?[{type:'inside'},{type:'slider',bottom:0,height:15}]:[],series:[{name:'端到端耗时',type:'bar',barMaxWidth:20,data:distributions.map(x=>({value:x.value,itemStyle:{color:x.outcome==='success'?'#536dfe':x.outcome==='failure'?'#ee7d86':'#ecad4f',borderRadius:[4,4,0,0]}}))}]}}/>:<Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="历史数据没有可靠的任务入口 / 交互结束时间，新运行将自动采集"/>}</section>
 <section><h2>用量与调用归属</h2><RoleTable models={s.roles}/><p className="muted mini">按请求累加输入 / 输出 Token；重试产生的已上报用量也计入。未知不是零。费用为模型 API 的 USD 估算，不包含工具和计算资源；价格不可识别时不补造费用。</p></section>
 <section><div className="eff-section-title"><h2>每次试验的效率记录 <small>{trials.length}</small></h2><Tag>按任务与重复次数归档</Tag></div><Table<D> rowKey="key" size="small" scroll={{x:950}} dataSource={trials} pagination={{pageSize:10}} columns={[
 {title:'题目 / 次数',render:(_,r)=><><b>{r.task_id}</b><div className="muted mini">第 {r.trial+1} 次</div></>},
 {title:'结果',dataIndex:'outcome',render:v=><Tag color={v==='success'?'green':v==='failure'?'red':'default'}>{outcomes[v]}</Tag>},
 {title:'端到端',dataIndex:'end_to_end_s',render:duration,sorter:(a,b)=>(a.end_to_end_s??Infinity)-(b.end_to_end_s??Infinity)},
 {title:'首个反馈',dataIndex:'first_feedback_s',render:duration},
 {title:'交互轮数',dataIndex:'rounds',render:quantity},{title:'工具调用',dataIndex:'tool_calls',render:quantity},
 {title:'客服 Token',render:(_,r)=>quantity(r.models.agent.total_tokens)},
 {title:'已知模型费用',dataIndex:'reported_cost_usd',render:money},
 {title:'详情',render:(_,r)=><Button type="link" onClick={()=>onInspect(r)}>查看效率</Button>}
 ]}/></section>
 <Alert showIcon type="info" message="统计口径" description="端到端从任务开始至交互结束，包含模拟顾客响应与环境初始化，排除评分；客服模型累计耗时另列。P50 / P95 使用有计时数据的已结束试验，并按结果分组。首个有效反馈使用可复核规则，非人工审核结论。运行中或缺少证据的指标显示 —。"/>
 </div>;
}
