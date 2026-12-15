'use strict';
const $ = (id) => document.getElementById(id);
let state = null;
let busy = false;
let handledGoogleResult = false;
let settingsDirty = false;
let schemaLoading = false;
let loadedSheetId = '';
const openAISecretOption = $('secret-kind').querySelector('option[value="openai"]');
const labels = {awaiting_plan:'Chờ kế hoạch ChatGPT',awaiting_image:'Chờ ảnh từ ChatGPT',awaiting_upload:'Đã có ảnh local · chờ upload',planning:'Đang phân tích',processing:'Đang xử lý',awaiting_review:'Chờ duyệt',approved:'Đã duyệt',finalizing:'Kiểm tra cuối',completed:'Hoàn tất',reopening:'Đang mở lại',needs_attention:'Cần xử lý',needs_reconcile:'Cần đối soát',failed:'Lỗi',queued:'Trong hàng đợi',uploading:'Đang upload',archived:'Đã lưu trữ'};
const money = (micros) => new Intl.NumberFormat('vi-VN',{style:'currency',currency:'USD',maximumFractionDigits:3}).format((micros || 0)/1000000);
function element(tag, text, cls) { const node=document.createElement(tag); if(text!==undefined)node.textContent=text;if(cls)node.className=cls;return node; }
function notice(text,error=false){$('notice').textContent=text;$('notice').className=error?'error':'';$('notice').hidden=false;}
async function api(path, method='GET', body){const response=await fetch(path,{method,headers:{'Content-Type':'application/json','X-App-Request':'1'},body:body===undefined?undefined:JSON.stringify(body)});let data;try{data=await response.json();}catch{throw new Error('Máy chủ chưa trả dữ liệu hợp lệ');}if(response.status===404&&data.detail==='Not Found')throw new Error('Máy chủ đang chạy bản cũ. Tắt hẳn ứng dụng (hoặc khởi động lại máy) rồi mở lại start-local.cmd.');if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Dữ liệu nhập chưa hợp lệ');return data;}
async function action(fn,success){if(busy)return;busy=true;document.querySelectorAll('button').forEach(b=>b.disabled=true);try{await fn();if(success)notice(success);await refresh();}catch(error){notice(error.message,true);}finally{busy=false;document.querySelectorAll('button').forEach(b=>b.disabled=false);}}
function view(name){document.querySelectorAll('.view').forEach(v=>v.hidden=v.id!==name);document.querySelectorAll('.nav').forEach(n=>n.classList.toggle('active',n.dataset.view===name));if(name==='settings'&&state&&!loadedSheetId&&!schemaLoading&&(state.google_login?.connected||state.mode==='production'))loadSheetSchema();}
document.querySelectorAll('[data-view]').forEach(b=>b.addEventListener('click',()=>view(b.dataset.view)));
function badge(status){return element('span',labels[status]||status,'badge '+(['failed','needs_reconcile','needs_attention'].includes(status)?'error':status==='awaiting_review'?'warn':''));}
function safeLink(url,text){const link=element('a',text);try{const parsed=new URL(url);if(parsed.protocol==='https:' && (parsed.hostname==='drive.google.com'||parsed.hostname==='docs.google.com'||parsed.hostname==='www.canva.com'||parsed.hostname==='canva.com')){link.href=url;link.target='_blank';link.rel='noopener noreferrer';}}catch{}return link;}
function card(job,slot){const v=slot.versions.find(v=>v.id===slot.active);const article=element('article',undefined,'image-card');if(v.artifact){const image=element('img');image.src=`/api/jobs/${job.id}/images/${v.id}`;image.alt=v.brief.alt;image.loading='lazy';article.append(image);}else{article.append(element('div',labels[v.status]||'Chưa có ảnh','image-placeholder'));}const body=element('div',undefined,'image-body');body.append(badge(v.status),element('h3',v.brief.section),element('p',v.brief.reason),element('p','ALT: '+v.brief.alt));if(v.checks)body.append(element('p',`1200 × 675 · WebP 95 · ${Math.round(v.checks.bytes/1024)} KB`));if(v.error)body.append(element('p',v.error));if(v.drive)body.append(safeLink(v.drive.url,'Mở ảnh trên Drive ↗'));const actions=element('div',undefined,'image-actions');
if(v.status==='awaiting_review'){const check=element('label',undefined,'check');const input=element('input');input.type='checkbox';check.append(input,document.createTextNode('Tôi đã kiểm tra nội dung, chữ và ảnh độc lập'));body.append(check);const approve=element('button','Duyệt ảnh','primary');approve.addEventListener('click',()=>{if(!input.checked){notice('Hãy kiểm tra ảnh và tích xác nhận trước khi duyệt.',true);return;}action(()=>api(`/api/jobs/${job.id}/images/${v.id}/approve`,'POST',{sha256:v.checks.sha256,reviewed:true}),'Đã duyệt phiên bản ảnh.');});actions.append(approve);}
if(!['completed','finalizing','reopening','archived'].includes(job.status)){const regenerate=element('button','Tạo phiên bản mới','secondary');regenerate.addEventListener('click',()=>{const uncertain=v.status==='needs_reconcile';if(!window.confirm(uncertain?'Lượt gọi trước chưa rõ kết quả. Bạn đã đối soát và đồng ý phát sinh chi phí tạo một ảnh mới?':(job.generation_mode==='chatgpt'?'Thêm ô để nhận ảnh mới từ ChatGPT? Bản cũ được giữ nguyên.':'Tạo lại riêng ảnh này? Bản cũ được giữ lại; lượt gọi mới có thể phát sinh phí.')))return;const prompt=window.prompt('Prompt mới (để trống để giữ prompt hiện tại):','');if(prompt===null)return;action(()=>api(`/api/jobs/${job.id}/images/${v.id}/regenerate`,'POST',{prompt:prompt||null,acknowledge_uncertain:uncertain}),'Đã tạo phiên bản mới. Với chế độ ChatGPT, hãy tạo ảnh riêng rồi nhập vào ô mới.');});actions.append(regenerate);}if(job.generation_mode==='chatgpt')chatgptImageControls(job,v,body,actions);body.append(actions);article.append(body);return article;}
function renderJobs(){const container=$('jobs');container.replaceChildren();$('empty').hidden=state.jobs.length>0;$('job-count').textContent=state.jobs.length;for(const job of state.jobs){const section=element('section',undefined,'job panel');const head=element('div',undefined,'job-header');const info=element('div');info.append(element('h2',job.title||job.source.keyword));const meta=element('div',undefined,'job-meta');meta.append(element('span','Dòng '+job.source.row),safeLink(job.source.doc_url,'Bài viết ↗'),safeLink(job.source.folder_url,'Folder ảnh ↗'));info.append(meta);head.append(info,badge(job.status));section.append(head);if(job.error)section.append(element('div',job.error,'job-error'));const grid=element('div',undefined,'image-grid');for(const slot of job.slots)grid.append(card(job,slot));if(!job.slots.length)grid.append(element('p','Kế hoạch ảnh đang chờ phân tích nội dung.'));section.append(grid,operationalControls(job));if(job.generation_mode==='chatgpt')section.append(chatgptPlanControls(job));const history=element('details',undefined,'version-log');history.append(element('summary',job.source_verified===false?'Lịch sử phiên bản · Chưa kiểm tra lại file cũ trên Drive':`Lịch sử phiên bản · ${job.existing_files.length} file cũ được giữ nguyên`));for(const slot of job.slots)for(const v of slot.versions){if(v.drive)history.append(safeLink(v.drive.url,`${v.brief.slug} · ${v.id.slice(0,8)} · ${labels[v.status]||v.status}${slot.active===v.id?' · Đang chọn':''}`));}section.append(history);const tasks=element('details',undefined,'task-log');tasks.append(element('summary','Nhật ký tác vụ & chi phí dự phòng'));for(const task of job.tasks){const line=element('div',`${task.kind} · ${task.status} · lần ${task.attempts}${task.error?' · '+task.error:''}`);if(task.status==='failed'&&!task.external_pending){const retry=element('button','Thử lại','secondary');retry.addEventListener('click',()=>action(()=>api(`/api/jobs/${job.id}/tasks/${task.id}/retry`,'POST',{}),'Đã xếp hàng thử lại.'));line.append(retry);}tasks.append(line);}const cost=Object.values(job.charges).reduce((total,c)=>total+c.reserved_micros,0);tasks.append(element('p','Dự phòng của bài: '+money(cost)));section.append(tasks);container.append(section);}}
function selectValue(input,value){if(!Array.from(input.options).some(option=>option.value===value))input.add(new Option(value,value));input.value=value;}
function fillSettings(){const form=$('settings-form');for(const [key,value] of Object.entries(state.settings)){const input=form.elements.namedItem(key);if(input){if(input.type==='checkbox')input.checked=value;else if(input.tagName==='SELECT')selectValue(input,String(value));else input.value=value;}}for(const [name,key] of [['monthly_budget','monthly_budget_micros'],['planner_reserve','planner_reserve_micros'],['image_reserve','image_reserve_micros']])form.elements.namedItem(name).value=state.settings[key]/1000000;}
async function refresh(){state=await api('/api/state');if(!settingsDirty)fillSettings();$('identity').textContent=state.reviewer;$('local-run').hidden=state.mode!=='development';$('count-all').textContent=state.jobs.length;$('count-done').textContent=state.jobs.filter(j=>j.status==='completed').length;$('count-review').textContent=state.jobs.flatMap(j=>j.slots.map(s=>s.versions.find(v=>v.id===s.active))).filter(v=>v.status==='awaiting_review').length;const month=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Bangkok',year:'numeric',month:'2-digit'}).format(new Date());const dateParts=new Intl.DateTimeFormat('en-CA',{timeZone:'Asia/Bangkok',year:'numeric',month:'2-digit'}).formatToParts(new Date());const monthKey=dateParts.find(p=>p.type==='year').value+'-'+dateParts.find(p=>p.type==='month').value;const budget=state.budgets.find(b=>b.month===monthKey);$('cost').textContent=money(budget?.reserved_micros);$('budget').textContent='Hạn mức '+money(state.settings.monthly_budget_micros)+' · '+month;renderJobs();renderAutomation();renderLocalMode();if(typeof renderArticles==='function'&&articles.length)renderArticles();}
$('refresh').addEventListener('click',()=>action(async()=>{},'Đã cập nhật tiến độ.'));
$('sync').addEventListener('click',()=>{const rows=$('rows').value.split(/[\s,;]+/).filter(Boolean).map(Number);if(rows.some(n=>!Number.isInteger(n)||n<2)){notice('Nhập số dòng hợp lệ, cách nhau bằng dấu phẩy.',true);return;}action(()=>api('/api/sync','POST',{rows}),'Đã tiếp nhận bài và xếp hàng xử lý.');});
$('dispatch').addEventListener('click',()=>action(()=>api('/api/dispatch','POST',{}),'Đã gửi các tác vụ chưa được xác nhận vào hàng đợi.'));
$('local-run').addEventListener('click',()=>action(()=>api('/api/local/run-next','POST',{}),'Đã chạy một tác vụ local.'));
$('auto-settings').addEventListener('click',()=>{view('settings');$('settings-advanced').open=true;});
$('auto-scan').addEventListener('click',()=>action(async()=>{const result=await api('/api/automation/scan','POST',{});const problem=['blocked','failed','needs_attention'].includes(result.status);notice(result.message||(result.status==='disabled'?'Hãy bật chế độ tự động trong Cấu hình & API trước.':`Đã quét Sheet, tiếp nhận ${(result.received||[]).length} bài.`),problem);}));
$('settings-form').addEventListener('submit',event=>{event.preventDefault();const form=event.currentTarget;const settings={...state.settings};for(const key of Object.keys(settings)){const input=form.elements.namedItem(key);if(input&&!input.disabled){settings[key]=input.type==='checkbox'?input.checked:input.type==='number'?Number(input.value):input.value;}}if(settings.generation_mode==='api')for(const [name,key]of [['monthly_budget','monthly_budget_micros'],['planner_reserve','planner_reserve_micros'],['image_reserve','image_reserve_micros']])settings[key]=Math.round(Number(form.elements.namedItem(name).value)*1000000);action(async()=>{if(schemaLoading)throw new Error('Đợi ứng dụng lấy xong tab và cột.');if(sheetId(settings.spreadsheet_id)!==state.settings.spreadsheet_id&&loadedSheetId!==sheetId(settings.spreadsheet_id))throw new Error('Bấm Lấy tab & cột trước khi lưu Sheet mới.');if(settings.generation_mode==='api'&&$('ai-key').value.trim()){await api('/api/secrets/openai','POST',{value:$('ai-key').value.trim()});$('ai-key').value='';}await api('/api/settings','PUT',settings);settingsDirty=false;},'Đã lưu cấu hình. Bài tiếp nhận mới sẽ dùng Sheet, cột và AI bạn vừa chọn.');});
$('secret-form').addEventListener('submit',event=>{event.preventDefault();action(async()=>{await api('/api/secrets/'+$('secret-kind').value,'POST',{value:$('secret-value').value});$('secret-value').value='';},'Đã lưu phiên bản secret mới.');});
$('preflight').addEventListener('click',()=>action(async()=>{const data=await api('/api/preflight','POST',{});const target=$('preflight-result');target.replaceChildren();for(const check of data.checks){const row=element('div',undefined,'check-result '+(check.ok?'':'fail'));row.append(element('strong',(check.ok?'✓ ':'! ')+check.service),element('span',check.detail));target.append(row);}},'Đã kiểm tra kết nối. Việc tạo ảnh thật được xác nhận qua tác vụ thực tế.'));
refresh().then(()=>{if(window.location.hash==='#settings')view('settings');if(state.settings.spreadsheet_id&&state.settings.sheet_name)loadArticles().catch(()=>{});}).catch(error=>notice(error.message,true));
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
    const link=element('a','Tải WebP');link.href=`/api/jobs/${job.id}/images/${v.id}`;const index=job.slots.find(s=>s.versions.some(x=>x.id===v.id)).versions.findIndex(x=>x.id===v.id);link.download=v.file_name||(index>0?`${v.brief.slug}-${index+1}.webp`:`${v.brief.slug}.webp`);actions.append(link);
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
  const manual=state.settings.generation_mode!=='api';
  $('chatgpt-draft').hidden=!(local&&state.settings.generation_mode==='chatgpt');
  $('mode').textContent=local?({chatgpt:'Local · ChatGPT',chatgpt_web:'Local · ChatGPT tự động',muse_web:'Local · Muse tự động'}[state.settings.generation_mode]||'Local · OpenAI API'):'Cloud · có bảo vệ';
  $('cloud-project').textContent=local?'Chạy trên máy của bạn. Không cần Cloud Billing cho dashboard và xử lý ảnh local.':('Google Cloud Project: '+state.cloud_project);
  $('secret-help').textContent=local?(manual?'Chế độ ChatGPT không cần OpenAI API key. Kết nối Google để ứng dụng tự đọc bài và upload Drive. Thông tin kết nối được lưu mã hóa trên máy.':'Thông tin kết nối được lưu mã hóa trên máy. OpenAI API key chỉ dùng cho chế độ API.'):'Khóa được thêm thành phiên bản Secret Manager mới.';
  if(manual)$('budget').textContent='Chế độ ChatGPT: không gọi OpenAI API';
  $('dispatch').hidden=local;
  $('cost').closest('article').hidden=manual;
  document.querySelector('.stats').classList.toggle('chatgpt-mode',manual);
  $('automation-status').closest('section').hidden=!state.settings.auto_scan_enabled;
  $('settings-form').querySelectorAll('input[name="generation_mode"]:not([value="api"])').forEach(option=>option.disabled=!local);
  apiSettingsVisibility($('settings-form').elements.namedItem('generation_mode').value);
  renderGoogleLogin();
}
function apiSettingsVisibility(mode){
  const manual=mode!=='api';
  document.querySelectorAll('[data-api-only]').forEach(node=>{node.hidden=manual;node.querySelectorAll('input,select,textarea').forEach(input=>input.disabled=manual);});
  document.querySelectorAll('[data-web-only]').forEach(node=>{node.hidden=node.dataset.webOnly!==mode;});
  $('ai-mode-help').textContent=mode==='chatgpt'?'Lấy prompt trong từng bài, dán vào ChatGPT, tải ảnh về rồi nhập lại vào đúng ô.':mode.endsWith('_web')?'':'Nhập API key và đặt giới hạn chi phí bên dưới.';
  $('ai-mode-help').hidden=!$('ai-mode-help').textContent;
  document.querySelectorAll('.mode-card').forEach(card=>card.classList.toggle('selected',card.querySelector('input').value===mode));
  const services=$('secret-kind');
  if(manual){
    if(services.value==='openai')services.value='google';
    openAISecretOption.remove();
  }else if(!openAISecretOption.parentElement){
    services.append(openAISecretOption);
  }
}
$('settings-form').querySelectorAll('input[name="generation_mode"]').forEach(radio=>radio.addEventListener('change',event=>apiSettingsVisibility(event.target.value)));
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
  $('google-login-status').textContent=login.connected?('Đã kết nối'+(account.email?' · '+account.email:'')):(login.error||'Đăng nhập tài khoản có quyền đọc Sheet và lưu ảnh vào folder.');
  if(!login.client_configured){$('google-client-setup').open=true;$('google-management').open=true;}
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
    view('settings');$('google-client-setup').open=true;$('google-management').open=true;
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
  $('google-client-file').value='';$('google-client-setup').open=false;$('google-management').open=false;
},'Đã lưu cấu hình. Bấm Đăng nhập Google để chọn tài khoản và cấp quyền.'));
$('google-disconnect').addEventListener('click',()=>{
  if(window.confirm('Ngắt kết nối Google trên máy này và tắt tự quét? Ảnh và tiến độ được giữ nguyên. Quyền đã cấp trên Google có thể quản lý trong tài khoản Google của bạn.'))action(()=>api('/api/google/disconnect','POST',{}),'Đã ngắt kết nối trên máy và tắt tự quét.');
});

