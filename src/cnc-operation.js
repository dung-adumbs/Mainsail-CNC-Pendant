/* Clean operational model: Fusion baselines, two cutting overrides, one travel override.
   Spindle control: RPM (typed in thousands, 15.3 = 15,300) and percent are linked. In a job the
   percent is of the programmed (Fusion) RPM and sets the RPM override; with no job it is of the
   maximum RPM and Start/Set/Stop drive the spindle directly. */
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
 // "15.3" -> 15300, "15.25" -> 15250, "15300" -> 15300. Numbers below 100 are thousands.
 function parseRpm(text){
  const raw=String(text??'').trim().replace(/,/g,'').replace(/\s*(k|krpm|rpm)$/i,'');
  if(!/^\d+(\.\d+)?$/.test(raw))return null;
  const n=Number(raw),rpm=n<100?n*1000:n;
  return finite(rpm)&&rpm>0?Math.round(rpm):null;
 }
 const kRpm=rpm=>finite(rpm)?String(Number((rpm/1000).toFixed(2))):'';
 const percentOf=(rpm,base)=>positive(rpm)&&positive(base)?Math.round(rpm/base*1000)/10:null;
 const rpmOf=(percent,base)=>finite(percent)&&positive(base)?Math.round(base*percent/100):null;
 if(typeof module!=='undefined'&&module.exports){module.exports={metrics,parseRpm,kRpm,percentOf,rpmOf};return;}
 function boot(){
  const ui=window.PendantUI;if(!ui){setTimeout(boot,100);return;}
  if(window.CncOperationMounted)return;window.CncOperationMounted=true;
  const $=s=>document.querySelector(s),el=ui.el;
  const unavailable={state:'unavailable',spindle_mode:'cnc',spindle_override_percent:100,chip_load_override_percent:100,rapid_override_percent:100,actual_rpm:null,target_rpm:null,programmed_rpm:null,temperature:null,temperature_limit:75,telemetry_age:null,warning:null,can_start:false,can_stop:false,job_state:'unknown'};
  let status={...unavailable},dialog=null,polling=false,activeControl=null,battery=null;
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
   const control=spindleControl();m.insert(control.box);
   const chip=percentField('Feed per tooth (%)',status.chip_load_override_percent);chip.input.max=String(status.maximum_chip_load_override_percent||150);chip.input.dataset.operationChip='true';m.insert(chip.row);
   const travel=percentField('Travel speed (%)',status.rapid_override_percent);travel.input.max='100';travel.input.dataset.operationTravel='true';m.insert(travel.row);
   const confirm=el('label',undefined,'cnc-operation-confirm'),check=el('input');check.type='checkbox';confirm.append(check,document.createTextNode(' Confirm values above 100%'));m.insert(confirm);
   const manual=m.add('Start spindle',()=>control.startOrSet(m));manual.dataset.operationManual='true';
   m.add('Apply overrides',async()=>{const sp=inJob()?control.percent():Number(status.spindle_override_percent||100),ch=Number(chip.input.value),tr=Number(travel.input.value);const chipMax=status.maximum_chip_load_override_percent||150;if(!finite(sp)||sp<20||sp>120)throw Error('RPM override must be 20–120%.');if(!finite(ch)||ch<20||ch>chipMax)throw Error('Feed per tooth must be 20–'+chipMax+'%.');if((sp>100||ch>100)&&!check.checked)throw Error('Confirm values above 100%.');const selected=dialog.querySelector('input[name=cnc-spindle-mode]:checked')?.value||status.spindle_mode;if(selected!==status.spindle_mode)await api('mode',{mode:selected});await api('override',{spindle_percent:sp,chip_percent:ch,confirm:ch>100?'HIGHER_CHIP_LOAD':''});await applyTravel(tr);});
   const pause=m.add('Pause job safely',()=>api('pause_spindle'));pause.dataset.operationPause='true';
   const stop=m.add('Stop spindle',async()=>{if(status.job_state==='printing')throw Error('Pause the job before stopping the spindle.');await api('stop');m.feedback.textContent='Neutral sent; the spindle coasts to a stop.';});stop.dataset.operationStop='true';
   dialog.addEventListener('close',()=>{dialog=null;activeControl=null;});activeControl=control;paint();control.fill();
  }
  const inJob=()=>['printing','paused'].includes(status.job_state);
  const spinning=()=>positive(status.target_rpm)||positive(status.actual_rpm);
  function base(){if(inJob()){const programmed=positive(status.programmed_rpm)?status.programmed_rpm:fusion().rpm;return positive(programmed)?programmed:null;}return positive(status.maximum_rpm)?status.maximum_rpm:20700;}
  function spindleControl(){
   const box=el('fieldset',undefined,'cnc-rpm-control');box.append(el('legend','Spindle speed'));
   const row=el('div',undefined,'cnc-rpm-fields'),rpmLabel=el('label','RPM (thousands)','dialog-field'),rpm=el('input'),pctLabel=el('label','%','dialog-field'),pct=el('input');
   rpm.type='text';rpm.inputMode='decimal';rpm.placeholder='15.3';rpm.dataset.operationRpm='true';rpm.setAttribute('aria-label','Spindle RPM in thousands');
   pct.type='number';pct.step='0.5';pct.inputMode='decimal';pct.dataset.operationSpindle='true';pct.setAttribute('aria-label','Spindle percent');
   rpmLabel.append(rpm);pctLabel.append(pct);row.append(rpmLabel,pctLabel);box.append(row);
   const shown=el('p',undefined,'cnc-rpm-shown'),hint=el('p',undefined,'cnc-rpm-hint');box.append(shown);
   const steps=el('div',undefined,'cnc-rpm-steps');for(const d of [-1000,-250,250,1000]){const b=el('button',(d>0?'+':'−')+(Math.abs(d)>=1000?Math.abs(d)/1000+'k':Math.abs(d)));b.type='button';b.addEventListener('click',()=>stepBy(d));steps.append(b);}box.append(steps,hint);
   const confirmRow=el('label',undefined,'cnc-operation-confirm'),clear=el('input');clear.type='checkbox';clear.dataset.operationClear='true';confirmRow.append(clear,document.createTextNode(' Cutter clear and router secure — OK to start'));box.append(confirmRow);
   let value=null,filledFor=null;
   const limits=()=>({min:status.minimum_rpm||2700,max:status.maximum_rpm||20700});
   function show(fromPercent){const b=base();if(!fromPercent)pct.value=finite(percentOf(value,b))?String(percentOf(value,b)):'';else rpm.value=kRpm(value);shown.textContent=finite(value)?fmt(value)+' RPM'+(b?' · '+fmt(percentOf(value,b),1)+'% of '+(inJob()?'Fusion '+fmt(b):'max '+fmt(b)):''):'Enter RPM in thousands (15.3 = 15,300) or a percentage.';}
   function fill(){filledFor=inJob();const b=base();value=inJob()?rpmOf(status.spindle_override_percent||100,b):(positive(status.target_rpm)?status.target_rpm:(value??10000));rpm.value=kRpm(value);show(false);
    pct.min=inJob()?'20':'';pct.max=inJob()?String(status.maximum_spindle_override_percent||120):'100';
    hint.textContent=inJob()?'In a job: % of the Fusion RPM (20–'+(status.maximum_spindle_override_percent||120)+'%). Apply overrides to use it.':'No job: % of maximum RPM. Range '+fmt(limits().min)+'–'+fmt(limits().max)+' RPM.';
    confirmRow.hidden=inJob()||spinning();paintButtons();}
   rpm.addEventListener('input',()=>{value=parseRpm(rpm.value);show(false);});
   pct.addEventListener('input',()=>{value=rpmOf(Number(pct.value),base());show(true);});
   async function stepBy(d){const {min,max}=limits();value=Math.min(max,Math.max(min,(value||(positive(status.target_rpm)?status.target_rpm:10000))+d));rpm.value=kRpm(value);show(false);
    if(!inJob()&&positive(status.target_rpm)&&status.control_mode!=='reverse'){try{await api('start',{target_rpm:value});}catch(error){shown.textContent=error.message;}}}
   function check(){const {min,max}=limits();if(!finite(value))throw Error('Enter the RPM in thousands (for example 15.3) or a percentage.');if(value<min||value>max)throw Error('RPM must be '+fmt(min)+'–'+fmt(max)+'.');return value;}
   async function startOrSet(m){if(inJob())throw Error('During a job, change speed with the % override and Apply overrides.');const target=check();
    if(!spinning()&&!clear.checked)throw Error('Tick “Cutter clear and router secure” to start the spindle.');
    await api('start',{target_rpm:target});clear.checked=false;m.feedback.textContent=(spinning()?'Spindle set to ':'Spindle starting at ')+fmt(target)+' RPM.';fill();}
   function paintButtons(){const b=dialog?.querySelector('[data-operation-manual]');if(b){b.hidden=inJob();b.textContent=spinning()?'Set RPM':'Start spindle';}}
   return {box,fill,startOrSet,paintButtons,refresh:()=>{if(filledFor!==inJob())fill();},percent:()=>{const n=Number(pct.value);if(!finite(n)||!pct.value.trim())throw Error('Enter an RPM override percentage.');return n;}};
  }
  function mount(){
   const old=$('#lowrider-feed-factor');if(old)old.hidden=true;
   document.querySelectorAll('.cnc-chip-button,#pendant-spindle-stop').forEach(n=>n.remove());
   const router=$('#pendant-jog-router .cnc-router-button,#pendant-spindle');if(router){router.id='pendant-spindle';router.disabled=false;if(router.dataset.operationWired!=='true'){router.addEventListener('click',open);router.dataset.operationWired='true';}
    if(!$('#cnc-spindle-quickstop')){const q=el('button','STOP SPINDLE');q.type='button';q.id='cnc-spindle-quickstop';q.hidden=true;q.addEventListener('click',async()=>{q.disabled=true;try{await api('stop');}catch(_){}finally{q.disabled=false;}});router.after(q);}}
   const host=$('#pendant-running-job');if(host&&!$('#cnc-operation-running')){const panel=el('div',undefined,'cnc-operation-running');panel.id='cnc-operation-running';for(const key of ['rpm','chip','motion','travel']){const b=el('button');b.type='button';b.dataset.operationCell=key;b.addEventListener('click',open);panel.append(b);}host.prepend(panel);}
  }
  function paint(){
   mount();const f=snapshot(),button=$('#pendant-spindle'),mode=status.spindle_mode==='manual'?'Manual spindle':'CNC spindle';
   if(button){const rpm=positive(status.actual_rpm)?fmt(status.actual_rpm):positive(status.target_rpm)?fmt(status.target_rpm):'Off';button.textContent=mode+' · '+rpm+(rpm==='Off'?'':' RPM');button.dataset.state=status.state;button.title='Open spindle and operation controls';}
   const quick=$('#cnc-spindle-quickstop');if(quick)quick.hidden=!(positive(status.target_rpm)||status.control_mode==='reverse'||status.control_mode==='direct_pwm')||status.job_state==='printing';
   const values={rpm:'Fusion '+fmt(f.rpm)+'\nTarget '+fmt(f.targetRpm)+' · Actual '+fmt(status.actual_rpm)+' RPM',chip:'Fusion '+fmt(f.fusionChip,4)+'\nSelected '+fmt(f.targetChip,4)+' mm/tooth',motion:'Feed '+fmt(f.motionFeed)+' mm/min\nSurface '+fmt(f.surfaceSpeed)+' m/min',travel:'Travel '+fmt(status.rapid_override_percent||100)+'%\n'+(status.warning||status.state||'')};
   for(const [key,value] of Object.entries(values)){const n=$('[data-operation-cell='+key+']');if(n)n.textContent=value;}
   if(!dialog?.open)return;const box=dialog.querySelector('[data-operation-summary]');box.replaceChildren();for(const [label,value] of [['Fusion RPM',fmt(f.rpm)+' RPM'],['Target / actual',fmt(f.targetRpm)+' / '+fmt(status.actual_rpm)+' RPM'],['Fusion / selected chip',fmt(f.fusionChip,4)+' / '+fmt(f.targetChip,4)+' mm/tooth'],['Motion / surface speed',fmt(f.motionFeed)+' mm/min / '+fmt(f.surfaceSpeed)+' m/min'],['Telemetry',finite(status.telemetry_age)?fmt(status.telemetry_age,1)+' s old':'Unavailable'],['ESC temperature',finite(status.temperature)?fmt(status.temperature)+' / '+fmt(status.temperature_limit)+' °C':'Unavailable']]){const row=el('div');row.append(el('strong',label),el('span',value));box.append(row);}if(status.warning)box.append(el('p',status.warning,'cnc-operation-warning'));
   activeControl?.refresh();
   const manualButton=dialog.querySelector('[data-operation-manual]');if(manualButton){manualButton.hidden=['printing','paused'].includes(status.job_state);manualButton.textContent=positive(status.target_rpm)||positive(status.actual_rpm)?'Set RPM':'Start spindle';}
   const pause=dialog.querySelector('[data-operation-pause]'),stop=dialog.querySelector('[data-operation-stop]');if(pause)pause.disabled=!['printing','paused'].includes(status.job_state);if(stop)stop.disabled=!status.can_stop||status.job_state==='printing';
  }
  async function poll(){if(polling)return;polling=true;try{status=await ui.api('/machine/cnc_spindle/status');}catch(_){status={...unavailable};}
   try{battery=(await ui.api('/printer/objects/query?cnc_battery_reminder'))?.status?.cnc_battery_reminder||null;}catch(_){battery=null;}
   finally{polling=false;paint();paintBattery();}}
  function paintBattery(){
   let bar=$('#cnc-battery-reminder');
   if(!battery?.active){if(bar)bar.hidden=true;return;}
   if(!bar){bar=el('div',undefined,'cnc-battery-reminder');bar.id='cnc-battery-reminder';bar.setAttribute('role','alert');const msg=el('span');msg.dataset.batteryText='true';const snooze=el('button','Snooze 15 min');snooze.type='button';
    snooze.addEventListener('click',async()=>{snooze.disabled=true;try{await ui.api('/printer/gcode/script','POST',{script:'CNC_BATTERY_SNOOZE'});battery={...battery,active:false};paintBattery();}catch(error){msg.textContent=error.message;}finally{snooze.disabled=false;}});
    bar.append(msg,snooze);document.body.prepend(bar);}
   bar.hidden=false;bar.querySelector('[data-battery-text]').textContent='Spindle battery still connected — idle '+Math.round((battery.idle_seconds||0)/60)+' min. Unplug it, or snooze.'+(battery.signal_off_requested?' (ESC beeping: signal off)':'');
  }
  setInterval(poll,1000);new MutationObserver(mount).observe(document.documentElement,{childList:true,subtree:true});poll();
 }
 boot();
})();
