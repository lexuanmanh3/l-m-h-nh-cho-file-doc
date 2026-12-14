'use strict';
const $ = (id) => document.getElementById(id);
let state = null;
let busy = false;
let handledGoogleResult = false;
const openAISecretOption = $('secret-kind').querySelector('option[value="openai"]');
const labels = {awaiting_plan:'Chờ kế hoạch ChatGPT',awaiting_image:'Chờ ảnh từ ChatGPT',awaiting_upload:'Đã có ảnh local · chờ upload',planning:'Đang phân tích',processing:'Đang xử lý',awaiting_review:'Chờ duyệt',approved:'Đã duyệt',finalizing:'Kiểm tra cuối',completed:'Hoàn tất',reopening:'Đang mở lại',needs_attention:'Cần xử lý',needs_reconcile:'Cần đối soát',failed:'Lỗi',queued:'Trong hàng đợi',uploading:'Đang upload',archived:'Đã lưu trữ'};
const money = (micros) => new Intl.NumberFormat('vi-VN',{style:'currency',currency:'USD',maximumFractionDigits:3}).format((micros || 0)/1000000);
function element(tag, text, cls) { const node=document.createElement(tag); if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node; }
function notice(text,error=false){$('notice').textContent=text;$('notice').className=error?'error':'';$('notice').hidden=false;}
async function api(path, method='GET', body){const response=await fetch(path,{method,headers:{'Content-Type':'application/json','X-App-Request':'1'},body:body===undefined?undefined:JSON.stringify(body)});let data;try{data=await response.json();}catch{throw new Error('Máy chủ chưa trả dữ liệu hợp lệ');}if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Dữ liệu nhập chưa hợp lệ');return data;}
async function action(fn,success){if(busy)return;busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);try{await fn();if(success)notice(success);await refresh();}catch(error){notice(error.message,true);}finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}}
function view(name){document.querySelectorAll('.view').forEach(v=>v.hidden=v.id!==name);document.querySelectorAll('.nav').forEach(n=>n.classList.toggle('active',n.dataset.view===name));}
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>view(b.dataset.view)));
function badge(status){return element('span',labels[status]||status,'badge '+(['failed','needs_reconcile','needs_attention'].includes(status)?'error':status==='awaiting_review'?'warn':''));}
function safeLink(url,text){const link=element('a',text);try{const parsed=new URL(url);if(parsed.protocol==='https:' && (parsed.hostname==='drive.google.com'||parsed.hostname==='docs.google.com'||parsed.hostname==='www.canva.com'||parsed.hostname==='canva.com')){link.href=url;link.target='_blank';link.rel='noopener noreferrer';}}catch{}return link;}
function card(job,slot){const v=slot.versions.find(v=>v.id===slot.active);const article=element('article',undefined,'image-card');if(v.artifact){const image=element('img');image.src=`/api/jobs/${job.id}/images/${v.id}`;image.alt=v.brief.alt;image.loading='lazy';article.append(image);}else{article.append(element('div',labels[v.status]||'Chưa có ảnh','image-placeholder'));}const body=element('div',undefined,'image-body');body.append(badge(v.status),element('h3',v.brief.section),element('p',v.brief.reason),element('p','ALT: '+v.brief.alt));if(v.checks)body.append(element('p',`1200 × 675 · WebP 95 · ${Math.round(v.checks.bytes/1024)} KB`));if(v.error)body.append(element('p',v.error));if(v.drive)body.append(safeLink(v.drive.url,'Mở ảnh trên Drive ↗'));if(v.canva){body.append(document.createElement('br'),safeLink(v.canva.url,'Chỉnh sửa trên Canva ↗'));}const actions=element('div',undefined,'image-actions');
if(v.status==='awaiting_review'){const check=element('label',undefined,'check');const input=element('input');input.type='checkbox';check.append(input,document.createTextNode('Tôi đã kiểm tra nội dung, chữ và ảnh độc lập'));body.append(check);const approve=element('button','Duyệt ảnh','primary');approve.addEventListener('click',()=>{if(!input.checked){notice('Hãy kiểm tra ảnh và tích xác nhận trước khi duyệt.',true);return;}action(()=>api(`/api/jobs/${job.id}/images/${v.id}/approve`,'POST',{sha256:v.checks.sha256,reviewed:true}),'Đã duyệt phiên bản ảnh.');});actions.append(approve);}
if(!['completed','finalizing','reopening','archived'].includes(job.status)){const regenerate=element('button','Tạo phiên bản mới','secondary');regenerate.addEventListener('click',()=>{const uncertain=v.status==='needs_reconcile';if(!window.confirm(uncertain?'Lượt gọi trước chưa rõ kết quả. Bạn đã đối soát và đồng ý phát sinh chi phí tạo một ảnh mới?':(job.generation_mode==='chatgpt'?'Thêm ô để nhận ảnh mới từ ChatGPT? Bản cũ được giữ nguyên.':'Tạo lại riêng ảnh này? Bản cũ được giữ lại; lượt gọi mới có thể phát sinh phí.')))return;const prompt=window.prompt('Prompt mới (để trống để giữ prompt hiện tại):','');if(prompt===null)return;action(()=>api(`/api/jobs/${job.id}/images/${v.id}/regenerate`,'POST',{prompt:prompt||null,acknowledge_uncertain:uncertain}),'Đã tạo phiên bản mới. Với chế độ ChatGPT, hãy tạo ảnh riêng rồi nhập vào ô mới.');});actions.append(regenerate);}if(job.generation_mode==='chatgpt')chatgptImageControls(job,v,body,actions);body.append(actions);article.append(body);return article;}
function renderJobs(){const container=$('jobs');container.replaceChildren();$('empty').hidden=state.jobs.length>0;$('job-count').textContent=state.jobs.length;for(const job of state.jobs){const section=element('section',undefined,'job panel');const head=element('div',undefined,'job-header');const info=element('div');info.append(element('h2',job.title||job.source.keyword));const meta=element('div',undefined,'job-meta');meta.append(element('span','Dòng '+job.source.row),safeLink(job.source.doc_url,'Bài viết ↗'),safeLink(job.source.folder_url,'Folder ảnh ↗'));info.append(meta);head.append(info,badge(job.status));section.append(head);if(job.error)section.append(element('div',job.error,'job-error'));const grid=element('div',undefined,'image-grid');for(const slot of job.slots)grid.append(card(job,slot));if(!job.slots.length)grid.append(element('p','Kế hoạch ảnh đang chờ phân tích nội dung.'));section.append(grid,operationalControls(job));if(job.generation_mode==='chatgpt')section.append(chatgptPlanControls(job));const history=element('details',undefined,'version-log');history.append(element('summary',job.source_verified===false?'Lịch sử phiên bản · Chưa kiểm tra lại file cũ trên Drive':`Lịch sử phiên bản · ${job.existing_files.length} file cũ được giữ nguyên`));for(const slot of job.slots)for(const v of slot.versions){if(v.drive)history.append(safeLink(v.drive.url,`${v.brief.slug} · ${v.id.slice(0,8)} · ${labels[v.status]||v.status}${slot.active===v.id?' · Đang chọn':''}`));}section.append(history);const tasks=element('details',undefined,'task-log');tasks.append(element('summary','Nhật ký tác vụ & chi phí dự phòng'));for(const task of job.tasks){const line=element('div',`${task.kind} · ${task.status} · lần ${task.attempts}${task.error?' · '+task.error:''}`);if(task.status==='failed'&&!task.external_pending){const retry=element('button','Thử lại','secondary');retry.addEventListener('click',()=>action(()=>api(`/api/jobs/${job.id}/tasks/${task.id}/retry`,'POST',{}),'Đã xếp hàng thử lại.'));line.append(retry);}tasks.append(line);}const cost=Object.values(job.charges).reduce((total,c)=>total+c.reserved_micros,0);tasks.append(element('p','Dự phòng của bài: '+money(cost)));section.append(tasks);container.append(section);}}
function fillSettings(){const form=$('settings-form');for(const [key,value] of Object.entries(state.settings)){const input=form.elements.namedItem(key);if(input){if(input.type==='checkbox')input.checked=value;else input.value=value;}}for(const [name,key] of [['monthly_budget','monthly_budget_micros'],['planner_reserve','planner_reserve_micros'],['image_reserve','image_reserve_micros']])form.elements.namedItem(name).value=state.settings[key]/1000000;}
async function refresh(){state=await api('/api/state');$('mode').textContent=state.mode==='production'?'Cloud · có bảo vệ':'Local · chưa triển khai';$('identity').textContent=state.reviewer;$('cloud-project').textContent=state.cloud_project?'Google Cloud Project: '+state.cloud_project:'Chưa cấu hình GOOGLE_CLOUD_PROJECT cho phiên chạy này.';$('local-run').hidden=state.mode!=='development';$('count-all').textContent=state.jobs.length;$('count-done').textContent=state.jobs.filter(j=>j.status==='completed').length;$('count-review').textContent=state.jobs.flatMap(j=>j.slots.map(s=>s.versions.find(v=>v.id===s.active))).filter(v=>v.status==='awaiting_review').length;const month=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Bangkok',year:'numeric',month:'2-digit'}).format(new Date());const dateParts=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Bangkok',year:'numeric',month:'2-digit'}).formatToParts(new Date());const monthKey=dateParts.find(p=>p.type==='year').value+'-'+dateParts.find(p=>p.type==='month').value;const budget=state.budgets.find(b=>b.month===monthKey);$('cost').textContent=money(budget?.reserved_micros);$('budget').textContent='Hạn mức '+money(state.settings.monthly_budget_micros)+' · '+month;renderJobs();renderAutomation();renderLocalMode();if(document.activeElement?.closest('form')===null)fillSettings();}
$('refresh').addEventListener('click',()=>action(async()=>{},'Đã cập nhật tiến độ.'));
$('sync').addEventListener('click',()=>{const rows=$('rows').value.split(/[\s,;]+/).filter(Boolean).map(Number);if(rows.some(n=>!Number.isInteger(n)||n<2)){notice('Nhập số dòng hợp lệ, cách nhau bằng dấu phẩy.',true);return;}action(()=>api('/api/sync','POST',{rows}),'Đã tiếp nhận bài và xếp hàng xử lý.');});
$('dispatch').addEventListener('click',()=>action(()=>api('/api/dispatch','POST',{}),'Đã gửi các tác vụ chưa được xác nhận vào hàng đợi.'));
$('local-run').addEventListener('click',()=>action(()=>api('/api/local/run-next','POST',{}),'Đã chạy một tác vụ local.'));
$('auto-settings').addEventListener('click',()=>view('settings'));
$('auto-scan').addEventListener('click',()=>action(async()=>{const result=await api('/api/automation/scan','POST',{});const problem=['blocked','failed','needs_attention'].includes(result.status);notice(result.message||(result.status==='disabled'?'Hãy bật chế độ tự động trong Cấu hình & API trước.':`Đã quét Sheet, tiếp nhận ${(result.received||[]).length} bài.`),problem);}));
$('settings-form').addEventListener('submit',event=>{event.preventDefault();const form=event.currentTarget;const settings={...state.settings};for(const key of Object.keys(settings)){const input=form.elements.namedItem(key);if(input){settings[key]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;}}for(const [name,key]of [['monthly_budget','monthly_budget_micros'],['planner_reserve','planner_reserve_micros'],['image_reserve','image_reserve_micros']])settings[key]=Math.round(Number(form.elements.namedItem(name).value)*1000000);action(()=>api('/api/settings','PUT',settings),'Đã lưu cấu hình. Cấu hình mới áp dụng cho bài được tiếp nhận sau đó; giảm ngân sách áp dụng ngay.');});
$('secret-form').addEventListener('submit',event=>{event.preventDefault();action(async()=>{await api('/api/secrets/'+$('secret-kind').value,'POST',{value:$('secret-value').value});$('secret-value').value='';},'Đã lưu phiên bản secret mới.');});
$('preflight').addEventListener('click',()=>action(async()=>{const data=await api('/api/preflight','POST',{});const target=$('preflight-result');target.replaceChildren();for(const check of data.checks){const row=element('div',undefined,'check-result '+(check.ok?'':'fail'));row.append(element('strong',(check.ok?'✓ ':'! ')+check.service),element('span',check.detail));target.append(row);}},'Đã kiểm tra kết nối. Việc tạo ảnh thật được xác nhận qua tác vụ thực tế.'));
refresh().catch(error=>notice(error.message,true));
setInterval(()=>{if(!busy&&!['INPUT','TEXTAREA','SELECT'].includes(document.activeElement.tagName))refresh().catch(error=>notice(error.message,true));},15000);

