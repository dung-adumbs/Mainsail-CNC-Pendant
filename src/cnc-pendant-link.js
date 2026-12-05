/* Responsive dashboard host. The standalone pendant and native panels stay available. */
(() => {
  let queued=false, panel=null, hiddenNative=null, timer=null, desktop=false;
  const style=document.createElement('style');style.textContent=`
    #cnc-dashboard-panel{background:#222;color:#eee;border-radius:6px;margin-bottom:24px;overflow:hidden;width:100%}
    #cnc-dashboard-panel .cnc-dashboard-heading{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 12px;font:16px Arial,sans-serif}
    #cnc-dashboard-panel .cnc-dashboard-heading strong{flex:1}
    #cnc-dashboard-panel button,#cnc-dashboard-panel a{font:14px Arial,sans-serif;color:#b4d9fa;background:transparent;border:1px solid #666;border-radius:4px;padding:6px 9px;text-decoration:none;cursor:pointer}
    #cnc-dashboard-panel iframe{display:block;border:0;width:100%;height:860px;background:#171717}
    .cnc-native-dashboard-hidden{display:none!important}
    #cnc-dashboard-panel [hidden]{display:none!important}
    #cnc-dashboard-notice{padding:8px 12px;font-size:14px}
    @media(max-width:599px){#cnc-dashboard-panel{margin-bottom:12px}#cnc-dashboard-panel iframe{height:860px}}

    html.cnc-desktop-shell #cnc-dashboard-panel{margin-bottom:0}
    html.cnc-desktop-shell .topbar{width:var(--cnc-sidebar-width,220px)!important;left:0!important;right:auto!important;height:auto!important;z-index:7!important}
    html.cnc-desktop-shell .topbar>.v-toolbar__content{display:grid;grid-template-columns:repeat(3,1fr);height:auto!important;gap:4px;padding:6px}
    html.cnc-desktop-shell .topbar .v-app-bar__nav-icon,html.cnc-desktop-shell .topbar .upload-and-start-button,html.cnc-desktop-shell .topbar .spacer{display:none!important}
    html.cnc-desktop-shell .topbar .v-toolbar__content>a{grid-column:1;justify-self:center}
    html.cnc-desktop-shell .topbar .v-toolbar__title{grid-column:2/span 2;font-size:17px;padding:0!important;margin:0!important}
    html.cnc-desktop-shell .topbar .emergency-button{grid-column:1/-1;width:100%;min-height:36px;background:#a71919;color:white!important}
    html.cnc-desktop-shell .topbar .v-toolbar__content>.v-menu{display:none}
    html.cnc-desktop-shell .v-navigation-drawer{top:0!important;max-height:100vh!important;transform:translateX(0)!important}
    html.cnc-desktop-shell .v-navigation-drawer__content{padding-top:var(--cnc-sidebar-header-height,140px)}
    html.cnc-desktop-shell .v-main{padding-top:0!important;padding-left:var(--cnc-sidebar-width,220px)!important}
    html.cnc-desktop-shell #page-container{padding-top:8px!important;padding-bottom:0!important}
  `;document.head.append(style);
  function setShell(on){document.documentElement.classList.toggle('cnc-desktop-shell',on);if(on){const drawer=document.querySelector('.v-navigation-drawer'),header=document.querySelector('header.topbar');document.documentElement.style.setProperty('--cnc-sidebar-width',(parseFloat(drawer?.style.width)||220)+'px');if(header)document.documentElement.style.setProperty('--cnc-sidebar-header-height',(header.getBoundingClientRect().height+6)+'px');}}
  function showNative(){setShell(false);if(hiddenNative){hiddenNative.classList.remove('cnc-native-dashboard-hidden');hiddenNative=null;}}
  function fitHeight(){if(!desktop||!panel)return;const frame=panel.querySelector('iframe');if(frame)frame.style.height=Math.max(440,innerHeight-panel.getBoundingClientRect().top-12)+'px';}
  function destroy(){clearTimeout(timer);showNative();panel?.dispatchEvent(new Event("cnc-dashboard-destroy"));panel?.remove();panel=null;}
  function mount(){
    const dashboard=Array.from(document.querySelectorAll('a')).find(a=>a.getAttribute('href')==='/'&&/dashboard/i.test(a.textContent));
    if(dashboard&&!document.getElementById('cnc-pendant-navigation')){
      const link=dashboard.cloneNode(true);link.id='cnc-pendant-navigation';link.href='/cnc-pendant.html';link.classList.remove('v-list-item--active','v-list-item--exact-active');link.removeAttribute('aria-current');link.removeAttribute('aria-selected');(link.querySelector('.v-list-item__title')||link).textContent='CNC Pendant';link.setAttribute('aria-label','CNC Pendant');link.addEventListener('click',event=>{event.preventDefault();event.stopImmediatePropagation();location.assign('/cnc-pendant.html');});dashboard.after(link);
    }
    if(dashboard&&!document.getElementById('cnc-standard-navigation')){const link=dashboard.cloneNode(true);link.id='cnc-standard-navigation';link.href='/?standard=1';link.classList.remove('v-list-item--active','v-list-item--exact-active');(link.querySelector('.v-list-item__title')||link).textContent='Standard dashboard';link.addEventListener('click',event=>{event.preventDefault();event.stopImmediatePropagation();location.assign('/?standard=1');});document.getElementById('cnc-pendant-navigation')?.after(link);}
    if(location.pathname!=='/'||new URLSearchParams(location.search).get('standard')==='1'){if(panel)destroy();return;}
    const machine=document.querySelector('.machine-settings-panel'),column=machine?.closest('.col');
    if(!column)return;
    const wide=matchMedia('(min-width:1200px)').matches,row=column.parentElement;
    if(panel?.isConnected&&desktop===wide){if(desktop){if(panel.nextElementSibling!==row)row.before(panel);fitHeight();}else if(panel.parentElement!==column)column.prepend(panel);return;}
    if(panel)destroy();desktop=wide;
    panel=document.createElement('section');panel.id='cnc-dashboard-panel';panel.setAttribute('aria-label','CNC Pendant dashboard panel');
    const heading=document.createElement('div');heading.className='cnc-dashboard-heading';
    const title=document.createElement('strong');title.textContent='CNC Pendant';
    const link=document.createElement('a');link.href='/cnc-pendant.html';link.textContent='Open full pendant';
    const toggle=document.createElement('button');toggle.textContent=desktop?'Standard dashboard':'Standard job panel';toggle.type='button';toggle.setAttribute('aria-pressed','false');
    const notice=document.createElement('div');notice.id='cnc-dashboard-notice';notice.textContent='Loading pendant…';notice.setAttribute('role','status');
    const frame=document.createElement('iframe');frame.title='CNC Pendant';frame.src='/cnc-pendant.html?embedded=1'+(desktop?'&workspace=1':'');frame.allow='fullscreen';
    let standard=false,ready=false;
    const native=()=>desktop?row:document.querySelector('.status-panel');
    const apply=()=>{showNative();setShell(ready&&!standard&&desktop);if(ready&&!standard){const status=native();if(status){hiddenNative=status;status.classList.add('cnc-native-dashboard-hidden');}}toggle.setAttribute('aria-pressed',String(standard));toggle.textContent=desktop?(standard?'Hide standard dashboard':'Standard dashboard'):(standard?'Hide standard job panel':'Standard job panel');};
    toggle.addEventListener('click',()=>{standard=!standard;apply();});
    const receive=event=>{if(event.origin!==location.origin||event.source!==frame.contentWindow||event.data?.type!=='cnc-pendant-ready')return;ready=true;notice.hidden=true;clearTimeout(timer);apply();fitHeight();};
    window.addEventListener('message',receive);
    frame.addEventListener('load',()=>{try{if(frame.contentDocument?.querySelector(desktop?'#cnc-workspace [data-docked=console]':'#pendant-live-state')){ready=true;notice.hidden=true;clearTimeout(timer);apply();fitHeight();}}catch(_){}});
    frame.addEventListener('error',()=>{ready=false;showNative();notice.hidden=false;notice.textContent='Pendant unavailable. Standard job panel remains available; use Open full pendant to retry.';});
    timer=setTimeout(()=>{if(!ready){showNative();notice.textContent='Pendant is taking longer to load. The standard job panel remains available.';}},15000);
    heading.append(title,link,toggle);panel.append(heading,notice,frame);if(desktop)row.before(panel);else column.prepend(panel);
    if(desktop){heading.hidden=true;fitHeight();}
    panel.addEventListener('cnc-dashboard-destroy',()=>window.removeEventListener('message',receive),{once:true});
  }
  function schedule(){if(queued)return;queued=true;requestAnimationFrame(()=>{queued=false;mount();});}
  new MutationObserver(schedule).observe(document.documentElement,{childList:true,subtree:true});window.addEventListener('popstate',schedule);window.addEventListener('resize',schedule);mount();
})();

