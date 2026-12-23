/* Clean operational model: Fusion baselines, two cutting overrides, one travel override. */
(()=>{
 'use strict';
 const finite=n=>typeof n==='number'&&Number.isFinite(n),positive=n=>finite(n)&&n>0;
 function metrics({rpm,feed,diameter,flutes,spindlePercent=100,chipPercent=100,actualRpm}){
  const targetRpm=positive(rpm)?rpm*spindlePercent/100:null;
  const fusionChip=positive(feed)&&positive(rpm)&&positive(flutes)?feed/rpm/flutes:null;
  const targetChip=positive(fusionChip)?fusionChip*chipPercent/100:null;
  const effectiveRpm=positive(actualRpm)?actualRpm:targetRpm;
  const motionFeed=positive(targetChip)&&positive(effectiveRpm)&&positive(flutes)?targetChip*effectiveRpm*flutes:null;
  const surfaceSpeed=positive(diameter)&&positive(effectiveRpm)?Math.PI*diameter*effectiveRpm/1000:null;
  return {targetRpm,fusionChip,targetChip,motionFeed,surfaceSpeed};
 }
 if(typeof module!=='undefined'&&module.exports){module.exports={metrics};return;}
 function boot(){
  const ui=window.PendantUI;if(!ui){setTimeout(boot,100);return;}
  if(window.CncOperationMounted)return;window.CncOperationMounted=true;
  const $=s=>document.querySelector(s),el=ui.el;
  const unavailable={state:'unavailable',spindle_mode:'cnc',spindle_override_percent:100,chip_load_override_percent:100,rapid_override_percent:100,actual_rpm:null,target_rpm:null,programmed_rpm:null,temperature:null,temperature_limit:75,telemetry_age:null,warning:null,can_start:false,can_stop:false,job_state:'unknown'};
  let status={...unavailable},dialog=null,polling=false;
  window.CncSpindleStatus=()=>status;
  const fmt=(n,d=0)=>finite(n)?n.toLocaleString(undefined,{minimumFractionDigits:d,maximumFractionDigits:d}):'—';
  function fusion(){
   const c=window.CncRunUI?.current,meta=c?.op?.meta||{},tool=meta.tool||c?.stage?.tool||{},geometry=tool.geometry||{};
   return {rpm:Number(meta.rpm??c?.stage?.rpm),feed:Number(meta.feed_mm_min),diameter:Number(geometry.DC),flutes:Number(geometry.NOF??geometry.NT),tool,operation:c?.op?.name||''};
  }
  function snapshot(){const f=fusion();return {...f,...metrics({...f,spindlePercent:status.spindle_override_percent||100,chipPercent:status.chip_load_override_percent||100,actualRpm:status.actual_rpm})};}
  async function api(action,body={}){const result=await ui.api('/machine/cnc_spindle/'+action,'POST',body);await poll();return result;}
  async function applyTravel(value){if(!finite(value)||value<20||value>100)throw Error('Travel override must be 20–100%.');await ui.api('/printer/gcode/script','POST',{script:'M220 S'+Math.round(value)});await poll();}
  function percentField(label,value){const row=el('label',label,'dialog-field'),input=el('input');input.type='number';input.min='20';input.max='120';input.step='1';input.value=String(Math.round(value||100));row.append(input);return {row,input};}
  function open(){
   if(dialog?.open)return;const m=ui.modal('Operation controls');dialog=m.dialog;dialog.classList.add('cnc-operation-dialog');
   const summary=el('div',undefined,'cnc-operation-summary');summary.dataset.operationSummary='true';m.insert(summary);
   const mode=el('fieldset',undefined,'cnc-spindle-mode');mode.append(el('legend','Spindle'));for(const [value,label] of [['cnc','CNC spindle'],['manual','Manual spindle']]){const line=el('label'),radio=el('input');radio.type='radio';radio.name='cnc-spindle-mode';radio.value=value;radio.checked=status.spindle_mode===value;radio.disabled=status.job_state==='printing';line.append(radio,document.createTextNode(label));mode.append(line);}m.insert(mode);
   const spindle=percentField('RPM override (%)',status.spindle_override_percent),chip=percentField('Feed per tooth (%)',status.chip_load_override_percent);chip.input.max=String(status.maximum_chip_load_override_percent||150);spindle.input.dataset.operationSpindle='true';chip.input.dataset.operationChip='true';m.insert(spindle.row);m.insert(chip.row);
   const travel=percentField('Travel speed (%)',status.rapid_override_percent);travel.input.max='100';travel.input.dataset.operationTravel='true';m.insert(travel.row);
   const confirm=el('label',undefined,'cnc-operation-confirm'),check=el('input');check.type='checkbox';confirm.append(check,document.createTextNode(' Confirm values above 100%'));m.insert(confirm);
   m.add('Apply',async()=>{const sp=Number(spindle.input.value),ch=Number(chip.input.value),tr=Number(travel.input.value);const chipMax=status.maximum_chip_load_override_percent||150;if(!finite(sp)||sp<20||sp>120)throw Error('RPM override must be 20–120%.');if(!finite(ch)||ch<20||ch>chipMax)throw Error('Feed per tooth must be 20–'+chipMax+'%.');if((sp>100||ch>100)&&!check.checked)throw Error('Confirm values above 100%.');const selected=dialog.querySelector('input[name=cnc-spindle-mode]:checked')?.value||status.spindle_mode;if(selected!==status.spindle_mode)await api('mode',{mode:selected});await api('override',{spindle_percent:sp,chip_percent:ch,confirm:ch>100?'HIGHER_CHIP_LOAD':''});await applyTravel(tr);});
   const pause=m.add('Pause job safely',()=>api('pause_spindle'));pause.dataset.operationPause='true';
   const stop=m.add('Stop spindle',async()=>{if(status.job_state==='printing')throw Error('Pause the job before stopping the spindle.');await api('stop');});stop.dataset.operationStop='true';
   dialog.addEventListener('close',()=>dialog=null);paint();
  }
  function mount(){
   const old=$('#lowrider-feed-factor');if(old)old.hidden=true;
   document.querySelectorAll('.cnc-chip-button,#pendant-spindle-stop').forEach(n=>n.remove());
   const router=$('#pendant-jog-router .cnc-router-button,#pendant-spindle');if(router){router.id='pendant-spindle';router.disabled=false;if(router.dataset.operationWired!=='true'){router.addEventListener('click',open);router.dataset.operationWired='true';}}
   const host=$('#pendant-running-job');if(host&&!$('#cnc-operation-running')){const panel=el('div',undefined,'cnc-operation-running');panel.id='cnc-operation-running';for(const key of ['rpm','chip','motion','travel']){const b=el('button');b.type='button';b.dataset.operationCell=key;b.addEventListener('click',open);panel.append(b);}host.prepend(panel);}
  }
  function paint(){
   mount();const f=snapshot(),button=$('#pendant-spindle'),mode=status.spindle_mode==='manual'?'Manual spindle':'CNC spindle';
   if(button){const rpm=positive(status.actual_rpm)?fmt(status.actual_rpm):positive(status.target_rpm)?fmt(status.target_rpm):'Off';button.textContent=mode+' · '+rpm+(rpm==='Off'?'':' RPM');button.dataset.state=status.state;button.title='Open spindle and operation controls';}
   const values={rpm:'Fusion '+fmt(f.rpm)+'\nTarget '+fmt(f.targetRpm)+' · Actual '+fmt(status.actual_rpm)+' RPM',chip:'Fusion '+fmt(f.fusionChip,4)+'\nSelected '+fmt(f.targetChip,4)+' mm/tooth',motion:'Feed '+fmt(f.motionFeed)+' mm/min\nSurface '+fmt(f.surfaceSpeed)+' m/min',travel:'Travel '+fmt(status.rapid_override_percent||100)+'%\n'+(status.warning||status.state||'')};
   for(const [key,value] of Object.entries(values)){const n=$('[data-operation-cell='+key+']');if(n)n.textContent=value;}
   if(!dialog?.open)return;const box=dialog.querySelector('[data-operation-summary]');box.replaceChildren();for(const [label,value] of [['Fusion RPM',fmt(f.rpm)+' RPM'],['Target / actual',fmt(f.targetRpm)+' / '+fmt(status.actual_rpm)+' RPM'],['Fusion / selected chip',fmt(f.fusionChip,4)+' / '+fmt(f.targetChip,4)+' mm/tooth'],['Motion / surface speed',fmt(f.motionFeed)+' mm/min / '+fmt(f.surfaceSpeed)+' m/min'],['Telemetry',finite(status.telemetry_age)?fmt(status.telemetry_age,1)+' s old':'Unavailable'],['ESC temperature',finite(status.temperature)?fmt(status.temperature)+' / '+fmt(status.temperature_limit)+' °C':'Unavailable']]){const row=el('div');row.append(el('strong',label),el('span',value));box.append(row);}if(status.warning)box.append(el('p',status.warning,'cnc-operation-warning'));
   const pause=dialog.querySelector('[data-operation-pause]'),stop=dialog.querySelector('[data-operation-stop]');if(pause)pause.disabled=!['printing','paused'].includes(status.job_state);if(stop)stop.disabled=!status.can_stop||status.job_state==='printing';
  }
  async function poll(){if(polling)return;polling=true;try{status=await ui.api('/machine/cnc_spindle/status');}catch(_){status={...unavailable};}finally{polling=false;paint();}}
  setInterval(poll,1000);new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});poll();
 }
 boot();
})();