function operationalControls(job){
  const container=element('div',undefined,'task-log');
  if(['completed','reopening'].includes(job.status)){
    const reopen=element('button','Mở lại bài để chỉnh ảnh','secondary');
    reopen.addEventListener('click',()=>{if(window.confirm('Mở lại sẽ bỏ Check hình và yêu cầu duyệt lại toàn bộ ảnh đang chọn. Tiếp tục?'))action(()=>api(`/api/jobs/${job.id}/reopen`,'POST',{}),'Đã mở lại bài và bỏ Check hình.');});
    container.append(reopen);
  }
  if(job.status==='needs_attention'&&!job.slots.length){
    const replan=element('button','Phân tích lại bài','secondary');
    replan.addEventListener('click',()=>{if(window.confirm('Bạn đã đối soát lượt phân tích trước và đồng ý phát sinh phí phân tích mới?'))action(()=>api(`/api/jobs/${job.id}/replan`,'POST',{acknowledged:true}),'Đã xếp hàng phân tích lại.');});
    container.append(replan);
  }
  for(const task of job.tasks){
    if(['running','submitted','needs_reconcile'].includes(task.status) && task.attempts>0 && task.lease_until<Date.now()/1000){
      const recover=element('button',`Phục hồi ${task.kind} · ${task.id.slice(0,6)}`,'secondary');
      recover.addEventListener('click',()=>{if(window.confirm('Chỉ tiếp tục khi đã kiểm tra Cloud Tasks và đối soát lượt gọi trước. Hệ thống sẽ chặn gọi lại nếu kết quả chưa rõ. Bạn đã kiểm tra?'))action(()=>api(`/api/jobs/${job.id}/tasks/${task.id}/recover`,'POST',{acknowledged:true}),'Đã phục hồi tác vụ.');});
      container.append(recover);
    }
  }
  if(['completed','needs_attention'].includes(job.status)){
    const archive=element('button','Lưu trữ bản nội dung cũ','secondary');
    archive.addEventListener('click',()=>{if(window.confirm('Chỉ dùng khi Google Doc đã thay đổi nội dung. Giữ toàn bộ ảnh cũ; bỏ Check hình trong Sheet trước khi tiếp nhận bản mới. Tiếp tục?'))action(()=>api(`/api/jobs/${job.id}/archive`,'POST',{acknowledged:true}),'Đã lưu trữ bản cũ. Có thể tiếp nhận bản nội dung mới.');});
    container.append(archive);
  }
  return container;
}

