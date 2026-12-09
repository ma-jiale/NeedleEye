import {memo} from 'react'
import {Handle, Position, type Node, type NodeProps} from '@xyflow/react'
import {choiceFor,locked,type Asset,type Shot} from '../../api'
import {NodeLabel} from './NodeLabel'

export type ShotNode = Node<{shot:Shot;asset?:Asset;renameNode:(id:string,name:string)=>Promise<void>},Shot['node_type']>
export const ShotCard = memo(function ShotCard({data}:NodeProps<ShotNode>) {
  const {shot,asset} = data
  const video = shot.node_type==='gen_video'
  const choice = choiceFor(shot)
  const acceptsImage = choice==='gen_video' || choice==='gen_image'
  return <article className="shot">
    {asset && <img className="thumb" src={asset.thumb_path} alt="" draggable={false}/>}
    <NodeLabel shot={shot} rename={data.renameNode}/>
    <Handle id="input" type="target" position={Position.Left} aria-label="输入"
      isConnectable={acceptsImage && !locked(shot)}/>
    <Handle id={video?'last_frame':'image'} type="source" position={Position.Right} aria-label="输出"
      isConnectable={shot.status==='SUCCEEDED' && !!asset && (!video || !!asset.last_frame_path)}/>
  </article>
})
export const nodeTypes = {source_image:ShotCard,gen_image:ShotCard,gen_video:ShotCard}
