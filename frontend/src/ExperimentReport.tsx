import {useQuery} from '@tanstack/react-query';
import {Alert,Button,Empty,Spin,Tag,Typography} from 'antd';
import {DownloadOutlined,FileMarkdownOutlined,ReloadOutlined} from '@ant-design/icons';
import {api} from './api';
import './report.css';

export function ExperimentReport({experimentId}:{experimentId:string}){
 const query=useQuery({queryKey:['analysis-report',experimentId],queryFn:()=>api('/experiments/'+experimentId+'/analysis-report')});
 if(query.isLoading)return <section><Spin/> 正在读取本地分析报告…</section>;
 if(query.error)return <section><Alert type="error" showIcon message="分析报告读取失败" description={String(query.error)}/><Button onClick={()=>query.refetch()}>重试</Button></section>;
 const report=query.data;
 if(!report?.available)return <section><div className="eyebrow">EXPERIMENT REPORT</div><h2>实验分析报告</h2><Empty description="这次实验尚未撰写分析报告"/><p className="muted">报告按实验独立保存。将 Markdown 文档放到下面的本地路径，刷新即可在线查看。</p><Typography.Text copyable code>{report?.local_path}</Typography.Text><p><Button icon={<ReloadOutlined/>} onClick={()=>query.refetch()}>刷新报告</Button></p></section>;
 return <div className="experiment-report">
  <section className="report-file-card">
   <div className="report-file-heading"><div className="report-file-icon"><FileMarkdownOutlined/></div><div><div className="eyebrow">EXPERIMENT REPORT</div><h2>{report.title}</h2><div className="report-metadata"><Tag color="blue">Markdown</Tag><span>{(report.size/1024).toFixed(1)} KB</span><span>更新于 {new Date(report.modified*1000).toLocaleString()}</span></div></div></div>
   <div className="actions"><Button href={report.source_url} target="_blank" rel="noopener noreferrer" icon={<FileMarkdownOutlined/>}>查看 Markdown 原文</Button><Button href={report.download_url} icon={<DownloadOutlined/>}>下载 .md</Button><Button icon={<ReloadOutlined/>} onClick={()=>query.refetch()} loading={query.isFetching}>刷新报告</Button></div>
   <p className="report-local-path"><Typography.Text copyable>{report.local_path}</Typography.Text></p>
  </section>
  <div className="report-reading-layout">
   <nav className="report-toc" aria-label="报告目录"><b>报告目录</b>{report.headings.filter((h:any)=>h.level>=2&&h.level<=3).map((h:any)=><a key={h.id} className={'report-toc-level-'+h.level} href={'#'+h.id}>{h.text}</a>)}</nav>
   <section className="report-document"><div className="report-preview-label">在线阅读 · 与本地 Markdown 同源</div><article className="report-markdown" dangerouslySetInnerHTML={{__html:report.html}}/></section>
  </div>
 </div>
}
