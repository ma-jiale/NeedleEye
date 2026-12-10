import type {Asset, Shot} from '../api'

export function readRef2VAFields(form: HTMLFormElement) {
  const fields = new FormData(form)
  return {
    aspect_ratio: fields.get('aspect_ratio'),
    short_edge: Number(fields.get('short_edge')),
    steps: Number(fields.get('steps')),
    quality: fields.get('quality'),
    reference_resize_mode: fields.get('reference_resize_mode'),
    seed: String(fields.get('seed') || '').trim() || null,
    flow_shift: Number(fields.get('flow_shift')),
    audio_flow_shift: Number(fields.get('audio_flow_shift')),
    imgvid_cond_noise_aug_for_inference: Number(fields.get('imgvid_cond_noise_aug_for_inference')),
  }
}

export function Ref2VAFields({params, references}: {params: Shot['params_json']; references: Asset[]}) {
  const value = (key:string, fallback:string|number) => String(params[key] ?? fallback)
  return <section className="ref2va-settings">
    <p>参考图 {references.length}/9 · 按连线顺序在提示词中使用 &lt;Picture 1&gt; 等编号。</p>
    {references.length>0 && <ol className="reference-strip">{references.map((asset,i)=>
      <li key={asset.id}><img src={asset.thumb_path} alt="" /><span>Picture {i+1}</span></li>)}</ol>}
    <div className="fields">
      <label>画幅<select name="aspect_ratio" defaultValue={value('aspect_ratio','16:9')}>
        {['auto','21:9','16:9','4:3','1:1','3:4','9:16'].map(r=><option key={r} value={r}>{r==='auto'?'自动（16:9）':r}</option>)}
      </select></label>
      <label>短边（像素）<input name="short_edge" type="number" min="1" step="1" required list="ref2va-sizes" defaultValue={value('short_edge',480)}/>
        <datalist id="ref2va-sizes"><option value="480">快速测试</option><option value="768">模型推荐</option></datalist>
      </label>
    </div>
    <div className="fields">
      <label>推理步数<input name="steps" type="number" min="1" step="1" required defaultValue={value('steps',8)}/></label>
      <label>采样质量<select name="quality" defaultValue={value('quality','lossless')}>
        <option value="exact">exact · 精确</option><option value="lossless">lossless · 默认</option>
        <option value="high">high · 加速</option></select></label>
    </div>
    <details><summary>高级采样设置</summary>
      <label>随机种子<input name="seed" inputMode="numeric" pattern="[0-9]+" placeholder="留空随机"
        defaultValue={value('seed','')}/></label>
      <label>参考图缩放<select name="reference_resize_mode" defaultValue={value('reference_resize_mode','match')}>
        <option value="match">match · 匹配输出面积，仅缩小</option>
        <option value="max">max · 短边上限 2048</option>
        <option value="diffusers">diffusers · 短边缩放至 2048</option>
      </select></label>
      <div className="fields">
        <label>视频流偏移<input name="flow_shift" type="number" step="any" required defaultValue={value('flow_shift',12)}/></label>
        <label>音频流偏移<input name="audio_flow_shift" type="number" step="any" required defaultValue={value('audio_flow_shift',3)}/></label>
      </div>
      <label>图像条件噪声<input name="imgvid_cond_noise_aug_for_inference" type="number" min="0" max="1" step="any" required
        defaultValue={value('imgvid_cond_noise_aug_for_inference',0.999)}/></label>
    </details>
    <small>输出 24 fps · 单个带音轨的 MP4</small>
  </section>
}
