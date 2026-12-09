import {useEffect, useRef, type DragEvent} from 'react'
import {useReactFlow, type XYPosition} from '@xyflow/react'
import {api, type Shot} from '../api'

async function importImages(path:string, files:File[], position:XYPosition) {
  for (const [index, file] of files.entries()) {
    const node = await api<Shot>(path+'/nodes', 'POST', {
      node_type: 'source_image',
      pos_x: position.x + index * 232,
      pos_y: position.y,
    })
    const form = new FormData()
    form.append('file', file)
    await api(path+'/nodes/'+node.id+'/upload', 'POST', form)
  }
}

function imageFiles(data:DataTransfer | null) {
  return Array.from(data?.files ?? []).filter(file => file.type.startsWith('image/'))
}

type ImportAt = (files:File[], point:XYPosition) => void

function usePasteAtPointer(importAt:ImportAt) {
  const pointer = useRef<XYPosition | null>(null)
  useEffect(() => {
    function paste(event:ClipboardEvent) {
      if (!pointer.current || event.defaultPrevented || document.querySelector('dialog[open]')) return
      if (event.target instanceof Element && event.target.closest('input, textarea, [contenteditable]')) return
      const files = imageFiles(event.clipboardData)
      if (!files.length) return
      event.preventDefault()
      importAt(files, pointer.current)
    }
    document.addEventListener('paste', paste)
    return () => document.removeEventListener('paste', paste)
  }, [importAt])
  return pointer
}

export function useCanvasImageImport(path:string, ready:boolean, refresh:()=>Promise<void>,
  perform:(operation:()=>Promise<void>)=>Promise<void>) {
  const {screenToFlowPosition} = useReactFlow()
  const importAt:ImportAt = (files, point) => {
    if (!ready || !files.length) return
    const position = screenToFlowPosition(point)
    void perform(async () => {
      try { await importImages(path, files, position) }
      finally { await refresh() }
    })
  }
  const pointer = usePasteAtPointer(importAt)
  return {
    onPointerMove(event:React.PointerEvent) {
      pointer.current = {x:event.clientX, y:event.clientY}
    },
    onPointerLeave() { pointer.current = null },
    onDragOver(event:DragEvent) {
      if (event.dataTransfer.types.includes('Files')) event.preventDefault()
    },
    onDrop(event:DragEvent) {
      if (!event.dataTransfer.types.includes('Files')) return
      event.preventDefault()
      importAt(imageFiles(event.dataTransfer), {x:event.clientX, y:event.clientY})
    },
  }
}
