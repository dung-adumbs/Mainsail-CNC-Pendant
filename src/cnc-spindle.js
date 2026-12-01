/* Spindle status UI. Control stays unavailable until a verified Pi controller opts in. */
(() => {
  'use strict';
  function boot(){
  const ui=window.PendantUI;if(!ui){setTimeout(boot,100);return;}
  if(window.CncSpindleMounted)return;window.CncSpindleMounted=true;
  const empty={state:'unavailable',message:'Spindle controller not installed',stale:true,actual_rpm:null,programmed_rpm:null,target_rpm:null,rpm_ratio_percent:null,rpm_target_achievement_percent:null,spindle_override_percent:100,chip_load_override_percent:100,cut_feed_percent:null,rapid_override_percent:null,effective_feed_percent:null,feed_mode:null,job_state:'unknown',restart_required:false,resume_programmed_rpm:0,voltage:null,current:null,current_raw:null,current_estimated:false,temperature:null,pwm_us:null,pwm_frequency_hz:null,telemetry_age:null,control_mode:null,can_start:false,can_stop:false};
  let status={...empty},dialog=null,busy=false;window.CncSpindleStatus=()=>status;
  const finite=value=>typeof value==='number'&&Number.isFinite(value);
  const reading=(number,suffix,digits=0)=>finite(number)?number.toFixed(digits)+' '+suffix:'Unavailable';
  const rpmMap=[[2700,1200],[4400,1250],[5600,1300],[6750,1350],[7900,1400],[9150,1450],[10400,1500],[11750,1550],[12950,1600],[14000,1650],[15000,1700],[16000,1750],[17100,1800],[18000,1850],[19000,1900],[19900,1950],[20700,2000]];
  const interpolate=(value,inputIndex,outputIndex)=>{const first=rpmMap[0],last=rpmMap[rpmMap.length-1];if(value<=first[inputIndex])return first[outputIndex];if(value>=last[inputIndex])return last[outputIndex];for(let i=1;i<rpmMap.length;i++){const low=rpmMap[i-1],high=rpmMap[i];if(value<=high[inputIndex])return low[outputIndex]+(value-low[inputIndex])*(high[outputIndex]-low[outputIndex])/(high[inputIndex]-low[inputIndex]);}return last[outputIndex];};
  function launch(){
    if(dialog?.open)return;
    const m=ui.modal('Spindle');dialog=m.dialog;dialog.classList.add('cnc-spindle-dialog');
    const summary=ui.el('p',undefined,'cnc-spindle-summary');summary.dataset.spindleSummary='true';m.insert(summary);
    const rows=ui.el('div',undefined,'cnc-spindle-readings');rows.dataset.spindleReadings='true';m.insert(rows);
    const targetRow=ui.el('label','RPM target / actual','dialog-field'),targetRange=ui.el('input'),target=ui.el('input');targetRange.type='range';targetRange.min=target.min='3000';targetRange.max=target.max=String(status.maximum_rpm||20700);targetRange.step=target.step='100';targetRange.value=target.value='10000';targetRange.dataset.spindleTargetRange='true';target.type='number';target.inputMode='numeric';target.dataset.spindleTarget='true';targetRow.append(targetRange,target);m.insert(targetRow);
    const spindleRow=ui.el('label','Spindle speed override %','dialog-field'),spindleOverride=ui.el('input');spindleOverride.type='number';spindleOverride.min='70';spindleOverride.max='110';spindleOverride.step='1';spindleOverride.value=String(status.spindle_override_percent||100);spindleOverride.dataset.spindleOverride='true';spindleRow.append(spindleOverride);m.insert(spindleRow);
    const chipRow=ui.el('label','Chip-load override %','dialog-field'),chipOverride=ui.el('input');chipOverride.type='number';chipOverride.min='50';chipOverride.max='120';chipOverride.step='1';chipOverride.value=String(status.chip_load_override_percent||100);chipOverride.dataset.chipOverride='true';chipRow.append(chipOverride);m.insert(chipRow);
    const highRow=ui.el('label','Confirm increased chip load above 100%','dialog-field'),highConfirm=ui.el('input');highConfirm.type='checkbox';highConfirm.dataset.spindleHighChip='true';highRow.append(highConfirm);m.insert(highRow);
    const pwmRow=ui.el('label','PWM output / direct input (µs)','dialog-field'),pwmRange=ui.el('input'),pwm=ui.el('input');pwmRange.type='range';pwmRange.min=pwm.min=String(status.minimum_calibration_pulse_us||1020);pwmRange.max=pwm.max='2000';pwmRange.step=pwm.step='1';pwmRange.value=pwm.value=String(Math.round(interpolate(10000,0,1)));pwmRange.dataset.spindlePwmRange='true';pwm.type='number';pwm.inputMode='numeric';pwm.dataset.spindlePwm='true';pwmRow.append(pwmRange,pwm);m.insert(pwmRow);
    const fromRpm=value=>{const rpm=Math.max(3000,Math.min(20700,Number(value)||3000)),us=Math.round(interpolate(rpm,0,1));targetRange.value=target.value=String(Math.round(rpm));pwmRange.value=pwm.value=String(us);};
    const fromPwm=value=>{const us=Math.max(1020,Math.min(2000,Number(value)||1020)),rpm=Math.max(3000,Math.round(interpolate(us,1,0)/100)*100);pwmRange.value=pwm.value=String(Math.round(us));targetRange.value=target.value=String(rpm);};
    targetRange.addEventListener('input',()=>fromRpm(targetRange.value));target.addEventListener('input',()=>fromRpm(target.value));pwmRange.addEventListener('input',()=>fromPwm(pwmRange.value));pwm.addEventListener('input',()=>fromPwm(pwm.value));
    const clearRow=ui.el('label','Router clear — enable spindle commands · 100 Hz','dialog-field'),clear=ui.el('input');clear.type='checkbox';clear.dataset.spindleClear='true';clearRow.append(clear);m.insert(clearRow);
    const presets=ui.el('div',undefined,'cnc-spindle-presets');for(const rpm of [6000,10000,15000,20000]){const b=ui.el('button',rpm.toLocaleString());b.type='button';b.addEventListener('click',()=>fromRpm(rpm));presets.append(b);}m.insert(presets);
    m.insert(ui.el('p','RPM mode ramps directly from live RPM feedback every 50 ms and inherits the present PWM when already running. Direct PWM holds the selected pulse for calibration. Stop always commands 1000 µs.'));
    const start=m.add('Start / set RPM',()=>command('start',target,pwm,clear));start.dataset.spindleStart='true';
    const apply=m.add('Apply overrides',()=>applyOverrides());apply.dataset.spindleOverrideApply='true';
    const pause=m.add('Pause spindle',()=>command('pause_spindle'));pause.dataset.spindlePause='true';
    const hold=m.add('Hold direct PWM',()=>command('pulse',target,pwm,clear));hold.dataset.spindlePulse='true';
    const stop=m.add('Stop spindle',()=>command('stop',target));stop.dataset.spindleStop='true';
    clear.addEventListener('change',paint);
    dialog.addEventListener('close',()=>{dialog=null;});paint();
  }
  async function command(action,target,pwm,clear){
    if((action==='start'||action==='pulse')&&!clear?.checked)throw Error('Confirm Router clear before starting.');
    if((action==='start'||action==='pulse')&&!status.can_start)throw Error('Spindle Start is locked pending fresh, safe telemetry.');
    if((action==='stop'||action==='pause_spindle')&&!status.can_stop)throw Error('Spindle Stop is unavailable because no verified controller is connected.');
    const target_rpm=action==='start'?Number(target.value):0;
    if(action==='start'&&(!Number.isFinite(target_rpm)||target_rpm<3000||target_rpm>20700))throw Error('Enter 3000–20700 RPM.');
    const pulse_us=action==='pulse'?Number(pwm.value):0;
    if(action==='pulse'&&(!Number.isFinite(pulse_us)||pulse_us<1020||pulse_us>2000))throw Error('Enter 1020–2000 µs.');
    const payload=action==='start'?{target_rpm}:action==='pulse'?{pulse_us,confirm:'ROUTER_CLEAR'}:{};
    await ui.api('/machine/cnc_spindle/'+action,'POST',payload);await poll();
  }
  async function applyOverrides(){const spindle=Number(dialog.querySelector('[data-spindle-override]').value),chip=Number(dialog.querySelector('[data-chip-override]').value),confirmed=dialog.querySelector('[data-spindle-high-chip]').checked;if(!Number.isFinite(spindle)||spindle<70||spindle>110)throw Error('Spindle override must be 70–110%.');if(!Number.isFinite(chip)||chip<50||chip>120)throw Error('Chip-load override must be 50–120%.');if(chip>100&&!confirmed)throw Error('Confirm the increased chip load above 100%.');await ui.api('/machine/cnc_spindle/override','POST',{spindle_percent:spindle,chip_percent:chip,confirm:chip>100?'HIGHER_CHIP_LOAD':''});await poll();}
  function ensureButton(){
    let button=document.getElementById('pendant-spindle'),router=document.querySelector('#pendant-jog-router .cnc-router-button');
    if(router&&router!==button){const replacement=router.cloneNode(false);replacement.id='pendant-spindle';replacement.classList.add('cnc-spindle-indicator');replacement.disabled=false;router.replaceWith(replacement);button=replacement;}
    if(!button&&router)button=router;
    if(!button)return;
    let quickStop=document.getElementById('pendant-spindle-stop');
    if(!quickStop){quickStop=ui.el('button','STOP','cnc-spindle-quick-stop');quickStop.id='pendant-spindle-stop';quickStop.type='button';quickStop.title='Stop spindle immediately — command 1000 µs';quickStop.setAttribute('aria-label','Stop spindle immediately');quickStop.addEventListener('click',async()=>{quickStop.disabled=true;try{await command('stop');}catch(error){quickStop.title='Spindle stop failed: '+(error?.message||error);}finally{paint();}});button.before(quickStop);}
    if(button.dataset.spindleWired!=='true'){button.addEventListener('click',launch);button.dataset.spindleWired='true';}
    let controls=document.getElementById('cnc-spindle-job-controls'),host=document.getElementById('pendant-running-job');
    if(host&&!controls){controls=ui.el('div',undefined,'cnc-spindle-job-controls');controls.id='cnc-spindle-job-controls';for(const [key,label] of [['rpm','RPM'],['spindle','Spindle %'],['chip','Chip load %'],['cut','Cut feed %'],['rapid','Rapid %']]){const b=ui.el('button',label+'\n—');b.type='button';b.dataset.spindleJob=key;if(['spindle','chip'].includes(key))b.addEventListener('click',launch);if(key==='rapid')b.addEventListener('click',()=>document.getElementById('lowrider-feed-value')?.click());controls.append(b);}const pause=ui.el('button','Pause spindle','cnc-pause-spindle');pause.type='button';pause.dataset.spindleJob='pause';pause.addEventListener('click',()=>command('pause_spindle'));controls.append(pause);host.prepend(controls);}
    document.querySelectorAll('.cnc-chip-button').forEach(node=>node.hidden=true);
  }
  function paint(){
    ensureButton();const button=document.getElementById('pendant-spindle');
    const quickStop=document.getElementById('pendant-spindle-stop');if(quickStop){quickStop.disabled=!status.can_stop;quickStop.title=status.can_stop?'Stop spindle immediately — command 1000 µs':'Spindle stop unavailable — controller not connected';}
    const jobValues={rpm:(finite(status.actual_rpm)?Math.round(status.actual_rpm).toLocaleString():'—')+' / '+(finite(status.target_rpm)&&status.target_rpm>0?Math.round(status.target_rpm).toLocaleString():'—')+' RPM',spindle:reading(status.spindle_override_percent,'%',0),chip:reading(status.chip_load_override_percent,'%',0),cut:reading(status.cut_feed_percent,'%',0),rapid:reading(status.rapid_override_percent,'%',0)};for(const [key,value] of Object.entries(jobValues)){const n=document.querySelector('[data-spindle-job='+key+']');if(n)n.textContent=(key==='rpm'?'RPM':key==='spindle'?'Spindle %':key==='chip'?'Chip load %':key==='cut'?'Cut feed %':'Rapid %')+'\n'+value;}const pauseJob=document.querySelector('[data-spindle-job=pause]');if(pauseJob){pauseJob.disabled=!['printing','paused'].includes(status.job_state)||status.programmed_rpm<=0;pauseJob.textContent=status.restart_required?'Spindle restart required':'Pause spindle';}
    if(button){
      const state=status.state||'unavailable',rpm=finite(status.actual_rpm)?Math.round(status.actual_rpm):0;
      button.dataset.state=state;
      button.dataset.controlState=state==='running'&&!status.stale?'locked':state==='calibrating'&&!status.stale?'pwm':state==='adjusting'&&!status.stale?'seeking':'disabled';
      button.disabled=false;
      const label=state==='fault'?'Spindle Fault':state==='stopped'?'Spindle Off':state==='adjusting'&&finite(status.actual_rpm)&&finite(status.target_rpm)?rpm+'→'+Math.round(status.target_rpm)+' RPM':finite(status.actual_rpm)?rpm+' RPM':'Spindle —';const detail=finite(status.rpm_ratio_percent)?Math.round(status.rpm_ratio_percent)+'% RPM · '+(status.feed_mode==='cut'?Math.round(status.spindle_feed_applied_percent||100)+'% cut feed':'rapid unscaled'):'';button.replaceChildren(document.createTextNode(label));if(state==='calibrating')button.append(' ',ui.el('sub','PWM'));if(detail)button.append(ui.el('small',detail));
      button.title=(status.message||'Spindle status unavailable')+' Click for spindle controls and telemetry.';
      button.setAttribute('aria-label',label+(state==='calibrating'?' direct PWM mode':'')+'. '+button.title);
    }
    if(!dialog?.open)return;
    const summary=dialog.querySelector('[data-spindle-summary]');summary.textContent=status.message||'Spindle status unavailable';summary.dataset.state=status.state||'unavailable';
    const rows=dialog.querySelector('[data-spindle-readings]');rows.replaceChildren();
    const amps=finite(status.current)?reading(status.current,'A',2)+(status.current_estimated?' estimated':''):finite(status.current_raw)?reading(status.current_raw,'A raw',2):'Unavailable';
    const volts=reading(status.voltage,'V',2)+(finite(status.voltage_adc_raw)?' · ADC '+Math.round(status.voltage_adc_raw):'');
    const temperature=reading(status.temperature,'°C',0)+' / '+reading(status.temperature_limit,'°C',0)+' max';
    const values=[['Fusion programmed RPM',reading(status.programmed_rpm,'RPM')],['Effective RPM target',reading(status.target_rpm,'RPM')],['Actual shaft RPM',reading(status.actual_rpm,'RPM')],['Target achievement',reading(status.rpm_target_achievement_percent,'%',0)],['Spindle speed override',reading(status.spindle_override_percent,'%',0)],['Chip-load override',reading(status.chip_load_override_percent,'%',0)],['Derived cut feed',reading(status.cut_feed_percent,'%',0)],['Rapid override',reading(status.rapid_override_percent,'%',0)],['Current move class',status.feed_mode==='cut'?'Cut / plunge / link':'Clearance rapid'],['Effective motion feed',reading(status.effective_feed_percent,'%',0)],['PWM output',reading(status.pwm_us,'µs',0)],['Voltage',volts],['AM32 current',amps],['ESC temperature',temperature],['Telemetry age',reading(status.telemetry_age,'s',2)]];
    for(const [label,text] of values){const row=ui.el('div',undefined,'cnc-spindle-row');row.append(ui.el('strong',label),ui.el('span',text));rows.append(row);}
    const target=dialog.querySelector('[data-spindle-target]'),targetRange=dialog.querySelector('[data-spindle-target-range]'),shownRpm=status.control_mode==='direct_pwm'?status.actual_rpm:status.target_rpm;if(document.activeElement!==target&&document.activeElement!==targetRange&&finite(shownRpm)&&shownRpm>0){const live=String(Math.round(shownRpm));target.value=live;targetRange.value=live;}
    const pwm=dialog.querySelector('[data-spindle-pwm]'),pwmRange=dialog.querySelector('[data-spindle-pwm-range]');if(document.activeElement!==pwm&&document.activeElement!==pwmRange&&finite(status.pwm_us)){const live=String(Math.round(status.pwm_us));pwm.value=live;pwmRange.value=live;}
    const spindleOverride=dialog.querySelector('[data-spindle-override]'),chipOverride=dialog.querySelector('[data-chip-override]');if(document.activeElement!==spindleOverride&&finite(status.spindle_override_percent))spindleOverride.value=String(Math.round(status.spindle_override_percent));if(document.activeElement!==chipOverride&&finite(status.chip_load_override_percent))chipOverride.value=String(Math.round(status.chip_load_override_percent));
    target.disabled=!status.can_start||status.stale;
    const clear=dialog.querySelector('[data-spindle-clear]'),locked=!status.can_start||status.stale||!clear?.checked;
    dialog.querySelector('[data-spindle-start]').disabled=locked;
    dialog.querySelector('[data-spindle-pulse]').disabled=locked;
    dialog.querySelector('[data-spindle-stop]').disabled=!status.can_stop;
    dialog.querySelector('[data-spindle-pause]').disabled=!['printing','paused'].includes(status.job_state)||status.programmed_rpm<=0;
    dialog.querySelector('[data-spindle-override-apply]').disabled=status.state==='unavailable';
  }
  async function poll(){if(busy)return;busy=true;try{status=await ui.api('/machine/cnc_spindle/status');if(!status||typeof status!=='object')throw Error();}catch(_){status={...empty};}finally{busy=false;paint();}}
  setInterval(poll,1200);poll();
  }
  boot();
})();