function renderAutomation(){
  const scan=state.automation||{};
  const enabled=state.settings.auto_scan_enabled;
  const names={idle:'Chưa chạy lần đầu',running:'Đang đọc Sheet và tiếp nhận bài',success:'Lần quét gần nhất thành công',partial:'Đã nhận bài, có dòng cần kiểm tra',needs_attention:'Có dòng cần kiểm tra',blocked:'Chưa đủ cấu hình để chạy',failed:'Quét Sheet gặp lỗi',stopped:'Đã dừng'};
  $('automation-status').textContent=enabled?(names[scan.status]||scan.status):'Chế độ tự động đang tắt.';
  const scope=state.settings.auto_scan_scope==='all'?'Tất cả bài đủ điều kiện':'4 bài chạy thử';
  const time=scan.finished_at?new Date(scan.finished_at*1000).toLocaleString('vi-VN',{timeZone:'Asia/Bangkok'}):'Chưa có lượt quét';
  const errors=(scan.errors||[]).map(e=>`Dòng ${e.row}: ${e.message}`).join(' · ');
  $('automation-detail').textContent=`${scope} · Mỗi 5 phút · ${time}${scan.message?' · '+scan.message:''}${errors?' · '+errors:''}`;
}

function showPrompt(title,prompt,help){
  $('handoff-title').textContent=title;
  $('handoff-text').value=prompt;
  $('handoff-help').textContent=help;
  $('handoff').showModal();
}
$('copy-handoff').addEventListener('click',async()=>{
  try{await navigator.clipboard.writeText($('handoff-text').value);notice('Đã sao chép prompt.');}
  catch{$('handoff-text').focus();$('handoff-text').select();notice('Nhấn Ctrl+C để sao chép phần đã chọn.');}
});

