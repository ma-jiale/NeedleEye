import {useRef, useState} from 'react'
import type {Shot} from '../../api'

const labels = {
  source_image: {title:'素材图片', path:'M2 3h12v10H2z M3 11l3-4 3 3 2-2 3 3 M10.5 5.5h.1'},
  gen_image: {title:'生成图像', path:'m6 3 1.4 3.6L11 8l-3.6 1.4L6 13 4.6 9.4 1 8l3.6-1.4z M12.5 1v4 M10.5 3h4'},
  gen_video: {title:'生成视频', path:'M1.5 4h8.5v8H1.5z M10 7l4-2v6l-4-2'},
}

export function NodeLabel({shot,rename}:{shot:Shot;rename:(id:string,name:string)=>Promise<void>}) {
  const [draft,setDraft] = useState<string|null>(null)
  const [saving,setSaving] = useState(false)
  const cancelled = useRef(false)
  const {title,path} = labels[shot.node_type]
  const name = shot.display_name || title

  function edit() {
    if (saving) return
    cancelled.current = false
    setDraft(name)
  }
  async function finish(value:string) {
    const next = value.trim()
    setDraft(null)
    if (cancelled.current || next === name || next === shot.display_name) return
    setSaving(true)
    try {await rename(shot.id,next)}
    finally {setSaving(false)}
  }
  return <div className="shot-name nodrag nopan" onDoubleClick={e=>e.stopPropagation()}>
    <svg viewBox="0 0 16 16" role="img" aria-label={title} fill="none" stroke="currentColor"
      strokeWidth="1.4" strokeLinejoin="round" strokeLinecap="round"><path d={path}/></svg>
    {draft===null ? <button type="button" title={name} disabled={saving} onDoubleClick={edit}
      onKeyDown={e=>{if(e.key==='Enter'){e.stopPropagation();e.preventDefault();edit()}}}>{name}</button> :
      <input autoFocus aria-label="节点名称" value={draft} placeholder={title} onFocus={e=>e.target.select()}
        onChange={e=>setDraft(e.target.value)} onBlur={e=>void finish(e.currentTarget.value)}
        onKeyDown={e=>{
          e.stopPropagation()
          if(e.nativeEvent.isComposing || e.nativeEvent.keyCode===229) return
          if(e.key==='Escape') cancelled.current = true
          if(e.key==='Enter' || e.key==='Escape'){e.preventDefault();e.currentTarget.blur()}
        }}/>}
  </div>
}
