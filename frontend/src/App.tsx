import {useEffect,useMemo,useRef,useState} from 'react'
import {
  Background, ReactFlow, ReactFlowProvider, Panel, useReactFlow,
  useOnViewportChange, type Edge, type XYPosition,
} from '@xyflow/react'
import {api,canConnect,locked,titles,type Kind,type Project,type Shot} from './api'
import {useCanvas} from './hooks/useCanvas'
import {nodeTypes,type ShotNode} from './components/nodes/ShotCard'
import {Inspector} from './components/Inspector'

function Zoom() {
  const flow = useReactFlow()
  const [percent,setPercent] = useState(100)
  useOnViewportChange({onChange:v=>setPercent(Math.round(v.zoom*100))})
  return <Panel position="bottom-right" className="zoom">
    <button onClick={()=>void flow.zoomOut()}>缩小</button><span>{percent}%</span>
    <button onClick={()=>void flow.zoomIn()}>放大</button>
    <button onClick={()=>void flow.fitView({padding:0.2,maxZoom:1})}>适应画布</button>
  </Panel>
}

function Editor({project,projects,select}:{
  project:Project;projects:Project[];select:(id:string)=>void
}) {
  const {graph,path,refresh,error,setError,offline} = useCanvas(project.id)
  const flow = useReactFlow<ShotNode,Edge>()
  const surface = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const [positions,setPositions] = useState<Record<string,XYPosition>>({})
  const [opened,setOpened] = useState('')
  const [edgeId,setEdgeId] = useState('')
  const assets = useMemo(()=>new Map(graph?.assets.map(a=>[a.id,a])),[graph?.assets])
  const nodes:ShotNode[] = useMemo(()=>graph?.nodes.map(shot=>({
    id:shot.id,type:shot.node_type,position:positions[shot.id] ?? {x:shot.pos_x,y:shot.pos_y},
    data:{shot,asset:assets.get(shot.asset_id || '')},
  })) ?? [],[graph?.nodes,assets,positions])
  const edges:Edge[] = useMemo(()=>graph?.edges.map(e=>({
    id:e.id,source:e.source_node_id,target:e.target_node_id,targetHandle:e.port_type,
    sourceHandle:graph.nodes.find(n=>n.id===e.source_node_id)?.node_type==='gen_video'?'last_frame':'image',
    selected:e.id===edgeId,
  })) ?? [],[graph,edgeId])
  const selected = graph?.nodes.find(n=>n.id===opened)
  const activeEdge = edges.find(e=>e.id===edgeId)
  const edgeTarget = graph?.nodes.find(n=>n.id===activeEdge?.target)

  async function perform(fn:()=>Promise<void>) {
    setError('')
    try {await fn()} catch(e) {setError(String(e))}
  }
  async function create(kind:Kind) {
    if (!surface.current || !graph) return
    menu.current?.hidePopover()
    const rect = surface.current.getBoundingClientRect()
    const center = flow.screenToFlowPosition({x:rect.left+rect.width/2,y:rect.top+rect.height/2})
    const position = {x:center.x-104,y:center.y-70}
    while (nodes.some(n=>Math.abs(n.position.x-position.x)<235 && Math.abs(n.position.y-position.y)<150)) {
      position.x+=250
    }
    await api(path+'/nodes','POST',{node_type:kind,pos_x:position.x,pos_y:position.y})
    await refresh()
    void flow.setCenter(position.x+104,position.y+70,{zoom:flow.getZoom(),duration:180})
  }
  return <main>
    <header className="bar">
      <label className="project-label">项目<select aria-label="项目" value={project.id} onChange={e=>select(e.target.value)}>
        {projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
        <option value="new">新建项目…</option>
      </select></label>
      <button className="primary" disabled={!graph} onClick={()=>menu.current?.togglePopover()}>添加节点</button>
      <div ref={menu} popover="auto" className="menu">{(Object.keys(titles) as Kind[]).map(k=>
        <button key={k} onClick={()=>void perform(()=>create(k))}>{titles[k]}</button>)}</div>
    </header>
    <div className="surface" ref={surface}>
    {graph && <ReactFlow<ShotNode,Edge> nodes={nodes} edges={edges} nodeTypes={nodeTypes}
      fitView={!!nodes.length} fitViewOptions={{maxZoom:1,padding:0.2}} minZoom={0.15} maxZoom={2}
      deleteKeyCode={null} edgesReconnectable={false} multiSelectionKeyCode={null}
      onNodesChange={changes=>{if (!changes.some(c=>c.type==='position' && c.position)) return
        setPositions(prev=>{
        const next = {...prev}
        for (const c of changes) if(c.type==='position' && c.position) next[c.id]=c.position
        return next
      })}}
      onNodeDragStop={(_e,n)=>void perform(async()=>{
        try {
          await api(path+'/nodes/'+n.id,'PATCH',{pos_x:n.position.x,pos_y:n.position.y})
          await refresh()
        } finally {
          setPositions(prev=>{const next={...prev};delete next[n.id];return next})
        }
      })}
      onNodeClick={(_e,n)=>{setEdgeId('');setOpened(n.id)}}
      onEdgeClick={(_e,e)=>setEdgeId(e.id)} onPaneClick={()=>setEdgeId('')}
      isValidConnection={c=>canConnect(graph,{source:c.source,target:c.target,sourceHandle:c.sourceHandle??null,targetHandle:c.targetHandle??null})}
      onConnect={c=>void perform(async()=>{
        await api(path+'/edges','POST',{source_node_id:c.source,target_node_id:c.target,port_type:c.targetHandle})
        await refresh()
      })} proOptions={{hideAttribution:true}}>
      <Background gap={18} size={0.75} color="#becdce"/><Zoom/>
      {activeEdge && edgeTarget && !locked(edgeTarget) && <Panel position="bottom-left"><button className="panel-action" onClick={()=>void perform(async()=>{
        await api(path+'/edges/'+edgeId,'DELETE');setEdgeId('');await refresh()
      })}>删除连线</button></Panel>}
    </ReactFlow>}
    {(error || offline) && <div className="notice" role="alert">{error || '连接中断，正在重连'}
      {error && <button onClick={()=>{setError('');void refresh()}}>重试</button>}</div>}
    </div>
    {selected && <Inspector key={selected.id} shot={selected} asset={assets.get(selected.asset_id ?? '')}
      close={()=>setOpened('')} action={async(suffix,method,body)=>{
        const result=await api<Shot|undefined>(path+'/nodes/'+selected.id+suffix,method,body)
        await refresh()
        if (suffix==='/fork' && result) void flow.setCenter(result.pos_x+104,result.pos_y+70,{zoom:flow.getZoom(),duration:220})
      }}/>}
  </main>
}

export default function App() {
  const [projects,setProjects] = useState<Project[]>([])
  const [pid,setPid] = useState('')
  const [error,setError] = useState('')
  function choose(id:string) {setPid(id);localStorage.setItem('needleeye.project',id)}
  async function start() {
    try {
      setError('')
      const list=await api<Project[]>('/api/projects')
      if (!list.length) list.push(await api<Project>('/api/projects','POST',{name:'未命名项目'}))
      setProjects(list)
      choose(list.find(p=>p.id===localStorage.getItem('needleeye.project'))?.id ?? list[0].id)
    } catch(e) {setError(String(e))}
  }
  useEffect(()=>{void start()},[])
  const project=projects.find(p=>p.id===pid)
  async function select(id:string) {
    if (id!=='new') {choose(id);return}
    const name=window.prompt('项目名称')?.trim()
    if (!name) return
    try {
      const p=await api<Project>('/api/projects','POST',{name})
      setProjects(prev=>[...prev,p]);choose(p.id)
    } catch(e) {setError(String(e))}
  }
  if (error) return <div role="alert" className="notice">{error}<button onClick={()=>void start()}>重试</button></div>
  return project ? <ReactFlowProvider key={pid}><Editor project={project} projects={projects} select={select}/></ReactFlowProvider> :
    <p className="loading">正在打开画布…</p>
}