function chatgptPlanControls(job){
  const box=element('div',undefined,'task-log handoff-panel');
  if(job.source_verified===false)box.append(element('p','Bản nháp local: chưa xác minh lại Sheet/Doc và quyền Google.'));
  if(job.status!=='awaiting_plan')return box;
  const copy=element('button','1. Lấy prompt phân tích bài','secondary');
  copy.addEventListener('click',()=>action(async()=>{
    const data=await api(`/api/jobs/${job.id}/chatgpt-prompt`);
    showPrompt('Phân tích số ảnh trong ChatGPT',data.prompt,'Dán vào ChatGPT. Sao chép JSON kết quả vào ô kế hoạch của bài này.');
  }));
  const input=element('textarea');input.rows=7;input.placeholder='Dán JSON kế hoạch ảnh từ ChatGPT tại đây';input.setAttribute('aria-label','Kế hoạch ảnh JSON');
  const save=element('button','2. Nhận kế hoạch ảnh','primary');
  save.addEventListener('click',()=>action(async()=>{
    let plan;try{plan=JSON.parse(input.value.trim().replace(/^```(?:json)?\s*/,'').replace(/\s*```$/,''));}
    catch{throw new Error('Kế hoạch chưa phải JSON hợp lệ. Dán đầy đủ object {"images": [...]} từ ChatGPT.');}
    await api(`/api/jobs/${job.id}/chatgpt-plan`,'POST',plan);
  },'Đã nhận kế hoạch. Tạo và nhập từng ảnh độc lập vào đúng ô.'));
  box.append(copy,input,save);return box;
}

