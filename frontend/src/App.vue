<script setup lang="ts">
import {ref,computed,watch,onMounted,onBeforeUnmount,nextTick} from 'vue'
import {useRoute,useRouter,onBeforeRouteLeave,onBeforeRouteUpdate} from 'vue-router'
import {Radio,Lock,Users,ArrowUpRight,ArrowLeft,Copy,Headphones,FileText,Mic2,Newspaper,Image,Link2,Send,Plus,Minus,RefreshCw,X,Volume2,Check,ChevronRight,Eye,Pin,Move,Trash2,NotebookPen,Menu} from 'lucide-vue-next'
import {api,tokenFor,loadAudio,loadImage} from './api'
import ForensicsLab from './ForensicsLab.vue'

const route=useRoute(), router=useRouter()
const page=computed(()=> route.path==='/'?'home':route.path==='/case'?'case':String(route.params.page||'room'))
const code=computed(()=>String(route.params.code||'').toUpperCase())
const sessionVersion=ref(0)
const token=computed(()=>{sessionVersion.value;return tokenFor(code.value)})
const room=ref<any>(null), clues=ref<any[]>([]), board=ref<any>({cards:[],links:[],messages:[],required:{}}), result=ref<any>(null)
const modal=ref(''), name=ref(''), invite=ref(''), selectedRole=ref(''), selectedClue=ref<any>(null), note=ref(''), noteSaved=ref(true)
const lastRoom=ref(localStorage.getItem('oc-last-room')||'')
const status=ref(''), error=ref(''), busy=ref(false), connected=ref(true), message=ref(''), audioUrl=ref(''), imageUrl=ref(''), copied=ref(false)
const questions=ref<any[]>([]), answers=ref<Record<string,any>>({}), score=ref<any>(null), zoom=ref(1), linkA=ref(''), linkB=ref(''), relation=ref('contradict'), reason=ref('')
const completedAnalysis=ref<number|null>(null)
const activeMobile=ref('clues'), boardEl=ref<HTMLElement|null>(null)
let timer:any=null, dragging=false, dragged=false
const roleNames:any={listener:'听众',staff:'电台员工',reporter:'记者'}
const roleIntro:any={listener:'你在深夜听见了最后一段广播。',staff:'你知道播出背后的每一道程序。',reporter:'你追寻一桩被时间掩埋的旧事。'}
const roleEN:any={listener:'THE LISTENER',staff:'THE ENGINEER',reporter:'THE JOURNALIST'}
const clueIcons:any={audio:Headphones,notice:FileText,letter:NotebookPen,log:FileText,photo:Image,archive:FileText,newspaper:Newspaper}
const requiredCount=computed(()=>Object.values(board.value.required||{}).filter(Boolean).length)
const boardCards=computed(()=>board.value.cards||[])
const busyAction=async(fn:()=>Promise<any>)=>{error.value='';busy.value=true;try{await fn()}catch(e:any){error.value=e.message||'操作失败，请重试'}finally{busy.value=false}}
function notice(text:string){status.value=text;window.setTimeout(()=>{if(status.value===text)status.value=''},3500)}
function navigate(path:string){router.push(path)}
function confirmUnsaved(){return page.value!=='private'||noteSaved.value||window.confirm('你的私人笔记尚未保存，确定离开吗？')}
async function logout(){
 const roomCode=code.value
 if(!roomCode||!window.confirm('退出后本浏览器将清除该房间的身份凭证，无法恢复当前身份；房间和角色仍会保留。确定退出吗？'))return
 const failure=await router.push('/')
 if(failure)return
 localStorage.removeItem('oc-token-'+roomCode)
 localStorage.removeItem('oc-analysis-pending-'+roomCode)
 if(localStorage.getItem('oc-last-room')===roomCode){localStorage.removeItem('oc-last-room');lastRoom.value=''}
 sessionVersion.value++;room.value=null;clues.value=[];selectedClue.value=null;note.value='';completedAnalysis.value=null
 board.value={cards:[],links:[],messages:[],required:{}};result.value=null;modal.value='';error.value=''
 if(audioUrl.value){URL.revokeObjectURL(audioUrl.value);audioUrl.value=''}
 if(imageUrl.value){URL.revokeObjectURL(imageUrl.value);imageUrl.value=''}
 notice('已退出当前房间')
}
onBeforeRouteLeave(()=>confirmUnsaved())
onBeforeRouteUpdate(()=>confirmUnsaved())
function roomPath(p=''){return '/room/'+code.value+(p?'/'+p:'')}
function roleName(r:string){return roleNames[r]||'待选择'}
function when(s:string){if(!s)return '';const d=new Date(s);return isNaN(d.getTime())?s:d.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'})}
async function refreshRoom(){if(!code.value||!token.value){room.value=null;return} try{room.value=await api('/rooms/'+code.value,{token:token.value});connected.value=true}catch(e:any){connected.value=false;if(!room.value)error.value=e.message}}
async function refreshBoard(){if(!token.value||!room.value?.me?.role)return;try{const data=await api('/rooms/'+code.value+'/board',{token:token.value}); if(!dragging)board.value=data;connected.value=true}catch{connected.value=false}}
async function refreshAnalysisAlerts(){
 if(!room.value?.me?.role||!code.value||!token.value)return
 const key='oc-analysis-pending-'+code.value
 try{
  const ids:number[]=JSON.parse(localStorage.getItem(key)||'[]');if(!ids.length)return
  const updates=await api('/rooms/'+code.value+'/analysis-updates',{token:token.value})
  const done=updates.filter((x:any)=>ids.includes(x.id)&&(x.status==='succeeded'||x.status==='failed'))
  if(done.length){localStorage.setItem(key,JSON.stringify(ids.filter(id=>!done.some((x:any)=>x.id===id))));completedAnalysis.value=done[0].id;notice(done[0].status==='succeeded'?'证据分析已完成，可返回实验室查看':'证据分析未完成，请返回实验室查看')}
 }catch{}
}
async function refreshClues(){clues.value=await api('/rooms/'+code.value+'/clues',{token:token.value}); if(selectedClue.value){let c=clues.value.find(x=>x.id===selectedClue.value.id);if(c)selectedClue.value=c}}
async function loadPage(){
 error.value='';selectedClue.value=null
 if(!code.value){room.value=null;return}
 if(!token.value){room.value=null;return}
 await refreshRoom()
 if(!room.value)return
 try{
  if(page.value==='private'&&room.value.me.role){await refreshClues();selectedClue.value=clues.value[0]||null;note.value=(await api('/rooms/'+code.value+'/notes',{token:token.value})).body;noteSaved.value=true}
  if(page.value==='board'||page.value==='deduction'){await refreshBoard();if(page.value==='deduction'){const q=await api('/rooms/'+code.value+'/questions',{token:token.value});questions.value=q.questions; if(!q.unlocked)notice('请先汇集三个角色的关键线索')}}
  if(page.value==='result')result.value=await api('/rooms/'+code.value+'/result',{token:token.value})
 }catch(e:any){error.value=e.message}
}
watch(()=>route.fullPath,loadPage,{immediate:true})
async function createRoom(){await busyAction(async()=>{if(!name.value.trim())throw new Error('请先填写昵称');let r=await api('/rooms',{method:'POST',body:{name:name.value.trim()}});localStorage.setItem('oc-token-'+r.code,r.token);localStorage.setItem('oc-last-room',r.code);lastRoom.value=r.code;sessionVersion.value++;modal.value='';await router.push('/room/'+r.code);notice('调查房间已创建')})}
async function joinRoom(){await busyAction(async()=>{if(!name.value.trim()||!invite.value.trim())throw new Error('请输入昵称和房间码');let r=await api('/rooms/join',{method:'POST',body:{name:name.value.trim(),code:invite.value.trim().toUpperCase()}});localStorage.setItem('oc-token-'+r.code,r.token);localStorage.setItem('oc-last-room',r.code);lastRoom.value=r.code;sessionVersion.value++;modal.value='';await router.push('/room/'+r.code);await loadPage();notice('已加入调查')})}
async function joinFromLink(){invite.value=code.value;await joinRoom()}
async function chooseRole(){if(!selectedRole.value)return;await busyAction(async()=>{await api('/rooms/'+code.value+'/role',{method:'POST',token:token.value,body:{role:selectedRole.value}});modal.value='';await refreshRoom();navigate(roomPath('private'))})}
async function copyInvite(){try{await navigator.clipboard.writeText(location.origin+'/room/'+code.value);copied.value=true;setTimeout(()=>copied.value=false,2500)}catch{notice('请复制地址栏中的房间链接')}}
async function selectClue(c:any){selectedClue.value=c;if(audioUrl.value){URL.revokeObjectURL(audioUrl.value);audioUrl.value=''}if(imageUrl.value){URL.revokeObjectURL(imageUrl.value);imageUrl.value=''}if(c.type==='audio'){try{audioUrl.value=await loadAudio(code.value,c.id)}catch(e:any){error.value=e.message}}if(c.type==='photo'){try{imageUrl.value=await loadImage(code.value,c.id)}catch(e:any){error.value=e.message}}}
watch(()=>selectedClue.value?.id,async(id)=>{if(id&&selectedClue.value?.type==='audio'&&!audioUrl.value){try{audioUrl.value=await loadAudio(code.value,id)}catch{}}})
async function saveNote(){await busyAction(async()=>{await api('/rooms/'+code.value+'/notes',{method:'PUT',token:token.value,body:{body:note.value}});noteSaved.value=true;notice('私人笔记已保存')})}
async function share(){if(!selectedClue.value)return;await busyAction(async()=>{await api('/rooms/'+code.value+'/share',{method:'POST',token:token.value,body:{clue_id:selectedClue.value.id}});modal.value='';await refreshClues();notice('线索已公开，队友可以查看')})}
async function sendMessage(){if(!message.value.trim())return;await busyAction(async()=>{await api('/rooms/'+code.value+'/messages',{method:'POST',token:token.value,body:{body:message.value}});message.value='';await refreshBoard()})}
function startDrag(event:PointerEvent,c:any){
 if(event.button!==0)return
 const target=event.currentTarget as HTMLElement
 target.setPointerCapture(event.pointerId);dragging=true;dragged=false
 const sx=event.clientX,sy=event.clientY,ox=c.x,oy=c.y
 const move=(e:PointerEvent)=>{let dx=(e.clientX-sx)/zoom.value,dy=(e.clientY-sy)/zoom.value;if(Math.abs(dx)+Math.abs(dy)>3)dragged=true;c.x=Math.max(0,Math.min(820,ox+dx));c.y=Math.max(0,Math.min(580,oy+dy))}
 const up=async()=>{target.removeEventListener('pointermove',move);target.removeEventListener('pointerup',up);target.removeEventListener('pointercancel',up);if(dragged){try{await api('/rooms/'+code.value+'/board/'+c.id+'/position',{method:'PUT',token:token.value,body:{x:c.x,y:c.y}})}catch(e:any){error.value=e.message;await refreshBoard()}}dragging=false}
 target.addEventListener('pointermove',move);target.addEventListener('pointerup',up);target.addEventListener('pointercancel',up)
}
async function openBoardClue(c:any){if(dragged){dragged=false;return}selectedClue.value=c;modal.value='evidence';if(c.type==='audio'||c.type==='photo')await selectClue(c)}
async function addLink(){await busyAction(async()=>{await api('/rooms/'+code.value+'/links',{method:'POST',token:token.value,body:{a:linkA.value,b:linkB.value,relation:relation.value,reason:reason.value}});modal.value='';reason.value='';await refreshBoard();notice('证据关系已保存')})}
async function removeLink(id:number){await busyAction(async()=>{await api('/rooms/'+code.value+'/links/'+id,{method:'DELETE',token:token.value});await refreshBoard();notice('证据关联已删除')})}
function cardPos(id:string){return boardCards.value.find((x:any)=>x.id===id)||{x:0,y:0}}
async function submit(){await busyAction(async()=>{const vals=questions.value.map(q=>({question_id:q.id,option_id:answers.value[q.id]?.option||'',clue_id:answers.value[q.id]?.clue||''}));if(vals.some(x=>!x.option_id||!x.clue_id))throw new Error('请为每个问题选择答案和证据');score.value=await api('/rooms/'+code.value+'/submissions',{method:'POST',token:token.value,body:{answers:vals}})})}
async function reveal(){await busyAction(async()=>{await api('/rooms/'+code.value+'/reveal/'+score.value.id,{method:'POST',token:token.value});modal.value='';await refreshRoom();navigate(roomPath('result'))})}
onMounted(()=>{timer=setInterval(async()=>{if(document.hidden||!code.value||!token.value)return;await refreshRoom();await refreshAnalysisAlerts();if(page.value==='board'||page.value==='deduction')await refreshBoard()},6000)})
onBeforeUnmount(()=>{clearInterval(timer);if(audioUrl.value)URL.revokeObjectURL(audioUrl.value);if(imageUrl.value)URL.revokeObjectURL(imageUrl.value)})
</script>

<template>
<div class="app-shell">
  <div v-if="status" class="toast" role="status"><Check :size="15"/> {{status}}</div>
  <div v-if="error" class="error-banner" role="alert">{{error}} <button @click="error=''"><X :size="15"/></button></div>
  <header class="global-header" :class="{overlay:page==='home'}">
    <a class="brand" href="/" @click.prevent="navigate('/')"><span class="brand-mark"><Radio :size="19"/></span><span>另一份线索<small>THE OTHER CLUE</small></span></a>
    <div v-if="code && room" class="header-case"><span class="slash">/</span> 案件 001 <span class="header-case-title">消失的最后一段广播</span></div>
    <nav class="header-right">
      <button v-if="completedAnalysis!==null && code" class="nav-link" @click="navigate(roomPath('lab')+'?task='+completedAnalysis);completedAnalysis=null">分析报告已更新 ↗</button>
      <template v-if="code && room"><span class="connection"><i :class="{offline:!connected}"></i>{{connected?'调查已连接':'连接中断'}}</span><span class="header-user">{{roleName(room.me.role)}} / {{room.me.name}}</span><button class="nav-link" type="button" @click="logout">退出登录</button></template>
      <template v-else><button class="nav-link" @click="navigate('/case')">案件档案</button><a class="nav-link" href="#how" v-if="page==='home'">玩法说明</a></template>
    </nav>
  </header>

  <main v-if="page==='home'" class="home">
    <section class="hero">
      <div class="hero-image"></div><div class="hero-grid"></div>
      <div class="hero-content">
        <div class="eyebrow"><span class="red-dot"></span> AN INTERACTIVE MYSTERY EXPERIENCE</div>
        <div class="hero-kicker">一段未完的广播，一场未解的失踪</div>
        <h1>另一份<span>线索</span></h1>
        <div class="hero-english">THE OTHER CLUE</div>
        <div class="hero-rule"><span></span><i></i><span></span></div>
        <p class="hero-line">没有人掌握全部真相。</p>
        <div class="hero-actions"><button class="btn primary" @click="modal='create'">创建调查房间 <ArrowUpRight :size="16"/></button><button class="btn ghost" @click="modal='join'">加入调查房间</button></div>
        <button v-if="lastRoom && tokenFor(lastRoom)" class="resume-link" @click="navigate('/room/'+lastRoom)">继续上次调查　/　{{lastRoom}} <ChevronRight :size="14"/></button>
      </div>
      <div class="hero-foot"><span>SCROLL TO INVESTIGATE <span class="vertical-line"></span></span><span>AN INDEPENDENT CASE / 001</span></div>
      <div class="hero-stamp">频率<br><b>23:17</b><br>FM / 夜航</div>
    </section>
    <section class="case-feature" id="how">
      <div class="section-heading"><div><span class="micro">CASE FILE / 001</span><h2>每一段沉默，<br>都留下了证据。</h2></div><p>你听到的，未必是全部。<br>你缺少的，也许就在另一个人手里。</p></div>
      <div class="feature-grid"><div class="feature-art"><div class="feature-art-image"></div><span class="stamp">未结档案<br>OPEN CASE</span></div><div class="feature-copy"><span class="micro gold">THE LAST BROADCAST</span><h3>消失的最后一段广播</h3><p>深夜的节目突然中断，主持人下落不明。官方称这只是一起设备故障，但留在频率里的声音，似乎在讲述另一个故事。</p><div class="case-meta"><span>3 位调查者</span><span>约 30–45 分钟</span><span>异步协作</span></div><button class="text-link" @click="navigate('/case')">翻开案件档案 <ChevronRight :size="16"/></button></div></div>
      <div class="how-grid"><div><span>01 / 选择身份</span><h4>从一个视角开始</h4><p>每个人只持有属于自己的一部分档案。</p></div><div><span>02 / 分享发现</span><h4>让证据彼此说话</h4><p>公开线索，在调查板上建立联系。</p></div><div><span>03 / 共同推理</span><h4>重新拼起那个夜晚</h4><p>不必同时在线，回来时调查仍在继续。</p></div></div>
    </section><footer class="home-footer"><span>THE OTHER CLUE / 案件档案馆</span><span>没有人掌握全部真相。</span></footer>
  </main>

  <main v-else-if="page==='case'" class="case-page page-wrap">
    <button class="back-link" @click="navigate('/')"><ArrowLeft :size="15"/> 返回入口</button>
    <div class="case-book">
      <div class="case-cover"><div class="cover-overlay"></div><div class="cover-content"><span class="micro">CONFIDENTIAL / CASE 001</span><div class="cover-number">23:17</div><h1>消失的<br>最后一段广播</h1><p>THE LAST BROADCAST</p><div class="cover-seal">调<br>查<br>档<br>案</div></div></div>
      <article class="case-document"><div class="doc-top"><span>案件档案 / 001</span><span>仅供调查使用</span></div><h2>一场没有结束的<br>深夜节目</h2><div class="doc-rule"></div><p class="lead">23:17，深夜电台《夜航》突然中断。最后一段声音过后，主持人林雾失去了联系。</p><p>电台对外称节目因设备故障提前结束。然而，一位听众、一名员工和一位记者，分别收到了一些没有出现在公开声明里的材料。</p><div class="paper-note"><b>调查任务</b><p>查明广播中断的原因，寻找主持人离开前留下的线索，还原那个夜晚发生的事。</p></div><div class="doc-facts"><span>案件时间<strong>23:17 / 深夜</strong></span><span>调查人数<strong>3 人</strong></span><span>参与方式<strong>异步协作</strong></span></div><button class="btn primary" @click="modal='create'">创建房间，开始调查 <ArrowUpRight :size="16"/></button><button class="text-link" @click="modal='join'">已有房间码？加入调查</button></article>
    </div>
    <section class="case-roles"><div class="micro">THREE PERSPECTIVES / 三种视角</div><h2>没有人拥有完整的故事。</h2><div class="case-role-grid"><div v-for="r in ['listener','staff','reporter']" :key="r"><span>{{roleEN[r]}}</span><h3>{{roleName(r)}}</h3><p>{{roleIntro[r]}}</p></div></div></section>
  </main>

  <main v-else-if="page==='room'" class="room-page page-wrap">
    <template v-if="!token">
      <div class="join-panel"><span class="micro gold">INVITATION / 调查邀请</span><h1>你收到了一份<br>调查邀请。</h1><p>房间 <b class="mono">{{code}}</b> 正等待另一种视角。</p><label>你的昵称<input v-model="name" maxlength="32" placeholder="调查中如何称呼你"></label><button class="btn primary" :disabled="busy" @click="joinFromLink">加入调查房间</button><p class="muted tiny">身份保存在当前浏览器；清除数据或更换设备后可能无法找回。</p></div>
    </template>
    <template v-else-if="room">
      <div class="room-head"><div><div class="micro gold">CASE 001 / INVESTIGATION ROOM</div><h1>选择你的调查身份</h1><p>每个人看到的都不一样。队友可以在不同时间加入。</p></div><div class="invite-box"><span>房间邀请码</span><strong>{{code}}</strong><button @click="copyInvite"><Copy :size="14"/> {{copied?'已复制链接':'复制邀请链接'}}</button><small>{{room.members.length}} / 3 位调查者已加入</small></div></div>
      <div class="roles-grid"><button v-for="(r,i) in ['listener','staff','reporter']" :key="r" class="role-card" :class="{chosen:selectedRole===r,occupied:room.members.some((m:any)=>m.role===r)&&room.me.role!==r,own:room.me.role===r}" :disabled="!!room.me.role||room.members.some((m:any)=>m.role===r)" @click="selectedRole=r"><div class="role-card-top"><span>IDENTITY / 0{{i+1}}</span><component :is="i===0?Headphones:i===1?Radio:Newspaper" :size="23"/></div><div class="role-portrait" :class="'portrait-'+r"><div class="portrait-frame"><span>{{i===0?'01':i===1?'02':'03'}}</span></div></div><span class="micro">{{roleEN[r]}}</span><h2>{{roleName(r)}}</h2><p>{{roleIntro[r]}}</p><div class="role-bottom"><span>{{room.me.role===r?'你的身份':room.members.some((m:any)=>m.role===r)?'已被占用':selectedRole===r?'已选择':'可选择'}}</span><span>＋</span></div></button></div>
      <div class="room-action"><div><strong>{{room.me.role?'身份已确认':selectedRole?'已选择：'+roleName(selectedRole):'选择一个身份，开始你的调查'}}</strong><p>身份一经确认暂不支持更换。队友不必同时在线。</p></div><button v-if="!room.me.role" class="btn primary" :disabled="!selectedRole" @click="modal='role'">确认身份并开始</button><div v-else class="workspace-actions"><button v-if="room.status==='revealed'" class="btn ghost" @click="navigate(roomPath('result'))">查看案件结局</button><button class="btn primary" @click="navigate(roomPath('private'))">进入私人调查室</button></div></div>
    </template>
    <div v-else class="center-state">正在读取房间档案…</div>
  </main>

  <ForensicsLab v-else-if="page==='lab' && room?.me?.role" :code="code" />
  <main v-else-if="page==='private' && room?.me?.role" class="investigation">
    <div class="workspace-head"><div><span class="micro gold">PRIVATE ARCHIVE / {{roleEN[room.me.role]}}</span><h1>私人调查室 <span>· {{roleName(room.me.role)}}</span></h1><p>属于你的线索，在你公开之前只有你能看到。</p></div><div class="workspace-actions"><button class="btn ghost compact" @click="navigate(roomPath())"><Users :size="15"/> 房间</button><button class="btn ghost compact" @click="navigate(roomPath('lab'))">证据分析实验室</button><button class="btn primary compact" @click="navigate(roomPath('board'))">进入公共调查室 <ArrowUpRight :size="15"/></button></div></div>
    <div class="desk-layout">
      <aside class="desk-sidebar"><div class="sidebar-section"><div class="section-caption">CURRENT CASE</div><div class="sidebar-case"><span class="file-number">001</span><div><b>消失的最后一段广播</b><small>进行中的调查</small></div></div></div><div class="sidebar-section"><div class="section-caption">YOUR IDENTITY</div><div class="identity-line"><span class="identity-icon"><component :is="room.me.role==='listener'?Headphones:room.me.role==='staff'?Radio:Newspaper" :size="18"/></span><div><b>{{roleName(room.me.role)}}</b><small>{{roleEN[room.me.role]}}</small></div></div></div><div class="sidebar-section grow"><div class="section-caption">EVIDENCE / 私人档案</div><button v-for="c in clues" :key="c.id" class="clue-nav" :class="{active:selectedClue?.id===c.id}" @click="selectClue(c)"><span class="clue-id">{{c.id}}</span><span><b>{{c.title}}</b><small>{{c.shared?'已公开':'仅自己可见'}}</small></span><ChevronRight :size="14"/></button></div><button class="sidebar-link" @click="navigate(roomPath('board'))"><Link2 :size="16"/> 前往共同证据板 <ChevronRight :size="14"/></button></aside>
      <section class="desk-main"><div class="desk-title"><div><span class="micro">EVIDENCE DESK / 调查桌</span><h2>案卷材料</h2></div><span class="desk-count">{{clues.length}} 份私人线索</span></div><p class="desk-instruction">选择一份材料，仔细查看。你可以决定何时将它交给其他人。</p><div class="desk-surface"><button v-for="(c,i) in clues" :key="c.id" class="desk-evidence" :class="['evidence-'+c.type,{selected:selectedClue?.id===c.id}]" :style="{transform:'rotate('+([-2,2,-1][i%3])+'deg)'}" @click="selectClue(c)"><span class="pin"></span><div class="evidence-top"><span>{{c.id}} / {{c.type==='audio'?'AUDIO':c.type==='log'?'RECORD':'ARCHIVE'}}</span><component :is="clueIcons[c.type]||FileText" :size="18"/></div><div v-if="c.type==='audio'" class="wave-drawing"><i v-for="n in 28" :key="n" :style="{height:(8+(n*17%34))+'px'}"></i></div><div v-else-if="c.type==='photo'" class="photo-drawing"><span>23:18:12</span></div><div v-else class="paper-lines"><i></i><i></i><i></i><i></i></div><strong>{{c.title}}</strong><p>{{c.summary}}</p><small>{{c.shared?'已公开':'私人档案'}} / {{c.time}}</small></button><div class="desk-scribble">每个细节，<br>都可能是一条线索。<span>— 23:17</span></div></div><div class="private-notes"><div class="notes-heading"><div><span class="micro">FIELD NOTES</span><h3>我的私人笔记</h3></div><span><Lock :size="13"/> 仅自己可见</span></div><textarea v-model="note" @input="noteSaved=false" placeholder="记下你的疑问、推测或想问队友的话……"></textarea><div class="notes-footer"><span>{{noteSaved?'笔记已保存':'有未保存的内容'}}</span><button class="btn ghost compact" :disabled="busy||noteSaved" @click="saveNote">保存笔记</button></div></div></section>
      <aside class="detail-panel" v-if="selectedClue"><div class="detail-header"><span class="micro">EVIDENCE DETAILS</span><span class="privacy"><Lock :size="12"/> {{selectedClue.shared?'已公开':'私人'}}</span></div><div class="detail-id">{{selectedClue.id}}<span> / ARCHIVE</span></div><h2>{{selectedClue.title}}</h2><div class="detail-rule"></div><div class="detail-meta"><span>发现时间<b>{{selectedClue.time}}</b></span><span>证据来源<b>{{selectedClue.source}}</b></span></div><div v-if="selectedClue.type==='audio'" class="audio-box"><div class="audio-label"><Volume2 :size="15"/> 录音证据 <span>ORIGINAL AUDIO</span></div><audio v-if="audioUrl" controls :src="audioUrl" preload="metadata"></audio><p v-else>正在载入录音；你也可以阅读下方转录。</p></div><div v-if="selectedClue.type==='photo'" class="detail-photo"><img v-if="imageUrl" :src="imageUrl" alt="监控画面：一名人物独自离开电台侧门，右下角显示 23:18:12"><span v-else>监控图像读取中</span></div><div class="detail-content"><span class="micro">{{selectedClue.type==='audio'?'TRANSCRIPT / 文字转录':'DOCUMENT / 档案内容'}}</span><p>{{selectedClue.content}}</p></div><button class="btn primary full" :disabled="selectedClue.shared" @click="modal='share'">{{selectedClue.shared?'线索已公开':'公开到共同证据板'}}</button><p class="privacy-hint"><Lock :size="12"/> 私人笔记不会随线索公开。</p></aside>
    </div>
  </main>

  <main v-else-if="page==='board' && room?.me?.role" class="board-page">
    <div class="board-top"><div><span class="micro gold">COLLECTIVE INVESTIGATION / 案件 001</span><h1>共同调查室 <span>消失的最后一段广播</span></h1></div><div class="board-head-actions"><span class="progress-label">关键视角 <b>{{requiredCount}} / 3</b></span><button class="btn ghost compact" @click="refreshBoard"><RefreshCw :size="14"/> 刷新</button><button v-if="room.status==='revealed'" class="btn primary compact" @click="navigate(roomPath('result'))">查看案件结局</button><button v-else class="btn primary compact" :disabled="requiredCount<3" @click="navigate(roomPath('deduction'))">提交推理</button></div></div>
    <div class="board-body"><aside class="board-side"><span class="micro">THE INVESTIGATORS</span><h3>调查成员</h3><div class="member-list"><div v-for="r in ['listener','staff','reporter']" :key="r" class="member-item"><span class="member-icon"><component :is="r==='listener'?Headphones:r==='staff'?Radio:Newspaper" :size="16"/></span><div><b>{{roleName(r)}}</b><small>{{room.members.find((m:any)=>m.role===r)?.name||'等待加入'}}</small></div><span class="member-mark">{{room.members.some((m:any)=>m.role===r)?'已加入':'待加入'}}</span></div></div><div class="board-separator"></div><span class="micro">THE CASE</span><h3>拼起那个夜晚</h3><p class="board-side-copy">每一份公开的档案，都会出现在证据板上。拖动卡片，建立联系，看看哪些事实无法同时成立。</p><div class="board-stat"><span>公开证据</span><strong>{{boardCards.length}}</strong></div><div class="board-stat"><span>线索关联</span><strong>{{board.links.length}}</strong></div><button class="sidebar-link" @click="navigate(roomPath('private'))"><Lock :size="15"/> 返回私人调查室</button></aside>
      <section class="board-center"><div class="board-toolbar"><div><span class="micro">THE EVIDENCE BOARD</span><h2>把线索放在一起</h2></div><div class="board-tools"><button title="缩小" @click="zoom=Math.max(.6,zoom-.1)"><Minus :size="16"/></button><span>{{Math.round(zoom*100)}}%</span><button title="放大" @click="zoom=Math.min(1.3,zoom+.1)"><Plus :size="16"/></button><button class="link-button" :disabled="boardCards.length<2" @click="modal='link'"><Link2 :size="15"/> 连接线索</button></div></div>
        <div ref="boardEl" class="board-viewport"><div class="board-surface" :style="{width:(1000*zoom)+'px',height:(780*zoom)+'px'}"><div class="board-inner" :style="{transform:'scale('+zoom+')'}"><svg class="strings" width="1000" height="780"><line v-for="l in board.links" :key="l.id" :x1="cardPos(l.a).x+90" :y1="cardPos(l.a).y+20" :x2="cardPos(l.b).x+90" :y2="cardPos(l.b).y+20" stroke="#a54643" stroke-width="2.5"/></svg><div v-if="!boardCards.length" class="board-empty"><div class="empty-cross">✳</div><h3>一块等待线索的证据板</h3><p>从私人调查室公开第一份档案，<br>让队友看到你的发现。</p><button class="btn ghost" @click="navigate(roomPath('private'))">回到私人调查室</button></div><div v-for="(c,i) in boardCards" :key="c.id" class="board-card" :class="'board-card-'+c.type" :style="{left:c.x+'px',top:c.y+'px',transform:'rotate('+([-2,2,-1,1][i%4])+'deg)'}" @pointerdown="startDrag($event,c)" @click="openBoardClue(c)"><span class="board-pin"></span><div class="board-paper-top"><span>{{c.id}} / {{c.type.toUpperCase()}}</span><component :is="clueIcons[c.type]||FileText" :size="16"/></div><div v-if="c.type==='audio'" class="board-wave"><i v-for="n in 22" :key="n" :style="{height:(8+(n*13%30))+'px'}"></i></div><div v-else-if="c.type==='photo'" class="board-photo"></div><div v-else-if="c.type==='report'" class="board-spectrum" aria-label="报告真实频谱缩略图"><i v-for="(v,n) in c.spectrum" :key="n" :style="{height:(v*100)+'%'}"></i></div><div v-else class="board-paper-lines"><i></i><i></i><i></i></div><strong>{{c.title}}</strong><p>{{c.summary}}</p><small>{{roleName(c.shared_role)}} · {{c.shared_by}}</small></div></div></div></div>
        <div class="board-bottom"><span><Move :size="14"/> 拖动证据 · 滚动移动视野 · 点击查看</span><div v-if="board.links.length" class="link-list"><span v-for="l in board.links" :key="l.id" :title="l.reason||'没有填写理由'">{{l.a}} {{l.relation==='support'?'支持':'矛盾'}} {{l.b}} {{l.reason?' · '+l.reason:''}} <button :title="'删除 '+l.a+' 与 '+l.b+' 的关联'" @click="removeLink(l.id)"><X :size="13"/></button></span></div></div></section>
      <aside class="discussion"><div class="discussion-title"><span class="micro">INVESTIGATION NOTES</span><h2>调查讨论</h2><p>留下你的发现，等队友回应。</p></div><div class="messages"><div v-if="!board.messages.length" class="message-empty"><p>这里还没有讨论。</p><small>你可以先告诉队友，哪处细节让你在意。</small></div><div v-for="m in board.messages" :key="m.id" class="message"><div class="message-meta"><b>{{roleName(m.role)}} · {{m.name}}</b><span>{{when(m.created_at)}}</span></div><p>{{m.body}}</p></div></div><form class="message-form" @submit.prevent="sendMessage"><textarea v-model="message" maxlength="4000" placeholder="写下你的发现……"></textarea><button :disabled="!message.trim()||busy" aria-label="发送留言"><Send :size="17"/></button></form></aside>
    </div><div class="mobile-board-note">提示：双指滚动或使用缩放按钮查看证据板。</div>
  </main>

  <main v-else-if="page==='deduction' && room?.me?.role" class="deduction-page page-wrap"><button class="back-link" @click="navigate(roomPath('board'))"><ArrowLeft :size="15"/> 返回共同调查室</button><div class="deduction-title"><span class="micro gold">THE FINAL DEDUCTION / 调查结论</span><h1>重建 23:17</h1><p>对每个问题选择最符合证据的解释，并引用一份已经公开的档案。</p></div><div class="questions"><section v-for="(q,i) in questions" :key="q.id" class="question"><span class="question-number">0{{i+1}} / QUESTION</span><h2>{{q.title}}</h2><label v-for="o in q.options" :key="o.id" class="option"><input type="radio" :name="q.id" :value="o.id" v-model="(answers[q.id] ||= {}).option"><span>{{o.label}}</span></label><label class="select-label">引用证据<select v-model="(answers[q.id] ||= {}).clue"><option value="" disabled>选择一张公开证据</option><option v-for="c in boardCards" :key="c.id" :value="c.id">{{c.id}} / {{c.title}}</option></select></label></section></div><div class="deduction-actions"><div v-if="score" class="score"><span class="micro">INVESTIGATION RESULT</span><strong>{{score.score}} / 3</strong><p>{{score.can_reveal?'所有判断与证据均成立。':'还有判断或证据需要重新核对。'}}</p></div><button class="btn primary" :disabled="busy" @click="submit">提交团队结论</button><button v-if="score?.can_reveal" class="btn outline-gold" @click="modal='reveal'">为全队揭晓真相</button></div></main>

  <main v-else-if="page==='result' && result" class="result-page"><div class="result-hero"><span class="micro gold">CASE 001 / ARCHIVE UNSEALED</span><div class="result-seal">案<br>卷<br>解<br>封</div><h1>消失的最后一段广播</h1><p class="result-quote">“声音是真的，但来源不是你以为的那台机器。”</p><div class="result-rule"></div><p class="result-truth">{{result.truth}}</p><p class="result-chain">L1 听到声音　·　E1 磁带机断电　·　R1 数字档案　·　E2 定时播出　·　R3 转移证词</p></div><div class="result-content page-wrap"><section class="timeline-section"><span class="micro">THE TIMELINE</span><h2>那个夜晚，重新浮现</h2><div class="timeline"><div v-for="t in result.timeline" :key="t.time" class="timeline-item"><span>{{t.time}}</span><p>{{t.event}}</p></div></div></section><section class="contribution-section"><span class="micro">YOUR INVESTIGATION</span><h2>真相来自每一种视角</h2><p>这些是调查者在这个房间里实际公开的档案。</p><div v-for="r in ['listener','staff','reporter']" :key="r" class="contribution"><div class="contribution-role">{{roleName(r)}}</div><div v-for="c in result.contributions.filter((x:any)=>x.role===r)" :key="c.clue_id"><b>{{c.clue_id}}</b> {{c.title}} <small>由 {{c.name}} 公开</small></div></div><button class="btn ghost" @click="navigate(roomPath('board'))">回到共同调查室</button></section></div></main>
  <main v-else class="center-state"><p>{{error||'正在读取调查档案…'}}</p><button class="btn ghost" @click="navigate(code?roomPath():'/')">返回</button></main>

  <div v-if="modal" class="modal-backdrop" @click.self="modal=''"><div class="modal" role="dialog" aria-modal="true"><button class="modal-close" aria-label="关闭" @click="modal=''"><X :size="20"/></button>
    <template v-if="modal==='create'||modal==='join'"><span class="micro gold">{{modal==='create'?'NEW INVESTIGATION':'JOIN INVESTIGATION'}}</span><h2>{{modal==='create'?'创建调查房间':'加入朋友的调查'}}</h2><p>给自己留下一个称呼，调查从这里开始。</p><form @submit.prevent="modal==='create'?createRoom():joinRoom()"><label>你的昵称<input v-model="name" maxlength="32" autofocus placeholder="例如：夜航听众"></label><label v-if="modal==='join'">房间邀请码<input v-model="invite" maxlength="12" placeholder="输入朋友分享的房间码"></label><button class="btn primary full" :disabled="busy">{{busy?'正在连接…':modal==='create'?'创建房间':'加入房间'}}</button></form></template>
    <template v-else-if="modal==='role'"><span class="micro gold">CONFIRM IDENTITY</span><h2>确认选择{{roleName(selectedRole)}}？</h2><p>每种身份只能由一人使用，确认后本版本暂不支持更换。</p><div class="modal-actions"><button class="btn ghost" @click="modal=''">再想想</button><button class="btn primary" :disabled="busy" @click="chooseRole">确认身份</button></div></template>
    <template v-else-if="modal==='share'"><span class="micro gold">SHARE EVIDENCE</span><h2>公开这份档案？</h2><p>{{selectedClue?.id}}《{{selectedClue?.title}}》将对房间内所有成员可见。你的私人笔记不会公开。</p><div class="modal-actions"><button class="btn ghost" @click="modal=''">取消</button><button class="btn primary" :disabled="busy" @click="share">确认公开</button></div></template>
    <template v-else-if="modal==='link'"><span class="micro gold">CONNECT THE EVIDENCE</span><h2>建立线索关联</h2><p>两份证据之间，是相互印证，还是存在矛盾？</p><label>第一份证据<select v-model="linkA"><option value="">选择证据</option><option v-for="c in boardCards" :key="c.id" :value="c.id">{{c.id}} / {{c.title}}</option></select></label><label>关系<select v-model="relation"><option value="contradict">存在矛盾</option><option value="support">相互支持</option></select></label><label>第二份证据<select v-model="linkB"><option value="">选择证据</option><option v-for="c in boardCards" :key="c.id" :value="c.id">{{c.id}} / {{c.title}}</option></select></label><label>你的理由<textarea v-model="reason" maxlength="200" placeholder="例如：这两个时间看起来对不上"></textarea></label><button class="btn primary full" :disabled="!linkA||!linkB||linkA===linkB||busy" @click="addLink">保存关联</button></template>
    <template v-else-if="modal==='evidence'&&selectedClue"><span class="micro gold">{{selectedClue.id}} / SHARED EVIDENCE</span><h2>{{selectedClue.title}}</h2><div class="modal-clue-meta">{{selectedClue.source}} · {{selectedClue.time}}</div><div v-if="selectedClue.type==='audio'" class="audio-box"><div class="audio-label"><Volume2 :size="15"/> 录音证据</div><audio v-if="audioUrl" controls :src="audioUrl"></audio><p v-else>录音读取中；下方提供文字转录。</p></div><img v-if="selectedClue.type==='photo' && imageUrl" class="modal-evidence-image" :src="imageUrl" alt="监控画面：一名人物独自离开电台侧门，时间为 23:18:12"><p class="modal-evidence-text">{{selectedClue.content}}</p><p class="modal-hint">由 {{roleName(selectedClue.shared_role)}} · {{selectedClue.shared_by}} 公开</p><button class="btn ghost full" @click="modal=''">返回证据板</button></template>
    <template v-else-if="modal==='reveal'"><span class="micro gold">ARCHIVE UNSEALING</span><h2>为所有人揭晓真相？</h2><p>确认后，房间内所有调查者都可以查看案件结局。这个操作不能撤销。</p><div class="modal-actions"><button class="btn ghost" @click="modal=''">再等等</button><button class="btn primary" :disabled="busy" @click="reveal">确认揭晓</button></div></template>
  </div></div>
</div>
</template>