function sheetId(value){return value.trim().match(/^https:\/\/docs\.google\.com\/spreadsheets\/d\/([\w-]+)/)?.[1]||value.trim();}
function columnOptions(columns,selected={}){
  document.querySelectorAll('[data-column]').forEach(input=>{
    const optional=input.hasAttribute('data-optional-column');
    input.replaceChildren(new Option(optional?'Không dùng':'Chọn cột',''));
    for(const column of columns)input.add(new Option(column.letter+' · '+(column.name||'Chưa có tiêu đề'),column.value));
    input.value=selected[input.name]||'';
  });
}
async function loadSheetSchema(tabName=''){
  if(schemaLoading||!state)return;
  const source=$('sheet-source').value.trim();
  if(!source){notice('Dán link Google Sheet trước.',true);$('sheet-source').focus();return;}
  const previous=Object.fromEntries(Array.from(document.querySelectorAll('[data-column]'),input=>[input.name,input.value]));
  const sameSelection=loadedSheetId===sheetId(source)&&$('sheet-tab').value===tabName;
  loadedSheetId='';schemaLoading=true;
  $('load-sheet').disabled=true;$('sheet-tab').disabled=true;
  columnOptions([]);
  document.querySelectorAll('[data-column]').forEach(input=>input.disabled=true);
  $('sheet-load-status').textContent='Đang lấy tab và cột từ Google Sheet…';
  try{
    const data=await api('/api/sheets/schema','POST',{spreadsheet_id:source,sheet_name:tabName});
    if($('sheet-source').value.trim()!==source)return;
    $('sheet-tab').replaceChildren(...data.tabs.map(tab=>new Option(tab.name,tab.name)));
    $('sheet-tab').value=data.sheet_name;
    const savedSource=sheetId(source)===state.settings.spreadsheet_id&&data.sheet_name===state.settings.sheet_name;
    const defaults={doc_column:'Link Doc',folder_column:'Hình',check_column:'Check hình',content_check_column:'Check Content',image_count_column:'SL Ảnh'};
    const selected={};
    for(const key of Object.keys(defaults)){
      const old=previous[key];
      if(sameSelection&&data.columns.some(column=>column.value===old))selected[key]=old;
      else if(savedSource)selected[key]=data.configured_columns[key];
      else selected[key]=data.columns.find(column=>column.name.normalize('NFKC').trim().toLocaleLowerCase('vi-VN')===defaults[key].toLocaleLowerCase('vi-VN'))?.value||'';
    }
    columnOptions(data.columns,selected);
    loadedSheetId=sheetId(source);settingsDirty=true;
    $('sheet-load-status').textContent=`Đã tải ${data.tabs.length} tab. Chọn các cột bên dưới rồi lưu cấu hình.`;
  }catch(error){
    $('sheet-load-status').textContent='Chưa lấy được tab và cột. Kiểm tra link Sheet và quyền của tài khoản Google.';
    notice(error.message,true);
  }finally{
    schemaLoading=false;
    $('load-sheet').disabled=busy;$('sheet-tab').disabled=false;
    document.querySelectorAll('[data-column]').forEach(input=>input.disabled=false);
  }
}
$('load-sheet').addEventListener('click',()=>loadSheetSchema());
$('sheet-tab').addEventListener('change',()=>loadSheetSchema($('sheet-tab').value));
$('sheet-source').addEventListener('input',()=>{
  loadedSheetId='';$('sheet-tab').replaceChildren(new Option('Bấm Lấy tab & cột',''));columnOptions([]);
  $('sheet-load-status').textContent='Bấm Lấy tab & cột để đọc Sheet mới.';
});
$('settings-form').addEventListener('input',()=>settingsDirty=true);
$('settings-form').addEventListener('change',()=>settingsDirty=true);
$('settings-form').addEventListener('invalid',event=>{
  let parent=event.target.parentElement;
  while(parent&&parent!==event.currentTarget){if(parent.tagName==='DETAILS')parent.open=true;parent=parent.parentElement;}
},true);



