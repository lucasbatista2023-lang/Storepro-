(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  let csrf = '', currentUser = '', pending = null;
  async function api(path, data, auth=true) {
    const headers = {'Content-Type':'application/json'};
    if (csrf && auth) headers['X-CSRF-Token'] = csrf;
    const res = await fetch('/api/'+path, {method:data?'POST':'GET', headers, body:data?JSON.stringify(data):undefined, credentials:'same-origin', cache:'no-store'});
    const body = await res.json(); if (!res.ok) throw new Error(body.error || `Falha HTTP ${res.status}`); return body;
  }
  function authMessage(text) { $('authError').textContent = text || ''; }
  function showAuth(setup) {
    $('app').hidden = true; $('auth').hidden = false;
    $('authTitle').textContent = setup ? 'Configure o acesso do StorCore' : 'Acesse seu appliance';
    $('authHint').textContent = setup ? 'Crie a primeira conta administrativa própria da aplicação.' : 'Entre com sua conta própria do StorCore.';
    $('authConfirmRow').hidden = !setup; $('authPassword').autocomplete = setup ? 'new-password' : 'current-password'; $('authSubmit').textContent = setup ? 'Criar conta e continuar' : 'Entrar';
    $('authForm').dataset.setup = setup ? 'yes' : 'no'; $('authUser').focus();
  }
  async function start() {
    try { const s=await api('session'); if(s.authenticated){csrf=s.csrf;currentUser=s.user;showApp();await refresh();} else showAuth(!s.configured); }
    catch(e){showAuth(false);authMessage('Não foi possível conectar ao serviço StorCore: '+e.message);}
  }
  async function showApp(){ $('auth').hidden=true;$('app').hidden=false;$('userName').textContent=currentUser;$('userAvatar').textContent=currentUser.slice(0,1).toUpperCase();$('accountInfo').textContent='Sessão ativa como '+currentUser+'.';$('accountTitle').textContent='Conta: '+currentUser; }
  $('authForm').addEventListener('submit',async e=>{
    e.preventDefault();authMessage('');const setup=$('authForm').dataset.setup==='yes';const username=$('authUser').value.trim();const password=$('authPassword').value;
    if(setup&&password!==$('authConfirm').value){authMessage('As senhas não conferem.');return;}
    $('authSubmit').disabled=true;
    try {if(setup){await api('setup',{username,password},false);$('authForm').dataset.setup='no';$('authConfirmRow').hidden=true;$('authTitle').textContent='Conta criada';$('authHint').textContent='Agora entre com a nova conta StorCore.';$('authPassword').value='';$('authSubmit').textContent='Entrar';}else{await api('login',{username,password},false);$('authPassword').value='';await start();}}
    catch(err){authMessage(err.message);}finally{$('authSubmit').disabled=false;}
  });
  $('logout').addEventListener('click',async()=>{try{await api('logout',{});}catch{}csrf='';location.reload();});
  const titles={overview:'Visão geral',disks:'Discos',pools:'Pools e LUNs',network:'Rede',tuning:'Tuning do kernel',services:'Serviços',security:'Segurança'};
  document.querySelectorAll('.nav-item').forEach(b=>b.addEventListener('click',()=>navigate(b.dataset.view)));
  function navigate(view){document.querySelectorAll('.nav-item').forEach(b=>b.classList.toggle('active',b.dataset.view===view));document.querySelectorAll('.view').forEach(v=>v.hidden=true);$('view-'+view).hidden=false;$('crumb').textContent=titles[view];$('pageTitle').textContent=titles[view];}
  function esc(v){return String(v??'—').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));}
  function flatten(ds,out=[]){for(const d of ds||[]){out.push(d);flatten(d.children,out);}return out;}
  function gib(n){return n?`${(Number(n)/1024**3).toFixed(0)} GiB`:'—';}
  async function refresh(){ $('refresh').disabled=true;try{const s=await api('status');const all=flatten(s.disks);$('host').textContent=s.host;$('sideHost').textContent=s.host;$('os').textContent=s.os;$('kernel').textContent=s.kernel;$('uptime').textContent=s.uptime;$('uptimeLong').textContent=s.uptime;$('health').textContent='Operacional';$('diskCount').textContent=all.filter(d=>d.type==='disk').length;$('poolCount').textContent=(s.storage.vgs?.report||[]).flatMap(r=>r.vg||[]).length;$('targetCount').textContent=s.storage.targets?.length??0;$('network').textContent=s.network;$('networkPreview').textContent=s.network;
      $('disksTable').innerHTML=all.map(d=>`<tr><td><code>${esc(d.path||d.name)}</code></td><td>${esc(d.model)}</td><td>${esc(d.serial)}</td><td>${gib(d.size)}</td><td>${esc(d.type)}</td><td>${esc((d.mountpoints||[]).filter(Boolean).join(', ')||'—')}</td></tr>`).join('');
      const ni=$('netInterface');if(ni){const selected=ni.value;ni.replaceChildren();s.network.split(/\r?\n/).filter(Boolean).forEach(line=>{const name=line.trim().split(/\s+/)[0];if(name&&name!=='lo')ni.add(new Option(name,name));});if([...ni.options].some(o=>o.value===selected))ni.value=selected;}
      const ds=$('diskSelect');ds.replaceChildren(new Option('Selecione um disco',''));s.storage.disks.forEach(d=>ds.add(new Option(`${d.path} · ${d.model||'Modelo desconhecido'} · serial ${d.serial||'indisponível'} · ${gib(d.size_bytes)}`,d.serial||'')));
      const vg=$('vgSelect');vg.replaceChildren(new Option('Selecione um grupo',''));(s.storage.vgs.report||[]).flatMap(r=>r.vg||[]).filter(v=>/^storcore_[a-f0-9]{10}$/.test(v.vg_name.trim())).forEach(v=>vg.add(new Option(`${v.vg_name.trim()} · ${Number(v.vg_free).toFixed(1)} GiB livres`,v.vg_name.trim())));
      const ps=$('portalSelect');ps.replaceChildren(new Option(s.storage.portals.length?'Selecione um portal dedicado':'Nenhum portal dedicado ativo',''));s.storage.portals.forEach(p=>ps.add(new Option(`${p.address} · ${p.interface}`,p.address)));
      $('masterState').textContent=s.storage.master_configured?'Senha mestre configurada. Cada operação exigirá autenticação.':'Senha mestre ainda não configurada.';$('masterSetup').hidden=s.storage.master_configured;
      $('servicesList').innerHTML=Object.entries(s.services).map(([k,v])=>`<div><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');$('banner').classList.toggle('ok',!!s.storage.master_configured);$('banner').innerHTML=s.storage.master_configured?'<b>✓ Painel protegido e pronto para configuração</b><span>Discos não são alterados sem revisão, senha mestre e confirmação explícita.</span>':'<b>⚠ Configuração inicial de storage pendente</b><span>Nenhum disco será alterado automaticamente. Revise cada operação antes de confirmar.</span>';
      $('confirmNetwork').hidden=!s.storage.network_pending;
      Object.entries(s.tuning||{}).forEach(([key,value])=>{const ids={'vm.swappiness':'tSwappiness','vm.dirty_ratio':'tDirtyRatio','vm.dirty_background_ratio':'tDirtyBg','net.core.rmem_max':'tRmem','net.core.wmem_max':'tWmem','net.ipv4.tcp_rmem':'tTcpRmem','net.ipv4.tcp_wmem':'tTcpWmem','net.ipv4.tcp_congestion_control':'tTcpCongestion'};const el=$(ids[key]);if(el)el.placeholder='Atual: '+value;});
    }catch(e){if(e.message.includes('Sessão')){showAuth(false);return;}$('health').textContent='Verificação indisponível';$('banner').innerHTML='<b>Inventário temporariamente indisponível</b><span>'+esc(e.message)+'</span>'; }finally{$('refresh').disabled=false;}}
  $('refresh').addEventListener('click',refresh);document.querySelectorAll('[data-refresh]').forEach(b=>b.addEventListener('click',refresh));
  $('saveMaster').addEventListener('click',async()=>{try{await api('storage',{action:'setup_master',password:$('masterNew').value,confirm:$('masterNewConfirm').value});$('masterNew').value='';$('masterNewConfirm').value='';await refresh();}catch(e){$('masterState').textContent=e.message;}});
  function review(plan,kind){pending={...plan,kind};const current=document.querySelector('.view:not([hidden])');if(current)current.appendChild($('operationReview'));$('planDetails').textContent=JSON.stringify(plan.details,null,2)+`\n\nO plano expira em ${plan.expires_in_seconds} segundos. A senha mestre autoriza somente esta operação.`;$('confirmationPhrase').textContent=plan.confirmation;$('confirmationInput').value='';$('masterPassword').value='';$('operationStatus').textContent='';$('operationReview').hidden=false;$('operationReview').scrollIntoView({behavior:'smooth',block:'center'});}
  $('planVg').addEventListener('click',async()=>{try{review(await api('storage',{action:'prepare_vg',serial:$('diskSelect').value}),'vg');}catch(e){$('operationReview').hidden=false;$('operationStatus').textContent=e.message;}});
  $('planLun').addEventListener('click',async()=>{try{review(await api('storage',{action:'prepare_lun',vg:$('vgSelect').value,size_gib:Number($('lunSize').value),iqn:$('targetIqn').value.trim(),initiator:$('initiatorIqn').value.trim(),portal:$('portalSelect').value,chap_user:$('chapUser').value.trim()}),'lun');}catch(e){$('operationReview').hidden=false;$('operationStatus').textContent=e.message;}});
  $('planNetwork').addEventListener('click',async()=>{try{const addresses=$('netAddresses').value.split(/[,\n]/).map(x=>x.trim()).filter(Boolean);const dns=$('netDns').value.split(',').map(x=>x.trim()).filter(Boolean);review(await api('storage',{action:'prepare_network',interface:$('netInterface').value,mode:$('netMode').value,addresses,gateway:$('netGateway').value.trim(),dns}),'network');}catch(e){$('networkStatus').textContent=e.message;}});
  $('planTuning').addEventListener('click',async()=>{const values={};[['vm.swappiness','tSwappiness'],['vm.dirty_ratio','tDirtyRatio'],['vm.dirty_background_ratio','tDirtyBg'],['net.core.rmem_max','tRmem'],['net.core.wmem_max','tWmem'],['net.ipv4.tcp_rmem','tTcpRmem'],['net.ipv4.tcp_wmem','tTcpWmem'],['net.ipv4.tcp_congestion_control','tTcpCongestion']].forEach(([k,id])=>{const v=$(id).value.trim();if(v)values[k]=v;});try{review(await api('storage',{action:'prepare_tuning',values}),'tuning');}catch(e){$('tuningStatus').textContent=e.message;}});
  $('confirmNetwork').addEventListener('click',async()=>{try{const result=await api('storage',{action:'confirm_network'});$('networkStatus').textContent=result.message;$('confirmNetwork').hidden=true;}catch(e){$('networkStatus').textContent=e.message;}});
  $('cancelPlan').addEventListener('click',()=>{pending=null;$('masterPassword').value='';$('chapPassword').value='';$('operationReview').hidden=true;});
  $('executePlan').addEventListener('click',async()=>{if(!pending)return;const kind=pending.kind;const b=$('executePlan');b.disabled=true;try{const req={action:'execute',token:pending.token,plan_hash:pending.plan_hash,confirmation:$('confirmationInput').value,master_password:$('masterPassword').value};if(kind==='lun')req.chap_password=$('chapPassword').value;const r=await api('storage',req);$('operationStatus').textContent=r.message||'Operação concluída.';pending=null;$('masterPassword').value='';$('chapPassword').value='';if(kind==='network')$('networkStatus').textContent=r.message;await refresh();}catch(e){$('operationStatus').textContent=e.message;}finally{b.disabled=false;$('masterPassword').value='';$('chapPassword').value='';}});
  start();setInterval(()=>{if(!$('app').hidden)refresh();},60000);
})();
