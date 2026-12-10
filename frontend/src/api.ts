import type { Connection } from '@xyflow/react'

export const titles = {source_image:'素材图片', gen_image:'生成图片', gen_video:'图生视频'} as const
export type Choice = keyof typeof titles
export type Port = 'ref_image' | 'start_frame'
export const statuses = {DRAFT:'草稿', QUEUED:'排队中', RUNNING:'生成中', SUCCEEDED:'已完成', FAILED:'失败'}
export interface Project { id:string; name:string }
export interface Shot {
  display_name:string;
  id:string; node_type:Choice; status:keyof typeof statuses; asset_id:string|null;
  pos_x:number; pos_y:number; provider:string|null; prompt:string;
  params_json:Record<string, unknown>; error_msg:string|null
}
export interface Asset {
  id:string; media_type:'image'|'video'; file_path:string; thumb_path:string;
  last_frame_path:string|null; width:number; height:number
}
export interface Link {id:string; source_node_id:string; target_node_id:string; port_type:Port}
export interface Graph extends Project {nodes:Shot[]; edges:Link[]; assets:Asset[]}

export async function api<T>(url:string, method='GET', data?:unknown):Promise<T> {
  const form = data instanceof FormData
  const response = await fetch(url, {method,
    headers:data && !form ? {'Content-Type':'application/json'} : undefined,
    body:form ? data : JSON.stringify(data)})
  if (!response.ok) {
    const error = await response.json().catch(() => null)
    throw new Error(typeof error?.detail === 'string' ? error.detail : '请求失败，请重试')
  }
  return response.status === 204 ? undefined as T : response.json()
}
export const locked = (s:Shot) => ['SUCCEEDED','RUNNING','QUEUED'].includes(s.status)
export function connectionPort(graph:Graph, connection:Connection):Port|null {
  if (connection.targetHandle!=='input') return null
  const target = graph.nodes.find(n=>n.id===connection.target)
  const port = target?.node_type==='gen_video' && target.provider!=='minimax_ref2va' ? 'start_frame' : 'ref_image'
  return canConnect(graph,{...connection,targetHandle:port}) ? port : null
}
export function canConnect(graph:Graph, c:Connection) {
  const from = graph.nodes.find(n=>n.id===c.source)
  const to = graph.nodes.find(n=>n.id===c.target)
  const asset = graph.assets.find(a=>a.id===from?.asset_id)
  if (!from || !to || from.id===to.id || from.status!=='SUCCEEDED' || !asset || locked(to)) return false
  if (c.sourceHandle!==(asset.media_type==='video'?'last_frame':'image')) return false
  if (asset.media_type==='video' && !asset.last_frame_path) return false
  const port = c.targetHandle
  const mini = to.provider==='minimax_ref2va'
  if (mini && graph.edges.filter(e=>e.target_node_id===to.id).length>=9) return false
  if (to.node_type==='source_image' || (to.node_type==='gen_image' || mini ? port!=='ref_image' : port!=='start_frame')) return false
  const neighbors = new Map<string,string[]>()
  for (const e of graph.edges) {
    if (e.target_node_id===to.id && e.port_type===port && (port!=='ref_image' || e.source_node_id===from.id)) return false
    const next = neighbors.get(e.source_node_id) ?? []
    next.push(e.target_node_id)
    neighbors.set(e.source_node_id,next)
  }
  const seen = new Set<string>()
  const queue = [to.id]
  while (queue.length) {
    const id = queue.pop()!
    if (id===from.id) return false
    if (seen.has(id)) continue
    seen.add(id)
    queue.push(...(neighbors.get(id) ?? []))
  }
  return true
}