function browserStatusText(data,name){if(data.login_window_open)return 'Cửa sổ đăng nhập đang mở. Đăng nhập xong hãy đóng cửa sổ đó rồi bấm Kiểm tra.';if(data.captcha)return name+' đang hiện captcha. Bấm Đăng nhập '+name+' để xử lý trong cửa sổ.';if(data.error)return 'Chưa sẵn sàng: '+data.error;return data.logged_in?'✓ Đã đăng nhập. Ứng dụng sẽ tự tạo ảnh bằng '+name+'.':'Chưa đăng nhập.';}
for(const [site,name] of [['chatgpt','ChatGPT'],['muse','Muse']]){
  const show=data=>{const node=$(site+'-browser-status');node.textContent=browserStatusText(data,name);node.className=data.logged_in?'ok':'';};
  $(site+'-browser-open').addEventListener('click',()=>action(async()=>show(await api('/api/browser/'+site+'/open','POST',{}))));
  $(site+'-browser-check').addEventListener('click',()=>action(async()=>show(await api('/api/browser/'+site+'/status'))));
}

async function loadStyle(){try{const data=await api('/api/style');const box=$('style-thumbs');box.replaceChildren();for(const name of data.images){const img=element('img');img.src='/api/style/'+encodeURIComponent(name)+'?t='+Date.now();img.alt='Ảnh mẫu';box.append(img);}
  $('style-palette').textContent=data.images.length?('Màu chủ đạo rút từ ảnh mẫu: '+data.palette.join(', ')):'Chưa có ảnh mẫu.';
  const sw=$('style-palette');for(const c of data.palette){const s=element('span',undefined,'swatch');s.style.background=c;sw.append(s);}}catch(e){}}