/* Retired standard-dashboard spindle card. Pendant owns the operator workflow. */
(() => {
  if (window.CncEscTelemetryMounted) return;
  window.CncEscTelemetryMounted = true;
  return;
  const css=document.createElement('style');css.textContent=`
    #cnc-esc-telemetry{background:#222;color:#eee;border-radius:6px;margin-bottom:12px;padding:9px 10px;font:14px Arial,sans-serif}
    #cnc-esc-telemetry h3{margin:0 0 2px;font-size:16px}
    #cnc-esc-telemetry .cnc-esc-subtitle{margin:0 0 7px;color:#aaa;font-size:11px}
    #cnc-esc-telemetry .cnc-esc-controls{display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin-bottom:6px}
    #cnc-esc-telemetry .cnc-esc-controls input[type=number]{width:100px;background:#111;color:#fff;border:1px solid #666;border-radius:4px;padding:6px}
    #cnc-esc-telemetry .cnc-esc-control-row{display:grid;grid-template-columns:120px minmax(180px,1fr) 92px 38px;align-items:center;gap:7px;width:100%;margin-bottom:5px}
    #cnc-esc-telemetry .cnc-esc-control-row input[type=range]{width:100%}
    #cnc-esc-telemetry .cnc-esc-actions{display:flex;align-items:center;gap:7px;flex-wrap:wrap;width:100%}
    @media(max-width:599px){#cnc-esc-telemetry .cnc-esc-control-row{grid-template-columns:110px 1fr 90px 35px}}
    #cnc-esc-telemetry button{background:#333;color:#fff;border:1px solid #777;border-radius:4px;padding:6px 10px;cursor:pointer}
    #cnc-esc-telemetry button:disabled{opacity:.45;cursor:not-allowed}#cnc-esc-telemetry .cnc-esc-off{border-color:#e06b6b;color:#ffb5b5}
    #cnc-esc-telemetry .cnc-esc-clear{display:flex;align-items:center;gap:5px;white-space:nowrap}
    #cnc-esc-telemetry .cnc-esc-frequency{color:#aaa;margin-left:3px;font-size:12px}
    #cnc-esc-telemetry .cnc-esc-command{min-height:1.1em;margin:0 0 4px;color:#bbb;font-size:12px}
    #cnc-esc-telemetry .cnc-esc-state{margin-bottom:5px;color:#bbb;font-size:12px}
    #cnc-esc-telemetry .cnc-esc-values{display:grid;grid-template-columns:repeat(2,minmax(120px,1fr));gap:4px 12px}
    #cnc-esc-telemetry .cnc-esc-value{display:flex;justify-content:space-between;gap:10px;border-bottom:1px solid #3c3c3c;padding-bottom:2px}
    #cnc-esc-telemetry strong{font-weight:600}#cnc-esc-telemetry [data-state=running],#cnc-esc-telemetry [data-state=adjusting]{color:#71d28b}#cnc-esc-telemetry [data-state=fault],#cnc-esc-telemetry [data-state=error]{color:#ff7878}#cnc-esc-telemetry [data-state=stopped]{color:#b7c8d8}
  `;document.head.append(css);
  let card=null,busy=false;
  const finite=v=>typeof v==='number'&&Number.isFinite(v);
  const show=(v,suffix,digits=0)=>finite(v)?v.toFixed(digits)+' '+suffix:'—';
  const rpmMap=[[2700,1200],[4400,1250],[5600,1300],[6750,1350],[7900,1400],[9150,1450],[10400,1500],[11750,1550],[12950,1600],[14000,1650],[15000,1700],[16000,1750],[17100,1800],[18000,1850],[19000,1900],[19900,1950],[20700,2000]];
  const interpolate=(value,inputIndex,outputIndex)=>{const first=rpmMap[0],last=rpmMap[rpmMap.length-1];if(value<=first[inputIndex])return first[outputIndex];if(value>=last[inputIndex])return last[outputIndex];for(let i=1;i<rpmMap.length;i++){const low=rpmMap[i-1],high=rpmMap[i];if(value<=high[inputIndex])return low[outputIndex]+(value-low[inputIndex])*(high[outputIndex]-low[outputIndex])/(high[inputIndex]-low[inputIndex]);}return last[outputIndex];};
  const rpmToPwm=rpm=>interpolate(rpm,0,1),pwmToRpm=pwm=>interpolate(pwm,1,0);
  function mount(){
    if(card?.isConnected)return;
    const panelColumns=[...new Set([...document.querySelectorAll('#content .v-card')].map(panel=>panel.closest('.col')).filter(Boolean))]
      .filter(column=>{const box=column.getBoundingClientRect();return box.width>0&&box.height>0;});
    if(!panelColumns.length)return;
    const viewportCenter=innerWidth/2;
    panelColumns.sort((left,right)=>{const a=left.getBoundingClientRect(),b=right.getBoundingClientRect();return b.width-a.width||Math.abs((a.left+a.right)/2-viewportCenter)-Math.abs((b.left+b.right)/2-viewportCenter);});
    const column=panelColumns[0];
    card=document.createElement('section');card.id='cnc-esc-telemetry';card.setAttribute('aria-label','AM32 PWM and telemetry');
    card.innerHTML='<h3>AM32 Spindle</h3><p class="cnc-esc-subtitle">Pi hardware PWM — direct closed-loop RPM feedback</p><div class="cnc-esc-controls"><label class="cnc-esc-control-row"><strong>RPM target / actual</strong><input class="cnc-rpm-range" type="range" min="3000" max="20700" step="100" value="10000"><input class="cnc-rpm-number" aria-label="RPM target or actual RPM" type="number" min="3000" max="20700" step="100" value="10000"><span>RPM</span></label><label class="cnc-esc-control-row"><strong>PWM output / direct</strong><input class="cnc-pwm-range" type="range" min="1020" max="2000" step="1" value="1484"><input class="cnc-pwm-number" aria-label="PWM output or direct PWM pulse" type="number" min="1020" max="2000" step="1" value="1484"><span>µs</span></label><div class="cnc-esc-actions"><label class="cnc-esc-clear"><input type="checkbox"> Router clear <span class="cnc-esc-frequency">100 Hz</span></label><button class="cnc-esc-set" type="button" disabled>Start / set RPM</button><button class="cnc-esc-hold" type="button" disabled>Hold direct PWM</button><button class="cnc-esc-off" type="button">STOP — 1000 µs</button></div></div><div class="cnc-esc-command" role="status"></div><div class="cnc-esc-state" role="status">Connecting…</div><div class="cnc-esc-values"></div>';
    const rpmRange=card.querySelector('.cnc-rpm-range'),rpmNumber=card.querySelector('.cnc-rpm-number'),pwmRange=card.querySelector('.cnc-pwm-range'),pwmNumber=card.querySelector('.cnc-pwm-number'),clear=card.querySelector('.cnc-esc-clear input'),set=card.querySelector('.cnc-esc-set'),hold=card.querySelector('.cnc-esc-hold'),off=card.querySelector('.cnc-esc-off'),command=card.querySelector('.cnc-esc-command');
    const syncFromRpm=value=>{const rpm=Math.max(3000,Math.min(20700,Number(value)||3000)),pwm=Math.round(rpmToPwm(rpm));rpmRange.value=rpmNumber.value=Math.round(rpm);pwmRange.value=pwmNumber.value=pwm;};
    const syncFromPwm=value=>{const pwm=Math.max(1020,Math.min(2000,Number(value)||1020)),rpm=Math.round(pwmToRpm(pwm)/100)*100;pwmRange.value=pwmNumber.value=Math.round(pwm);rpmRange.value=rpmNumber.value=Math.max(3000,rpm);};
    rpmRange.addEventListener('input',()=>syncFromRpm(rpmRange.value));rpmNumber.addEventListener('input',()=>syncFromRpm(rpmNumber.value));pwmRange.addEventListener('input',()=>syncFromPwm(pwmRange.value));pwmNumber.addEventListener('input',()=>syncFromPwm(pwmNumber.value));syncFromRpm(10000);
    clear.addEventListener('change',()=>{set.disabled=hold.disabled=!clear.checked;});
    const send=async(path,body)=>{command.textContent='Sending…';set.disabled=hold.disabled=off.disabled=true;try{const response=await fetch(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body||{})});if(!response.ok){let detail=await response.text();try{detail=JSON.parse(detail).error?.message||detail;}catch(_){}throw Error(detail||'Command rejected');}const result=(await response.json()).result||{};command.textContent=result.message||'Command accepted.';paint(result);}catch(error){command.textContent=error.message;}finally{off.disabled=false;set.disabled=hold.disabled=!clear.checked;}};
    set.addEventListener('click',()=>send('/machine/cnc_spindle/start',{target_rpm:String(Math.round(Number(rpmNumber.value)))}));
    hold.addEventListener('click',()=>send('/machine/cnc_spindle/pulse',{pulse_us:String(Math.round(Number(pwmNumber.value))),confirm:'ROUTER_CLEAR'}));
    off.addEventListener('click',()=>{clear.checked=false;send('/machine/cnc_spindle/stop');});
    // Put spindle controls at the top of the widest visible dashboard column;
    // center proximity breaks a tie between equal-width columns.
    column.prepend(card);
    paint({state:'stale',message:'Connecting to telemetry…',stale:true});
  }
  function paint(s){mount();if(!card)return;const state=card.querySelector('.cnc-esc-state');state.textContent=(s.state?s.state.toUpperCase()+': ':'')+(s.message||'Telemetry unavailable')+(s.fault?' — '+s.fault:'');state.dataset.state=s.fault?'fault':(s.state||'stale');const amp=finite(s.current)?show(s.current,'A',2):finite(s.current_raw)?show(s.current_raw,'A telemetry',2):'—';const volts=show(s.voltage,'V',2)+(finite(s.voltage_adc_raw)?' · ADC '+s.voltage_adc_raw.toFixed(0):'');const temperature=finite(s.temperature)&&finite(s.temperature_limit)?s.temperature.toFixed(0)+' / '+s.temperature_limit.toFixed(0)+' °C':show(s.temperature,'°C',0);const rows=[['Actual RPM',show(s.actual_rpm,'RPM',0)],['Voltage',volts],['Current',amp],['ESC temp / max',temperature],['Telemetry age',show(s.telemetry_age,'s',2)]];const values=card.querySelector('.cnc-esc-values');values.replaceChildren();for(const [label,value] of rows){const row=document.createElement('div');row.className='cnc-esc-value';const strong=document.createElement('strong'),span=document.createElement('span');strong.textContent=label;span.textContent=value;row.append(strong,span);values.append(row);}const pwmNumber=card.querySelector('.cnc-pwm-number'),pwmRange=card.querySelector('.cnc-pwm-range');if(document.activeElement!==pwmNumber&&document.activeElement!==pwmRange&&finite(s.pwm_us)){const live=String(Math.round(s.pwm_us));pwmNumber.value=live;pwmRange.value=live;}const rpmNumber=card.querySelector('.cnc-rpm-number'),rpmRange=card.querySelector('.cnc-rpm-range'),shownRpm=s.control_mode==='direct_pwm'?s.actual_rpm:s.target_rpm;if(document.activeElement!==rpmNumber&&document.activeElement!==rpmRange&&finite(shownRpm)&&shownRpm>0){const live=String(Math.round(shownRpm));rpmNumber.value=live;rpmRange.value=live;}}
  async function poll(){if(busy)return;busy=true;try{const response=await fetch('/machine/cnc_spindle/status',{cache:'no-store'});if(!response.ok)throw Error('Spindle controller unavailable');paint((await response.json()).result||{});}catch(error){paint({state:'error',message:error.message,stale:true});}finally{busy=false;}}
  new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});mount();poll();setInterval(poll,1000);
})();
