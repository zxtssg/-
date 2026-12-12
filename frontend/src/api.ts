export const tokenFor=(code:string)=>localStorage.getItem('oc-token-'+code.toUpperCase())||''
export async function api(path:string,opts:any={}) {
 const {token='',body,...rest}=opts
 let response
 try {response=await fetch('/api'+path,{...rest,headers:{...(body!==undefined?{'Content-Type':'application/json'}:{}),...(token?{Authorization:'Bearer '+token}:{})},...(body!==undefined?{body:JSON.stringify(body)}:{})})}
 catch {throw new Error('连接中断，请检查后端服务。')}
 if(!response.ok){let d:any={};try{d=await response.json()}catch{};throw new Error(typeof d.detail==='string'?d.detail:'操作未完成，请重试。')}
 return response.json()
}
export async function loadAudio(code:string,id:string,sample='case'){const r=await fetch('/api/rooms/'+code+'/clues/'+id+'/audio?sample='+encodeURIComponent(sample),{headers:{Authorization:'Bearer '+tokenFor(code)}});if(!r.ok)throw new Error('录音读取失败，请查看文字转录。');return URL.createObjectURL(await r.blob())}
export async function loadImage(code:string,id:string){const r=await fetch('/api/rooms/'+code+'/clues/'+id+'/image',{headers:{Authorization:'Bearer '+tokenFor(code)}});if(!r.ok)throw new Error('图片读取失败，请查看文字描述。');return URL.createObjectURL(await r.blob())}