$('style-upload').addEventListener('click',()=>action(async()=>{const files=[...$('style-file').files];if(!files.length)throw new Error('Chọn ảnh mẫu trước.');
  for(const file of files){const response=await fetch('/api/style',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-App-Request':'1'},body:file});const data=await response.json();if(!response.ok)throw new Error(typeof data.detail==='string'?data.detail:'Không tải được ảnh mẫu.');}
  $('style-file').value='';await loadStyle();},'Đã lưu ảnh mẫu. Các bài tiếp theo sẽ làm theo phong cách này.'));
$('style-clear').addEventListener('click',()=>action(async()=>{await api('/api/style','DELETE');await loadStyle();},'Đã xóa ảnh mẫu.'));
$('style-describe').addEventListener('click',()=>action(async()=>{notice('Đang gửi ảnh mẫu cho Muse để lấy phong cách. Có thể mất vài phút…');
  const data=await api('/api/style/describe','POST',{});$('settings-form').elements.namedItem('style_description').value=data.description;
  notice(data.source==='muse'?'Đã lấy và lưu phong cách từ Muse. Các bài tiếp theo sẽ làm theo mô tả này.':'Chưa hỏi được Muse'+(data.note?' ('+data.note+')':'')+'. Đã tạo mô tả cơ bản từ màu ảnh mẫu và lưu lại, bạn có thể sửa thêm.');
}));
loadStyle();

// ---- Pick articles from the Sheet and queue them ----
let articles=[];
const picked=new Set();
const articleLabels={ready:'Sẵn sàng',done:'Đã Check hình',content_unchecked:'Chưa duyệt nội dung',no_folder:'Thiếu folder ảnh',error:'Link lỗi'};
function articleState(item){const job=state&&state.jobs.find(j=>j.id===item.job_id);return job?job.status:item.state;}
function renderArticles(){
  const list=$('articles');list.replaceChildren();
  if(!articles.length){$('articles-tools').hidden=true;return;}
  $('articles-tools').hidden=false;
  const query=$('articles-search').value.trim().toLowerCase();
  const readyOnly=$('articles-ready-only').checked;
  const shown=articles.filter(a=>(!readyOnly||a.selectable)&&(!query||String(a.row).includes(query)||(a.keyword||'').toLowerCase().includes(query)));
  for(const item of shown){
    const line=element('label',undefined,'article-row'+(item.selectable?'':' muted'));
    const box=element('input');box.type='checkbox';box.disabled=!item.selectable;box.checked=picked.has(item.row);
    box.addEventListener('change',()=>{box.checked?picked.add(item.row):picked.delete(item.row);updatePicker();});
    const status=articleState(item);
    line.append(box,element('span','Dòng '+item.row,'article-row-num'),element('span',item.keyword||'(chưa có từ khóa)','article-title'),
      element('span',articleLabels[status]||labels[status]||status,'badge '+(item.selectable?'':['failed','needs_attention','needs_reconcile','error'].includes(status)?'error':status==='awaiting_review'?'warn':'')),
      safeLink(item.doc_url,'Bài ↗'));
    if(item.error)line.title=item.error;
    list.append(line);
  }
  if(!shown.length)list.append(element('p',readyOnly?'Không còn bài nào chưa làm. Bỏ tích "Chỉ hiện bài chưa làm" để xem tất cả.':'Không có bài phù hợp.','help'));
  updatePicker();
}
function updatePicker(){
  const ready=articles.filter(a=>a.selectable);
  for(const row of [...picked])if(!ready.some(a=>a.row===row))picked.delete(row);
  $('articles-start').textContent=`Làm hình ${picked.size} bài đã chọn`;
  $('articles-start').disabled=busy||!picked.size;
  $('articles-all').checked=ready.length>0&&picked.size===ready.length;
  const running=state?state.jobs.filter(j=>['planning','processing','finalizing'].includes(j.status)).length:0;
  $('articles-summary').textContent=`${ready.length} bài sẵn sàng · ${running} bài đang làm`;
}
async function loadArticles(){const data=await api('/api/sheet/articles');articles=data.articles;renderArticles();}
$('articles-load').addEventListener('click',()=>action(loadArticles,'Đã tải danh sách bài từ Sheet.'));
$('articles-all').addEventListener('change',event=>{picked.clear();if(event.target.checked)articles.filter(a=>a.selectable).forEach(a=>picked.add(a.row));renderArticles();});
$('articles-ready-only').addEventListener('change',renderArticles);
$('articles-search').addEventListener('input',renderArticles);
$('articles-start').addEventListener('click',()=>{if(!picked.size){notice('Hãy tích chọn ít nhất 1 bài.',true);return;}const rows=[...picked].sort((a,b)=>a-b);action(async()=>{const result=await api('/api/queue','POST',{rows});picked.clear();await loadArticles();const errors=result.errors.map(e=>`dòng ${e.row}: ${e.message}`).join('; ');notice(`Đã xếp hàng ${result.received.length} bài. Ứng dụng tự làm lần lượt${state&&state.settings.browser_workers>1?', 2 bài một lúc':''}.`+(errors?' Không nhận được '+errors:''),!result.received.length&&!!errors);});});
