import {useEffect,useRef,useState} from 'react'
import {locked,statuses,titles,type Asset,type Shot} from '../api'

import {Ref2VAFields,readRef2VAFields} from './Ref2VAFields'

const aspectRatios = ['16:9', '9:16', '1:1', '4:3', '3:4', '3:2', '2:3']

interface Props {
  references:Asset[]
  shot:Shot; asset?:Asset; close:()=>void
  action:(suffix:string,method:string,body?:unknown)=>Promise<void>
}
export function Inspector({shot,asset,references,close,action}:Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [prompt,setPrompt] = useState(shot.prompt)
  const [provider,setProvider] = useState(shot.provider || '')
  const mini = provider==='minimax_ref2va'
  const [ratio,setRatio] = useState(() => aspectRatios.find(value => value === shot.params_json.aspect_ratio) ?? '16:9')
  const [duration,setDuration] = useState(Number(shot.params_json.duration ?? 5))
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const source = shot.node_type==='source_image'
  const video = shot.node_type==='gen_video'
  const readonly = locked(shot)
  useEffect(()=>{ref.current?.showModal()},[])
  async function run(suffix:string,method:string,body?:unknown) {
    if (busy) return
    setBusy(true); setError('')
    try {await action(suffix,method,body); close()}
    catch (e) {setError(String(e))}
    finally {setBusy(false)}
  }
  function upload(file?:File) {
    if (!file || busy) return
    const data = new FormData()
    data.append('file',file)
    void run('/upload','POST',data)
  }
  const title = titles[shot.node_type]
  return <dialog ref={ref} onCancel={close} aria-label={title} className="inspector">
    <div className="dialog-head"><h2>{title}</h2><button onClick={close}>关闭</button></div>
    <small>{statuses[shot.status]}{asset && ' · '+asset.width+' × '+asset.height}</small>
    {asset && (asset.media_type==='image'? <img className="preview" alt="原图预览" src={asset.file_path}/> :
      <video className="preview" src={asset.file_path} controls preload="metadata"/>)}
    {source && !asset && <label className="drop" onDragOver={e=>e.preventDefault()}
      onDrop={e=>{e.preventDefault();upload(e.dataTransfer.files[0])}}>
      选择或拖入图片<input type="file" accept="image/*" disabled={busy} onChange={e=>upload(e.target.files?.[0])}/></label>}
    {!source && <form id="edit" onSubmit={e=>{
      e.preventDefault()
      const submitter = (e.nativeEvent as SubmitEvent).submitter as HTMLButtonElement | null
      const generate = submitter?.value==='generate'
      void run(generate?'/generate':'',generate?'POST':'PATCH',{
        provider,prompt,params_json:mini?{duration,...readRef2VAFields(e.currentTarget)}:video?{duration}:{...shot.params_json,aspect_ratio:ratio}
      })
    }}>
      <fieldset disabled={readonly || busy}>
        <label>提示词<textarea value={readonly?shot.prompt:prompt} onChange={e=>setPrompt(e.target.value)} rows={3}/></label>
        <div className="fields"><label>{video?'模型':'服务'}<select value={readonly?shot.provider ?? '':provider} onChange={e=>setProvider(e.target.value)}>
          {video?<><option value="video_api">Video API</option><option value="minimax_ref2va">MiniMax</option></>:<><option value="codex">Codex</option><option value="image_api">Image API</option></>}
        </select></label>
        {video?<label>时长（秒）<input type="number" min={mini?4:1} max={mini?15:undefined} step={mini?"any":"1"} required value={duration} onChange={e=>setDuration(e.target.valueAsNumber || 0)}/></label>:
          <label>画幅<select style={{appearance:'auto'}} value={ratio} onChange={e=>setRatio(e.target.value)}>
            {aspectRatios.map(value=><option key={value}>{value}</option>)}
          </select></label>}</div>
        {mini && <Ref2VAFields params={shot.params_json} references={references}/>}
      </fieldset></form>}
    {(error || shot.error_msg) && <p role="alert">{error || shot.error_msg}</p>}
    <footer><button disabled={busy || shot.status==='QUEUED' || shot.status==='RUNNING'} onClick={()=>void run('','DELETE')}>删除节点</button>
      {!source && (shot.status==='SUCCEEDED'?<button className="primary" disabled={busy} onClick={()=>void run('/fork','POST')}>创建分支</button>:
      !readonly && <div><button form="edit" disabled={busy}>保存</button>
        <button form="edit" value="generate" className="primary" disabled={busy || !prompt.trim()}>
          {shot.status==='FAILED'?'重新生成':'生成'}
        </button></div>)}</footer>
  </dialog>
}
