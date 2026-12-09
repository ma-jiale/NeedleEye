import {useCallback,useEffect,useMemo,useRef,useState} from 'react'
import {
  Background, ReactFlow, ReactFlowProvider, Panel, NodeToolbar, Position, useReactFlow,
  useOnViewportChange, type Connection, type Edge, type ReactFlowProps,
} from '@xyflow/react'
import {api,availablePorts,locked,titles,type Choice,type Port,type Project,type Shot} from './api'
import {useCanvas} from './hooks/useCanvas'
import {useCanvasImageImport} from './hooks/useCanvasImageImport'
import {useNodeLayout} from './hooks/useNodeLayout'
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

function ProjectFlow(props:ReactFlowProps<ShotNode,Edge>) {
  const [fitOnOpen] = useState(() => Boolean(props.nodes?.length))
  return <ReactFlow {...props} fitView={fitOnOpen}/>
}

function Editor({project,projects,select,onSaved,onCreated}:{
  project:Project;projects:Project[];select:(id:string)=>void;onSaved:(p:Project)=>void;onCreated:(p:Project)=>void
}) {
  const {graph,path,refresh,error,setError,offline} = useCanvas(project.id)
  const flow = useReactFlow<ShotNode,Edge>()
  const surface = useRef<HTMLDivElement>(null)
  const menu = useRef<HTMLDivElement>(null)
  const saveDialog = useRef<HTMLDialogElement>(null)
  const [creating,setCreating] = useState(false)
  const [projectName,setProjectName] = useState(project.name)
  const [saving,setSaving] = useState(false)
  const [saved,setSaved] = useState(false)
  const [saveError,setSaveError] = useState('')
  const [pendingEdits,setPendingEdits] = useState(0)
  useEffect(()=>{
    if (!saved) return
    const timer = window.setTimeout(()=>setSaved(false),1800)
    return ()=>clearTimeout(timer)
  },[saved])
  function openProjectDialog(isNew:boolean) {
    setCreating(isNew)
    setProjectName(isNew?'':project.name)
    setSaveError('')
    saveDialog.current?.showModal()
  }
  async function submitProject() {
    if (!projectName.trim() || saving) return
    setSaving(true)
    setSaveError('')
    try {
      const updated = await api<Project>(creating?'/api/projects':path,creating?'POST':'PATCH',{name:projectName.trim()})
      saveDialog.current?.close()
      if (creating) onCreated(updated)
      else {onSaved(updated);setSaved(true)}
    } catch(e) {setSaveError(String(e))}
    finally {setSaving(false)}
  }
  const {layouts,onNodesChange,savePosition} = useNodeLayout(path,graph?.nodes,refresh)
  const [opened,setOpened] = useState('')
  const [edgeId,setEdgeId] = useState('')
  const [frameChoice,setFrameChoice] = useState<Connection|null>(null)
  const assets = useMemo(()=>new Map(graph?.assets.map(a=>[a.id,a])),[graph?.assets])
  const perform = useCallback(async (fn:()=>Promise<void>) => {
    setError('')
    setSaved(false)
    setPendingEdits(n=>n+1)
    try {await fn()} catch(e) {setError(String(e))}
    finally {setPendingEdits(n=>n-1)}
  },[setError])
  const renameNode = useCallback((id:string, name:string) => perform(async()=>{
    await api(path+'/nodes/'+id,'PATCH',{display_name:name})
    await refresh()
  }),[path,refresh,perform])
  const nodes:ShotNode[] = useMemo(()=>graph?.nodes.map(shot=>({
    id:shot.id,type:shot.node_type,measured:layouts[shot.id]?.measured,
    position:layouts[shot.id]?.position ?? {x:shot.pos_x,y:shot.pos_y},
    data:{shot,asset:assets.get(shot.asset_id || ''),renameNode},
  })) ?? [],[graph?.nodes,assets,layouts,renameNode])
  const edges:Edge[] = useMemo(()=>graph?.edges.map(e=>({
    id:e.id,source:e.source_node_id,target:e.target_node_id,targetHandle:'input',
    sourceHandle:graph.nodes.find(n=>n.id===e.source_node_id)?.node_type==='gen_video'?'last_frame':'image',
    selected:e.id===edgeId,
  })) ?? [],[graph,edgeId])
  const selected = graph?.nodes.find(n=>n.id===opened)
  const activeEdge = edges.find(e=>e.id===edgeId)
  const edgeTarget = graph?.nodes.find(n=>n.id===activeEdge?.target)

  const imageImport = useCanvasImageImport(path, !!graph, refresh, perform)
  function connect(connection:Connection, port:Port) {
    setFrameChoice(null)
    void perform(async()=>{
      await api(path+'/edges','POST',{source_node_id:connection.source,target_node_id:connection.target,port_type:port})
      await refresh()
    })
  }
  async function create(kind:Choice) {
    if (!surface.current || !graph) return
    menu.current?.hidePopover()
    const rect = surface.current.getBoundingClientRect()
    const center = flow.screenToFlowPosition({x:rect.left+rect.width/2,y:rect.top+rect.height/2})
    const position = {x:center.x-104,y:center.y-70}
    while (nodes.some(n=>Math.abs(n.position.x-position.x)<235 && Math.abs(n.position.y-position.y)<150)) {
      position.x+=250
    }
    const video = kind==='gen_video' || kind==='text_video'
    await api(path+'/nodes','POST',{node_type:video?'gen_video':kind,
      params_json:video?{video_mode:kind==='text_video'?'text':'frames'}:{},
      pos_x:position.x,pos_y:position.y})
    await refresh()
    void flow.setCenter(position.x+104,position.y+70,{zoom:flow.getZoom(),duration:180})
  }
  return <main>
    <header className="bar">
      <label className="project-label">项目<select aria-label="项目" value={project.id} onChange={e=>select(e.target.value)}>
        {projects.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}
      </select></label>
      <div className="bar-actions">
      <button onClick={()=>openProjectDialog(true)}>新建项目</button>
      <button disabled={!graph || pendingEdits>0} onClick={()=>openProjectDialog(false)} aria-live="polite">{saved?'已保存':'保存项目'}</button>
      <button className="primary" disabled={!graph} onClick={()=>menu.current?.togglePopover()}>添加节点</button></div>
      <div ref={menu} popover="auto" className="menu">{(Object.keys(titles) as Choice[]).map(k=>
        <button key={k} onClick={()=>void perform(()=>create(k))}>{titles[k]}</button>)}</div>
    </header>
    <dialog ref={saveDialog} className="inspector" aria-label={creating?'新建项目':'保存项目'}>
      <form onSubmit={e=>{e.preventDefault();void submitProject()}}>
        <div className="dialog-head"><h2>{creating?'新建项目':'保存项目'}</h2></div>
        <fieldset disabled={saving}><label>项目名称<input value={projectName} autoFocus required onChange={e=>setProjectName(e.target.value)}/></label></fieldset>
        {saveError && <p role="alert">{saveError}</p>}
        <footer><button type="button" onClick={()=>saveDialog.current?.close()}>取消</button>
          <button className="primary" disabled={saving || !projectName.trim()}>{creating?'创建':saving?'正在保存':'保存'}</button></footer>
      </form>
    </dialog>
    <div className="surface" ref={surface} {...imageImport}>
    {graph && <ProjectFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes}
      fitViewOptions={{maxZoom:1,padding:0.2}} minZoom={0.15} maxZoom={2}
      deleteKeyCode={null} edgesReconnectable={false} multiSelectionKeyCode={null}
      onNodesChange={onNodesChange}
      onNodeDragStop={(_e,n)=>void perform(()=>savePosition(n.id,n.position))}
      onNodeClick={()=>{setEdgeId('');setFrameChoice(null)}}
      onNodeDoubleClick={(_e,n)=>setOpened(n.id)}
      onEdgeClick={(_e,e)=>{setEdgeId(e.id);setFrameChoice(null)}} onPaneClick={()=>{setEdgeId('');setFrameChoice(null)}}
      isValidConnection={c=>availablePorts(graph,{...c,sourceHandle:c.sourceHandle??null,targetHandle:c.targetHandle??null}).length>0}
      onConnectStart={()=>setFrameChoice(null)}
      onConnect={c=>{
        const ports = availablePorts(graph,c)
        if (ports.length===1) connect(c,ports[0])
        else if (ports.length>1) setFrameChoice(c)
      }} proOptions={{hideAttribution:true}}>
      {frameChoice && <NodeToolbar nodeId={frameChoice.target} position={Position.Left} isVisible offset={18}>
        <div className="frame-choice">{availablePorts(graph,frameChoice).map(port=>
          <button key={port} onClick={()=>connect(frameChoice,port)}>{port==='start_frame'?'首帧':'尾帧'}</button>)}</div>
      </NodeToolbar>}
      <Background gap={18} size={0.75} color="#becdce"/><Zoom/>
      {activeEdge && edgeTarget && !locked(edgeTarget) && <Panel position="bottom-left"><button className="panel-action" onClick={()=>void perform(async()=>{
        await api(path+'/edges/'+edgeId,'DELETE');setEdgeId('');await refresh()
      })}>删除连线</button></Panel>}
    </ProjectFlow>}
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
  const choose = useCallback((id:string) => {
    setPid(id)
    localStorage.setItem('needleeye.project',id)
  },[])
  const start = useCallback(async () => {
    try {
      setError('')
      const list=await api<Project[]>('/api/projects')
      if (!list.length) list.push(await api<Project>('/api/projects','POST',{name:'未命名项目'}))
      setProjects(list)
      choose(list.find(p=>p.id===localStorage.getItem('needleeye.project'))?.id ?? list[0].id)
    } catch(e) {setError(String(e))}
  },[choose])
  useEffect(()=>{void start()},[start])
  const project=projects.find(p=>p.id===pid)
  if (error) return <div role="alert" className="notice">{error}<button onClick={()=>void start()}>重试</button></div>
  return project ? <ReactFlowProvider key={pid}><Editor project={project} projects={projects} select={choose}
    onCreated={p=>{setProjects(prev=>[...prev,p]);choose(p.id)}}
    onSaved={updated=>setProjects(prev=>prev.map(p=>p.id===updated.id?updated:p))}/></ReactFlowProvider> :
    <p className="loading">正在打开画布…</p>
}