function chatgptImageControls(job,v,body,actions){
  const prompt=element('button','Prompt ảnh này','secondary');
  prompt.addEventListener('click',()=>action(async()=>{
    const data=await api(`/api/jobs/${job.id}/images/${v.id}/chatgpt-prompt`);
    showPrompt(v.brief.section,data.prompt,'Gửi riêng prompt này trong ChatGPT, tải ảnh xuống rồi nhập vào đúng ô. Không ghép hoặc cắt collage.');
  }));actions.append(prompt);
  if(v.artifact){
    const link=element('a','Tải WebP');link.href=`/api/jobs/${job.id}/images/${v.id}`;link.download=`${v.brief.slug}-${v.id.slice(0,12)}.webp`;actions.append(link);
    return;
  }
  if(['completed','finalizing','reopening','archived'].includes(job.status))return;
  const label=element('label','Ảnh đã tải từ ChatGPT');
  const file=element('input');file.type='file';file.accept='image/png,image/jpeg,image/webp';label.append(file);
  const check=element('label',undefined,'check');const independent=element('input');independent.type='checkbox';
  check.append(independent,document.createTextNode('Đây là một ảnh được tạo riêng, không phải collage/cắt từ collage'));
  const upload=element('button','Nhập & chuẩn hóa ảnh','primary');
  upload.addEventListener('click',()=>action(async()=>{
    const image=file.files[0];
    if(!image||!independent.checked)throw new Error('Chọn một file ảnh và xác nhận ảnh được tạo độc lập.');
    if(image.size>32*1024*1024)throw new Error('Ảnh vượt giới hạn 32 MB.');
    const response=await fetch(`/api/jobs/${job.id}/images/${v.id}/import-image`,{
      method:'POST',headers:{'Content-Type':'application/octet-stream','X-App-Request':'1','X-Independent-Image':'1'},body:image});
    const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Không nhập được ảnh.');
  },'Đã lưu WebP 1200 × 675, quality 95 trên máy. Kết nối Google và chạy tác vụ local để upload trước khi duyệt.'));
  body.append(label,check);actions.append(upload);
}

