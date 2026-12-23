import {Form,Input} from 'antd'
export function labelFor(v:any){
 if(!v?.id)return v?.name||'未记录'
 if(v.id==='builtin-v1')return 'v1.0.0 · 原始基线'
 return v.id.replace(/^[a-z]+-/,'')+' · '+v.name
}
export function Semver(){return <Form.Item name="semver" label="版本号（留空自动递增修订号）" rules={[{pattern:/^v?\d+\.\d+\.\d+$/,message:'请输入 1.0.1 格式的版本号'}]}><Input placeholder="例如 1.0.1 或 1.1.0"/></Form.Item>}
