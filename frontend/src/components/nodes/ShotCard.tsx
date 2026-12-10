import {memo} from 'react'
import {Handle, Position, type Node, type NodeProps} from '@xyflow/react'
import {choiceFor,titles,statuses,locked,type Asset,type Shot} from '../../api'

export type ShotNode = Node<{shot:Shot;asset?:Asset},Shot['node_type']>
export const ShotCard = memo(function ShotCard({data}:NodeProps<ShotNode>) {
  const {shot,asset} = data
  const video = shot.node_type==='gen_video'
  const choice = choiceFor(shot)
  const inputs = choice==='gen_video' ? [['start_frame','首帧'],['end_frame','尾帧']] :
    (shot.node_type==='gen_image' || choice==='ref2va') ? [['ref_image','参考图']] : []
  return <article className="shot">
    <header><strong>{titles[choice]}</strong><small>{statuses[shot.status]}</small></header>
    {asset && <img className="thumb" src={asset.thumb_path} alt="素材缩略图" draggable={false}/>}
    {!asset && <p>{shot.node_type==='source_image'?'点击上传图片':shot.prompt || '点击编辑参数'}</p>}
    <div className="ports">
      {inputs.map(([id,label])=><div className="input-port" key={id}>
        <Handle id={id} type="target" position={Position.Left} isConnectable={!locked(shot)}/>{label}
      </div>)}
      <div className="output-port">{video?'末帧':'图片'}<Handle id={video?'last_frame':'image'} type="source" position={Position.Right} isConnectable={shot.status==='SUCCEEDED' && !!asset && (!video || !!asset.last_frame_path)}/></div>
    </div>
  </article>
})
export const nodeTypes = {source_image:ShotCard,gen_image:ShotCard,gen_video:ShotCard}
