<script setup lang="ts">
import { ref, computed, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { api, loadAudio, tokenFor } from './api'
import { useRoute } from 'vue-router'

type Sample = 'case' | 'demo_signal' | 'demo_background'
type Mode = 'auto' | 'auto_fusion' | 'auto_snr_model' | 'auto_track_group' | 'auto_track_35' | 'auto_track_pair' | 'auto_weak90'
const props=defineProps<{code:string}>(), route=useRoute(), token=tokenFor(props.code), base='/rooms/'+props.code
const tasks=ref<any[]>([]), selected=ref<any>(null), original=ref(''), processed=ref(''), error=ref(''), notice=ref('')
const speech=ref(''), speechTask=ref<any>(null)
const sample=ref<Sample>('demo_signal'), caseInfo=ref<any>(null), loadingAudio=ref(false), locating=ref(false)
const start=ref(0), end=ref(8), method=ref('mix'), note=ref(''), time=ref(0), viewChannel=ref<'left'|'right'>('right')
const showReference=ref(true), showTracks=ref(true), selectedCandidate=ref(-1)
const player=ref<HTMLAudioElement|null>(null), wave=ref<HTMLCanvasElement|null>(null), heat=ref<HTMLCanvasElement|null>(null), spectrum=ref<HTMLCanvasElement|null>(null)
const sourceLabels:Record<Sample,string>={case:'案件录音',demo_signal:'弱扫频演示',demo_background:'配对背景'}
const names:Record<string,string>={auto:'自动定位',auto_fusion:'融合定位',auto_snr_model:'轻量模型',auto_track_group:'轨迹分组',auto_track_35:'35 Hz 候选',auto_track_pair:'双峰细化',auto_weak90:'弱扫频增强',mix:'混合声道',left:'左声道',right:'右声道',difference:'声道差分'}
let dragOrigin:number|null=null, draggingRange=false, timer:number, objectUrl='', audioData:Float32Array[]|null=null, loadSequence=0
const truth=computed(()=>caseInfo.value?.truth)
const demo=computed(()=>sample.value!=='case')
const showTruth=computed(()=>sample.value==='demo_signal' && !!truth.value)
const visibleTasks=computed(()=>tasks.value.filter(t=>(t.params.sample||'case')===sample.value))
const baselineTask=computed(()=>visibleTasks.value.find(t=>t.params.method==='auto_track_group'))
const enhancedTask=computed(()=>visibleTasks.value.find(t=>t.params.method==='auto_weak90'))
const comparisonTasks=computed(()=>[{label:'原轨迹方案',task:baselineTask.value},{label:'弱扫频增强',task:enhancedTask.value}])
const hasTracks=computed(()=>(selected.value?.result?.locator?.candidates||[]).some((c:any)=>c.track?.times?.length))
const bands=computed(()=>{
 if(!demo.value || !truth.value)return {min:0,max:5000}
 const a=Number(truth.value.frequency_start_hz),b=Number(truth.value.frequency_end_hz)
 return {min:Math.max(0,Math.floor((Math.min(a,b)-400)/250)*250),max:Math.min(5000,Math.ceil((Math.max(a,b)+400)/250)*250)}
})
function statusLabel(t:any){if(!t)return '未运行';if(t.status==='succeeded'){
 if(sample.value==='demo_signal')return t.result?.demo_assessment ? (t.result.demo_assessment.matched?'检出目标':'未检出目标') : '无对照数据'
 return `${t.result?.locator?.candidates?.length ?? 0} 条提醒`
 }return ({pending:'等待中',running:'分析中',failed:'失败'} as Record<string,string>)[t.status]||t.status}
async function setSource(next:Sample,clear=true){
 const seq=++loadSequence;loadingAudio.value=true
 try{
  const url=await loadAudio(props.code,'L1',next), bytes=await (await fetch(url)).arrayBuffer(), ac=new AudioContext()
  const decoded=await ac.decodeAudioData(bytes);const channels=[new Float32Array(decoded.getChannelData(0)),new Float32Array(decoded.getChannelData(Math.min(1,decoded.numberOfChannels-1)))];await ac.close()
  if(seq!==loadSequence){URL.revokeObjectURL(url);return}
  if(objectUrl)URL.revokeObjectURL(objectUrl);objectUrl=url;original.value=url;audioData=channels;sample.value=next
  if(clear){selected.value=null;selectedCandidate.value=-1;start.value=0;end.value=8;time.value=0;notice.value=''}
  viewChannel.value=next==='case'?'left':'right';await nextTick();drawWave();drawHeat()
 }catch(e:any){error.value=e.message||'录音读取失败'}finally{if(seq===loadSequence)loadingAudio.value=false}
}
async function changeSource(next:Sample){
 if(next===sample.value)return
 await setSource(next)
 if(sample.value!==next)return
 const preferred=visibleTasks.value.find(t=>t.params.method==='auto_weak90'&&t.status==='succeeded')||visibleTasks.value[0]
 if(preferred)await choose(preferred)
}
async function refresh(){try{
 const all=await api(base+'/analysis',{token});tasks.value=all.filter((t:any)=>t.task_type!=='asr');speechTask.value=all.find((t:any)=>t.task_type==='asr')||null
 if(selected.value){const t=tasks.value.find(t=>t.id===selected.value.id);if(t){const old=selected.value.status;selected.value=t;if(old!=='succeeded'&&t.status==='succeeded'){notice.value='分析完成';await choose(t)}}}
 }catch(e:any){error.value=e.message}}
async function choose(t:any){
 const source=(t.params.sample||'case') as Sample
 if(source!==sample.value){await setSource(source,false);if(source!==sample.value)return}
 selected.value=t;selectedCandidate.value=-1;note.value=t.note||''
 if(t.params.method==='left'||t.params.method==='right')viewChannel.value=t.params.method
 if(processed.value)URL.revokeObjectURL(processed.value);processed.value=''
 if(t.status==='succeeded'){
  const r=await fetch('/api'+base+'/analysis/'+t.id+'/audio',{headers:{Authorization:'Bearer '+token}})
  if(r.ok)processed.value=URL.createObjectURL(await r.blob());await nextTick();drawWave();drawHeat()
 }
}
function drawWave(){
 const c=wave.value;if(!c||!audioData)return;const x=audioData[viewChannel.value==='left'?0:1],ctx=c.getContext('2d')!,w=c.width,h=c.height
 ctx.clearRect(0,0,w,h);ctx.fillStyle='#101b1b';ctx.fillRect(0,0,w,h);ctx.fillStyle='#c5a46d26';ctx.fillRect(start.value/8*w,0,(end.value-start.value)/8*w,h)
 ctx.strokeStyle='#7da9a2';ctx.lineWidth=1;ctx.beginPath();const step=Math.max(1,Math.floor(x.length/w));for(let i=0;i<w;i++){let peak=0;for(let j=0;j<step;j++)peak=Math.max(peak,Math.abs(x[i*step+j]||0));ctx.moveTo(i,h/2-peak*h*.45);ctx.lineTo(i,h/2+peak*h*.45)}ctx.stroke()
 ctx.strokeStyle='#dec18d';ctx.beginPath();ctx.moveTo(time.value/8*w,0);ctx.lineTo(time.value/8*w,h);ctx.stroke()
}
function drawHeat(){
 const c=heat.value,result=selected.value?.result;if(!c||!result)return
 const mat:number[][]=result.channel_heatmaps?.[viewChannel.value]||result.heatmap;if(!mat?.length)return
 const freq:number[]=result.frequencies||[],ctx=c.getContext('2d')!,w=c.width,h=c.height,band=bands.value,span=Math.max(1,band.max-band.min)
 const indices=mat.map((_,i)=>i).filter(i=>freq[i]>=band.min&&freq[i]<=band.max)
 const visible=indices.length?indices:mat.map((_,i)=>i), max=Math.max(...visible.flatMap(i=>mat[i]),.00001)
 ctx.clearRect(0,0,w,h);ctx.fillStyle='#0c1517';ctx.fillRect(0,0,w,h)
 const binHeight=h/Math.max(1,visible.length)
 visible.forEach((rowIndex,y)=>mat[rowIndex].forEach((v,x)=>{const q=Math.min(1,Math.log1p(v/max*80)/Math.log(81));ctx.fillStyle=`rgb(${Math.floor(q*202)},${Math.floor(q*144+12)},${Math.floor(q*75+18)})`;const center=Number.isFinite(freq[rowIndex])?h-(freq[rowIndex]-band.min)/span*h:h-(y+.5)*binHeight;ctx.fillRect(x*w/mat[rowIndex].length,center-binHeight/2,Math.ceil(w/mat[rowIndex].length),Math.ceil(binHeight)+1)}))
 const tStart=Number(selected.value.params.start),tEnd=Number(selected.value.params.end), tSpan=Math.max(.01,tEnd-tStart)
 const px=(t:number)=>(t-tStart)/tSpan*w, py=(f:number)=>h-(f-band.min)/span*h
 ctx.save();ctx.beginPath();ctx.rect(0,0,w,h);ctx.clip()
 if(showReference.value && showTruth.value && truth.value.channel===viewChannel.value){ctx.strokeStyle='#e9b969';ctx.lineWidth=7;ctx.setLineDash([10,7]);ctx.beginPath();ctx.moveTo(px(truth.value.start),py(truth.value.frequency_start_hz));ctx.lineTo(px(truth.value.end),py(truth.value.frequency_end_hz));ctx.stroke();ctx.setLineDash([])}
 if(showTracks.value){(result.locator?.candidates||[]).forEach((candidate:any,i:number)=>{
   const tr=candidate.track;if(candidate.channel!==viewChannel.value||!tr?.times?.length||tr.times.length!==tr.frequencies?.length)return
   ctx.strokeStyle=selectedCandidate.value===i?'#99fff0':'#59d4c0';ctx.lineWidth=selectedCandidate.value===i?5:3;ctx.beginPath();tr.times.forEach((t:number,j:number)=>{if(j===0)ctx.moveTo(px(t),py(tr.frequencies[j]));else ctx.lineTo(px(t),py(tr.frequencies[j]))});ctx.stroke()
  })}
 ctx.restore()
 const sc=spectrum.value;if(sc){const g=sc.getContext('2d')!,values=mat.map(row=>row.reduce((a,b)=>a+b,0)/row.length),vmax=Math.max(...values,.00001);g.clearRect(0,0,sc.width,sc.height);g.fillStyle='#6c9695';values.forEach((v,i)=>{const y=Math.log1p(v/vmax*50)/Math.log(51)*sc.height;g.fillRect(i*sc.width/values.length,sc.height-y,Math.max(1,sc.width/values.length-1),y)})}
}
function pointTime(e:PointerEvent){const rect=(e.currentTarget as HTMLElement).getBoundingClientRect();return Math.max(0,Math.min(8,(e.clientX-rect.left)/rect.width*8))}
function rangeDown(e:PointerEvent){dragOrigin=pointTime(e);draggingRange=false;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)}
function rangeMove(e:PointerEvent){if(dragOrigin===null)return;const t=pointTime(e);if(Math.abs(t-dragOrigin)>.08)draggingRange=true;if(draggingRange){start.value=Math.round(Math.min(t,dragOrigin)*4)/4;end.value=Math.round(Math.max(t,dragOrigin)*4)/4;drawWave()}}
function rangeUp(e:PointerEvent){if(dragOrigin!==null&&!draggingRange)seek(e);dragOrigin=null}
function seek(e:MouseEvent){if(!player.value)return;const rect=(e.currentTarget as HTMLElement).getBoundingClientRect();player.value.currentTime=(e.clientX-rect.left)/rect.width*8}
function remember(t:any){if(t.status==='pending'||t.status==='running'){const key='oc-analysis-pending-'+props.code;const ids:number[]=JSON.parse(localStorage.getItem(key)||'[]');if(!ids.includes(t.id))localStorage.setItem(key,JSON.stringify([...ids,t.id]))}}
async function submit(){error.value='';try{const t=await api(base+'/analysis',{method:'POST',token,body:{start:Number(start.value),end:Number(end.value),method:method.value,sample:sample.value}});remember(t);await refresh();await choose(t)}catch(e:any){error.value=e.message}}
async function locateAutomatically(mode:Mode='auto_weak90'){
 if(locating.value)return;locating.value=true;error.value=''
 try{const t=await api(base+'/analysis',{method:'POST',token,body:{start:0,end:8,method:mode,sample:sample.value}});remember(t);await refresh();await choose(t)}catch(e:any){error.value=e.message}finally{locating.value=false}
}
async function runComparison(){
 if(locating.value)return;locating.value=true;error.value=''
 try{for(const mode of ['auto_track_group','auto_weak90']){const t=await api(base+'/analysis',{method:'POST',token,body:{start:0,end:8,method:mode,sample:sample.value}});remember(t);if(mode==='auto_weak90')selected.value=t}await refresh();if(selected.value)await choose(selected.value)}catch(e:any){error.value=e.message}finally{locating.value=false}
}
function inspectCandidate(c:any,i:number){selectedCandidate.value=i;start.value=Math.max(0,Math.floor(c.start*4)/4);end.value=Math.min(8,Math.max(start.value+.25,Math.ceil(c.end*4)/4));method.value=c.channel;viewChannel.value=c.channel;if(player.value)player.value.currentTime=start.value;drawWave();drawHeat();notice.value='已选中候选区间'}
async function save(){try{selected.value=await api(base+'/analysis/'+selected.value.id+'/note',{method:'PUT',token,body:{body:note.value}});notice.value='备注已保存';await refresh()}catch(e:any){error.value=e.message}}
async function publish(){try{selected.value=await api(base+'/analysis/'+selected.value.id+'/publish',{method:'POST',token});notice.value='报告已公开';await refresh()}catch(e:any){error.value=e.message}}
async function retry(){try{await api(base+'/analysis/'+selected.value.id+'/retry',{method:'POST',token});await refresh()}catch(e:any){error.value=e.message}}
async function submitSpeech(){error.value='';try{speechTask.value=await api(base+'/analysis/asr',{method:'POST',token,body:{audio_id:'night-shift-en'}});await refresh()}catch(e:any){error.value=e.message}}
async function saveSpeech(){try{speechTask.value=await api(base+'/analysis/'+speechTask.value.id+'/note',{method:'PUT',token,body:{body:speechTask.value.result.transcription}});notice.value='语音报告已保存';await refresh()}catch(e:any){error.value=e.message}}
async function publishSpeech(){try{speechTask.value=await api(base+'/analysis/'+speechTask.value.id+'/publish',{method:'POST',token});notice.value='语音报告已公开';await refresh()}catch(e:any){error.value=e.message}}
onMounted(async()=>{
 try{caseInfo.value=await api(base+'/analysis-demo',{token});await setSource('demo_signal')}catch(e:any){error.value=e.message||'加载失败'}
 try{const r=await fetch('/api'+base+'/speech-evidence/night-shift-en',{headers:{Authorization:'Bearer '+token}});if(r.ok)speech.value=URL.createObjectURL(await r.blob())}catch{}
 await refresh();const t=tasks.value.find(x=>x.id===Number(route.query.task))||visibleTasks.value.find(x=>x.params.method==='auto_weak90'&&x.status==='succeeded')||visibleTasks.value[0];if(t)await choose(t)
 timer=window.setInterval(refresh,4000)
})
onBeforeUnmount(()=>{loadSequence++;clearInterval(timer);if(objectUrl)URL.revokeObjectURL(objectUrl);if(processed.value)URL.revokeObjectURL(processed.value);if(speech.value)URL.revokeObjectURL(speech.value)})
</script>