function renderLocalMode(){
  const local=state.mode==='development';
  const manual=state.settings.generation_mode==='chatgpt';
  $('chatgpt-draft').hidden=!(local&&manual);
  $('mode').textContent=local?(manual?'Local · ChatGPT':'Local · OpenAI API'):'Cloud · có bảo vệ';
  $('cloud-project').textContent=local?'Chạy trên máy của bạn. Không cần Cloud Billing cho dashboard và xử lý ảnh local.':('Google Cloud Project: '+state.cloud_project);
  $('secret-help').textContent=local?(manual?'Chế độ ChatGPT không cần OpenAI API key. Kết nối Google để ứng dụng tự đọc bài và upload Drive. Thông tin kết nối được lưu mã hóa trên máy.':'Thông tin kết nối được lưu mã hóa trên máy. OpenAI API key chỉ dùng cho chế độ API.'):'Khóa được thêm thành phiên bản Secret Manager mới.';
  if(manual)$('budget').textContent='Chế độ ChatGPT: không gọi OpenAI API';
  $('dispatch').hidden=local;
  apiSettingsVisibility(manual);
  renderGoogleLogin();
}
function apiSettingsVisibility(manual){
  document.querySelectorAll('[data-api-only]').forEach(node=>node.hidden=manual);
  const services=$('secret-kind');
  if(manual){
    if(services.value==='openai')services.value='google';
    openAISecretOption.remove();
  }else if(!openAISecretOption.parentElement){
    services.append(openAISecretOption);
  }
}
$('settings-form').elements.namedItem('generation_mode').addEventListener('change',event=>apiSettingsVisibility(event.target.value==='chatgpt'));
$('draft-form').addEventListener('submit',event=>{
  event.preventDefault();const form=event.currentTarget;
  const draft=Object.fromEntries(new FormData(form));draft.row=Number(draft.row);
  action(()=>api('/api/local/articles','POST',draft),'Đã nhận bản nháp local. Lấy prompt phân tích để tiếp tục trong ChatGPT.');
});

function renderGoogleLogin(){
  const login=state.google_login||{enabled:false};
  $('google-login-panel').hidden=!login.enabled;
  $('google-signin-top').hidden=!login.enabled;
  if(!login.enabled)return;
  const account=login.account||{};
  $('google-signin-top').textContent=login.connected?'Tài khoản Google':'Đăng nhập Google';
  $('google-signin').textContent=login.connected?'Đổi tài khoản Google':'Đăng nhập Google';
  $('google-disconnect').hidden=!login.connected;
  $('google-login-status').textContent=login.connected?('Đã kết nối'+(account.email?' · '+account.email:'')+'. Bấm Kiểm tra ngay để xác minh quyền truy cập.'):(login.error||'Chưa đăng nhập Google.');
  if(!login.client_configured)$('google-client-setup').open=true;
  if(!handledGoogleResult){
    const result=new URLSearchParams(window.location.hash.slice(1)).get('google');
    if(result){
      handledGoogleResult=true;
      window.history.replaceState(null,'',window.location.pathname);
      view('settings');
      if(result==='login'){signInGoogle();return;}
      notice(result==='connected'?'Đã đăng nhập Google. Kiểm tra kết nối trước khi đọc bài hoặc upload ảnh.':(login.error||'Đăng nhập chưa thành công; hãy thử lại trong cùng trình duyệt.'),result!=='connected');
    }
  }
}
function signInGoogle(){
  if(!state.google_login?.client_configured){
    view('settings');$('google-client-setup').open=true;
    notice('Cần chọn file cấu hình OAuth Desktop của Google một lần. Sau đó bạn chỉ cần bấm Đăng nhập Google.',true);
    return;
  }
  action(async()=>{
    const result=await api('/api/google/login','POST',{});
    window.location.assign(result.authorization_url);
  });
}
$('google-signin').addEventListener('click',signInGoogle);
$('google-signin-top').addEventListener('click',()=>{
  if(state.google_login?.connected)view('settings');else signInGoogle();
});
$('google-client-save').addEventListener('click',()=>action(async()=>{
  const file=$('google-client-file').files[0];
  if(!file||file.size>60000)throw new Error('Chọn file JSON OAuth Desktop của Google, tối đa 60 KB.');
  await api('/api/google/client','POST',{value:await file.text()});
  $('google-client-file').value='';$('google-client-setup').open=false;
},'Đã lưu cấu hình. Bấm Đăng nhập Google để chọn tài khoản và cấp quyền.'));
$('google-disconnect').addEventListener('click',()=>{
  if(window.confirm('Ngắt kết nối Google trên máy này và tắt tự quét? Ảnh và tiến độ được giữ nguyên. Quyền đã cấp trên Google có thể quản lý trong tài khoản Google của bạn.'))action(()=>api('/api/google/disconnect','POST',{}),'Đã ngắt kết nối trên máy và tắt tự quét.');
});


