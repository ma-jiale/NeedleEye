import {useEffect, useRef, useState} from 'react'
import type {Dimensions, NodeChange, XYPosition} from '@xyflow/react'
import {api, type Shot} from '../api'

interface Layout {
  measured?: Dimensions
  position?: XYPosition
  saved?: boolean
}
type Layouts = Record<string, Layout>

function applyLayoutChanges(previous:Layouts, changes:NodeChange[]) {
  const next = {...previous}
  for (const change of changes) {
    if (change.type === 'dimensions' && change.dimensions) {
      next[change.id] = {...next[change.id], measured:change.dimensions}
    }
    if (change.type === 'position' && change.position) {
      next[change.id] = {...next[change.id], position:change.position, saved:false}
    }
  }
  return next
}

function reconcile(layouts:Layouts, shots:Shot[]) {
  const byId = new Map(shots.map(shot => [shot.id, shot]))
  let next = layouts
  for (const [id, layout] of Object.entries(layouts)) {
    const shot = byId.get(id)
    if (shot && !(layout.saved && layout.position?.x === shot.pos_x && layout.position.y === shot.pos_y)) continue
    if (next === layouts) next = {...layouts}
    if (shot) next[id] = {measured:layout.measured}
    else delete next[id]
  }
  return next
}

export function useNodeLayout(path:string, shots:Shot[] | undefined, refresh:()=>Promise<void>) {
  const [layouts, setLayouts] = useState<Layouts>({})
  const writes = useRef(new Map<string, Promise<unknown>>())
  useEffect(() => {
    if (shots) setLayouts(previous => reconcile(previous, shots))
  }, [shots])

  function onNodesChange(changes:NodeChange[]) {
    if (changes.some(c => c.type === 'dimensions' || c.type === 'position')) {
      setLayouts(previous => applyLayoutChanges(previous, changes))
    }
  }

  async function savePosition(id:string, position:XYPosition) {
    setLayouts(prev => ({...prev, [id]:{...prev[id], position, saved:false}}))
    const write = () => api(path+'/nodes/'+id, 'PATCH', {pos_x:position.x, pos_y:position.y})
    const pending = (writes.current.get(id) ?? Promise.resolve()).then(write, write)
    writes.current.set(id, pending)
    function finish(saved:boolean) {
      setLayouts(prev => prev[id]?.position !== position ? prev : {
        ...prev, [id]:{measured:prev[id].measured, position:saved ? position : undefined, saved},
      })
    }
    try {
      await pending
      finish(true)
    } catch (error) {
      finish(false)
      throw error
    } finally {
      if (writes.current.get(id) === pending) writes.current.delete(id)
      await refresh()
    }
  }
  return {layouts, onNodesChange, savePosition}
}