<template>
<main class="lab demo-lab">
 <div class="lab-head"><div><span class="micro gold">CASE 001 / FORENSICS LAB</span><h1>证据分析实验室</h1><p>双声道定位与分析</p></div><nav><router-link :to="`/room/${code}/private`">返回私人调查室</router-link><router-link :to="`/room/${code}/board`">公共调查室 ↗</router-link></nav></div>
 <p v-if="error" class="lab-error">{{error}}</p><p v-if="notice" class="lab-notice">{{notice}}</p>
 <section class="lab-panel" style="margin:0 0 1.5rem"><span class="micro gold">VOICE EVIDENCE / 语音识别</span><h2>夜班值守录音</h2><audio v-if="speech" :src="speech" controls></audio><button class="btn primary" :disabled="!speech" @click="submitSpeech">提交语音识别 ↗</button><p v-if="speechTask" class="lab-muted">任务 #{{speechTask.id}} · {{({pending:'等待中',running:'识别中',succeeded:'已完成',failed:'失败'} as Record<string,string>)[speechTask.status]}}</p><p v-if="speechTask?.error" class="lab-error">{{speechTask.error}}</p><template v-if="speechTask?.result"><p>{{speechTask.result.transcription}}</p><button class="btn ghost" :disabled="speechTask.public" @click="saveSpeech">保存报告</button><button class="btn primary" :disabled="speechTask.public" @click="publishSpeech">{{speechTask.public?'已公开':'公开报告'}}</button></template></section>
 <div class="lab-grid">
  <aside class="lab-panel"><span class="micro">SOURCE / 录音</span><h2>选择录音</h2>
   <div class="source-list"><button v-for="key in (['demo_signal','demo_background','case'] as Sample[])" :key="key" type="button" :class="['source-item',{active:sample===key}]" :disabled="loadingAudio" @click="changeSource(key)"><span>{{sourceLabels[key]}}</span><small>{{key==='case'?'案件音频':key==='demo_signal'?'环境录音 + 合成扫频':'同一背景 · 无注入'}}</small></button></div>
   <a v-if="demo && caseInfo" class="source-credit" :href="caseInfo.source_url" target="_blank" rel="noopener noreferrer">ISD · Mitchell 等 · CC BY 4.0 ↗</a>
   <div class="lab-divider"></div><span class="micro">ANALYSIS / 历史</span><h2>分析记录</h2><p v-if="!visibleTasks.length" class="lab-muted">暂无记录</p>
   <button v-for="t in visibleTasks" :key="t.id" class="lab-task" :class="{active:selected?.id===t.id}" @click="choose(t)"><span>报告 #{{t.id}}<small>{{names[t.params.method]||t.params.method}}</small></span><i>{{({pending:'等待',running:'分析中',succeeded:'完成',failed:'失败'} as Record<string,string>)[t.status]||t.status}}</i></button>
  </aside>
  <section class="lab-main"><div class="lab-title"><div><span class="micro">AUDIO / {{demo?'DEMO':'L1'}}</span><h2>{{sourceLabels[sample]}}</h2></div><span class="lab-muted">STEREO · 22,050 Hz</span></div>
   <div v-if="demo" class="demo-banner"><div><span class="demo-badge">精选开发案例 · 非独立盲测</span><template v-if="showTruth"><strong>已知目标：{{truth.channel==='left'?'左':'右'}}声道 · {{Number(truth.start).toFixed(2)}}—{{Number(truth.end).toFixed(2)}} 秒</strong><small>{{Math.round(truth.frequency_start_hz)}} → {{Math.round(truth.frequency_end_hz)}} Hz · {{Math.round(truth.snr_db)}} dB</small></template><template v-else-if="sample==='demo_background'"><strong>配对背景 · 无注入信号</strong><small>与演示样本使用相同缩放</small></template><template v-else><strong>正在读取演示样本</strong></template></div><button class="btn primary" :disabled="!original||loadingAudio||locating" @click="runComparison">{{locating?'正在提交…':'运行方案对照 ↗'}}</button></div>
   <div v-if="demo" class="comparison-row"><button v-for="item in comparisonTasks" :key="item.label" class="comparison-card" :class="{active:item.task && selected?.id===item.task.id}" :disabled="!item.task" @click="item.task && choose(item.task)"><span>{{item.label}}</span><strong :class="{'hit':item.task?.result?.demo_assessment?.matched}">{{statusLabel(item.task)}}</strong><small v-if="item.task?.duration_seconds!=null">{{Number(item.task.duration_seconds).toFixed(1)}} 秒</small></button></div>
   <div class="instrument"><div class="instrument-head"><span>原始录音 / 波形 · {{viewChannel==='left'?'左':'右'}}声道</span><span>{{time.toFixed(2)}} / 08.00 S</span></div><canvas ref="wave" width="1000" height="135" @pointerdown="rangeDown" @pointermove="rangeMove" @pointerup="rangeUp" @pointercancel="dragOrigin=null" title="拖动选择区间，点击定位"></canvas><div class="lab-ticks"><span>00:00</span><span>00:02</span><span>00:04</span><span>00:06</span><span>00:08</span></div><audio v-if="original" ref="player" :src="original" controls @timeupdate="time=player?.currentTime||0;drawWave()"></audio></div>
   <div class="instrument result"><div class="instrument-head"><span>时频图 / 分析结果</span><span>{{selected?.result?`${bands.min} — ${bands.max} Hz`:'等待分析'}}</span></div>
    <template v-if="selected?.result"><div class="plot-toolbar"><div v-if="selected.result.channel_heatmaps" class="channel-switch"><button :class="{active:viewChannel==='left'}" @click="viewChannel='left';drawWave();drawHeat()">左声道</button><button :class="{active:viewChannel==='right'}" @click="viewChannel='right';drawWave();drawHeat()">右声道</button></div><span v-else class="lab-muted">{{selected.params.method==='left'?'左声道':selected.params.method==='right'?'右声道':selected.params.method==='difference'?'声道差分':'混合声道'}}</span><div class="plot-legend"><label v-if="showTruth"><input v-model="showReference" type="checkbox" @change="drawHeat"> <i class="legend-ref"></i>已知轨迹</label><label v-if="hasTracks"><input v-model="showTracks" type="checkbox" @change="drawHeat"> <i class="legend-detected"></i>算法轨迹</label></div></div>
     <canvas ref="heat" width="1000" height="280" aria-label="双声道时频图和轨迹"></canvas><div class="lab-ticks"><span>{{selected.params.start}} 秒</span><span>{{selected.params.end}} 秒</span></div><div class="instrument-head"><span>频率分布 / 平均幅度</span><span>0 — 5,000 Hz</span></div><canvas ref="spectrum" width="1000" height="65" aria-label="频率分布图"></canvas><div class="lab-comparison"><label>原始录音<audio v-if="original" controls :src="original"></audio></label><label>分析选段<audio v-if="processed" controls :src="processed"></audio></label></div>
    </template><div v-else class="lab-empty">运行分析后显示时频图</div>
   </div>
  </section>
  <aside class="lab-panel lab-controls"><span class="micro">CONTROL / 分析</span><h2>分析控制</h2><label>起始时间 <b>{{Number(start).toFixed(2)}} s</b><input v-model.number="start" type="range" min="0" max="7.75" step="0.25" @input="drawWave"></label><label>结束时间 <b>{{Number(end).toFixed(2)}} s</b><input v-model.number="end" type="range" min="0.25" max="8" step="0.25" @input="drawWave"></label><label>分析方式<select v-model="method"><option value="mix">混合声道</option><option value="left">左声道</option><option value="right">右声道</option><option value="difference">声道差分</option></select></label><button class="btn primary full" :disabled="!original||loadingAudio||end-start<.25" @click="submit">分析选中区间 ↗</button>
   <div class="lab-divider"></div><span class="micro">AUTO LOCATE / 自动定位</span><button class="btn primary full" :disabled="!original||loadingAudio||locating" @click="locateAutomatically('auto_weak90')">弱扫频增强定位 ↗</button>
   <template v-if="selected?.result?.locator"><div class="candidates-heading"><span>定位候选</span><b>{{selected.result.locator.candidates.length}}</b></div><p v-if="!selected.result.locator.candidates.length" class="lab-muted">未发现候选</p><div v-for="(c,i) in selected.result.locator.candidates" :key="i" class="candidate-card" :class="{active:selectedCandidate===i}"><button class="btn ghost full" @click="inspectCandidate(c,i)"><strong>候选 {{i+1}}</strong><span>{{c.start.toFixed(2)}}–{{c.end.toFixed(2)}} 秒 · {{c.channel==='left'?'左':'右'}}声道</span><span>{{c.frequency_hz}} Hz</span></button><small class="candidate-detail">{{c.guard_preserved?'基础轨迹':'候选轨迹'}}<template v-if="c.member_count"> · 同组 {{c.member_count}} 条</template></small></div></template>
   <div class="lab-divider"></div><span class="micro">REPORT / 报告</span><template v-if="selected"><h2>报告 #{{selected.id}}</h2><p class="lab-muted">{{({pending:'等待中',running:'分析中',succeeded:'已完成',failed:'失败'} as Record<string,string>)[selected.status]}} <span v-if="selected.duration_seconds!=null">· {{Number(selected.duration_seconds).toFixed(2)}} 秒</span></p><p v-if="selected.error" class="lab-error">{{selected.error}}</p><button v-if="selected.status==='failed'" class="btn ghost full" @click="retry">重试任务</button><template v-if="selected.result"><label>调查备注<textarea v-model="note" :disabled="selected.public" placeholder="记录观察"></textarea></label><button class="btn ghost full" :disabled="selected.public" @click="save">保存备注</button><button v-if="(selected.params.sample||'case')==='case'" class="btn primary full" :disabled="selected.public" @click="publish">{{selected.public?'已公开':'公开报告'}}</button></template></template><p v-else class="lab-muted">选择一条报告</p>
  </aside>
 </div>
</main>
</template>
