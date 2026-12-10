import {useEffect,useRef,useState} from 'react'
import {choiceFor,locked,statuses,titles,type Asset,type Shot} from '../api'

import {Ref2VAFields,readRef2VAFields} from './Ref2VAFields'

interface Props {
  references: Asset[]
  shot:Shot; asset?:Asset; close:()=>void
  action:(suffix:string,method:string,body?:unknown)=>Promise<void>
}
export function Inspector({shot,asset,references,close,action}:Props) {
  const ref = useRef<HTMLDialogElement>(null)
  const [prompt,setPrompt] = useState(shot.prompt)
  const [provider,setProvider] = useState(shot.provider || '')
  const [ratio,setRatio] = useState(String(shot.params_json.aspect_ratio ?? '16:9'))
  const ref2va = shot.provider==='minimax_ref2va'
  const [duration,setDuration] = useState(Number(shot.params_json.duration ?? (ref2va?4:5)))
  const [busy,setBusy] = useState(false)
  const [error,setError] = useState('')
  const [deleting,setDeleting] = useState(false)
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
  const title = titles[choiceFor(shot)]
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
        provider,prompt,params_json:{...shot.params_json,...(ref2va?{duration,...readRef2VAFields(e.currentTarget)}:video?{duration}:{aspect_ratio:ratio})}
      })
    }}>
      <fieldset disabled={readonly || busy}>
        <label>提示词<textarea value={readonly?shot.prompt:prompt} onChange={e=>setPrompt(e.target.value)} rows={3}/></label>
        <div className="fields"><label>服务<select value={readonly?shot.provider ?? '':provider} onChange={e=>setProvider(e.target.value)}>
          {ref2va?<option value="minimax_ref2va">MiniMax Ref2VA</option>:video?<option value="video_api">Video API</option>:<><option value="codex">Codex</option><option value="image_api">Image API</option></>}
        </select></label>
        {video?<label>时长（秒）<input type="number" min={ref2va?4:1} max={ref2va?15:undefined} step={ref2va?"any":"1"} required value={duration} onChange={e=>setDuration(e.target.valueAsNumber || 0)}/></label>:
          <label>画幅<input required pattern="[1-9][0-9]*:[1-9][0-9]*" value={ratio} onChange={e=>setRatio(e.target.value)}/></label>}</div>
        {ref2va && <Ref2VAFields params={shot.params_json} references={references}/>}
      </fieldset></form>}
    {(error || shot.error_msg) && <p role="alert">{error || shot.error_msg}</p>}
    <footer><button disabled={busy || shot.status==='QUEUED' || shot.status==='RUNNING'} onClick={()=>deleting?void run('','DELETE'):setDeleting(true)}>{deleting?'确认删除节点':'删除节点'}</button>
      {!source && (shot.status==='SUCCEEDED'?<button className="primary" disabled={busy} onClick={()=>void run('/fork','POST')}>创建分支</button>:
      !readonly && <div><button form="edit" disabled={busy}>保存</button>
        <button form="edit" value="generate" className="primary" disabled={busy || !prompt.trim()}>
          {shot.status==='FAILED'?'重新生成':'生成'}
        </button></div>)}</footer>
  </dialog>
}
