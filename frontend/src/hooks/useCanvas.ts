import {useCallback,useEffect,useRef,useState} from 'react'
import {api,type Graph} from '../api'

export function useCanvas(pid:string) {
  const [graph,setGraph] = useState<Graph|null>(null)
  const [error,setError] = useState('')
  const [offline,setOffline] = useState(false)
  const revision = useRef(0)
  const path = '/api/projects/'+pid
  const refresh = useCallback(async () => {
    const ticket = ++revision.current
    try {
      const next = await api<Graph>(path)
      if (ticket===revision.current) setGraph(next)
    } catch (e) {
      if (ticket===revision.current) setError(String(e))
    }
  },[path])
  useEffect(() => {
    let stopped = false
    let timer:number
    let socket:WebSocket
    function connect() {
      socket = new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws/projects/'+pid)
      socket.onopen = () => { if (!stopped) {setOffline(false); void refresh()} }
      socket.onmessage = () => { if (!stopped) void refresh() }
      socket.onclose = () => {
        if (!stopped) {setOffline(true); timer=window.setTimeout(connect,1500)}
      }
    }
    void refresh()
    connect()
    return () => {
      stopped = true
      revision.current += 1 // Invalidate any refresh still in flight.
      clearTimeout(timer)
      socket.close()
    }
  },[pid,refresh])
  return {graph,path,refresh,error,setError,offline}
}
