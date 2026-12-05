// Optional presentation layer for X-Ray. The report owns its data and markup.
(() => {
  const reduced = matchMedia('(prefers-reduced-motion: reduce)');
  const style = document.createElement('style');
  style.textContent = `
    #report .xr-loading{height:320px;position:relative;background:white;overflow:hidden;
      border:1px solid #e5e7eb;border-radius:12px;display:grid;place-items:center}
    #report .xr-loading canvas{width:100%;height:100%;position:absolute;inset:0}
    #report .xr-spin{width:24px;height:24px;border:2px solid #e5e7eb;border-top-color:#5e5f6e;
      border-radius:50%;animation:xr-spin .95s linear infinite!important}
    @keyframes xr-spin{to{transform:rotate(360deg)}}
    #report .xr-panel{position:relative;isolation:isolate;margin:16px 0 8px;height:320px;
      border:1px solid #e5e7eb;border-radius:10px;overflow:hidden;background:white;
      --x:50%;--y:50%;font:13px/1.4 var(--mono);color:#5e5f6e}
    #report .xr-scroll,#report .xr-clip,#report .xr-zoom{position:absolute;inset:0;overflow:hidden}
    #report .xr-scroll{overflow-y:auto;scrollbar-width:thin}
    #report .xr-list{display:flex;flex-direction:column;justify-content:center;min-height:100%;padding:76px 0}
    #report .xr-row{position:relative;flex:none;height:30px;line-height:30px;white-space:nowrap;
      padding:0 16px;overflow:hidden;text-overflow:ellipsis;border-bottom:1px solid #f1f2f4}
    #report .xr-clip{pointer-events:none;background:white;clip-path:circle(90px at var(--x) var(--y))}
    #report .xr-zoom{transform-origin:var(--x) var(--y);transform:scale(1.08)}
    #report .xr-row.xr-waste{background:#fff1f1}
    #report .xr-values{position:absolute;left:var(--x);top:0;transform:translateX(-50%);height:100%;
      display:flex;align-items:center;justify-content:space-between;width:152px;
      background:white;padding:0 3px;gap:4px;font:500 10px/1.5 var(--mono);color:#5e5f6e}
    #report .xr-waste .xr-values{background:#fff1f1;color:#dc2626}
    #report .xr-chip{padding:2px 4px;border-radius:5px;color:#131316;background:#e5e7eb;
      font:600 10px/1.5 Geist,sans-serif}
    #report .xr-chip.nano,#report .xr-chip.cache{background:#dcfce7;color:#15803d}
    #report .xr-chip.full{background:#131316;color:white}
    #report .xr-lens{position:absolute;left:var(--x);top:var(--y);transform:translate(-50%,-50%);
      width:180px;height:180px;border-radius:50%;border:1px solid white;cursor:grab;
      touch-action:none;user-select:none;box-shadow:inset 0 1px 0 rgba(255,255,255,.6),
      inset 0 0 8px rgba(255,255,255,.8),0 12px 40px rgba(0,0,0,.18)}
    #report .xr-lens:active{cursor:grabbing}
    #report .xr-edge{position:absolute;inset:0;border-radius:inherit;pointer-events:none;
      mask-image:radial-gradient(circle closest-side,transparent 89%,black 96%,transparent 100%);
      backdrop-filter:url(#xr-glass)}
    #report .xr-caption{display:block;color:#5e5f6e}
  `;
  document.head.append(style);

  const clamp = (n, min, max) => Math.min(max,Math.max(min,n));

  function rain(report){
    const loading = document.createElement('div');
    loading.className = 'xr-loading';
    loading.setAttribute('aria-hidden','true');
    report.append(loading);
    if (reduced.matches){
      loading.innerHTML = '<span class="xr-spin"></span>';
      return {cancel:()=>loading.remove()};
    }
    const canvas = document.createElement('canvas');
    loading.append(canvas);
    const ctx = canvas.getContext('2d');
    if (!ctx) { loading.remove(); return; }
    const started = performance.now();
    const tiers = ['nano','mini','full'];
    const colors = ['#16a34a','#9ca3af','#131316'];
    let tokens = 'fix typo translate summarize design email'.split(' ');
    let width=0, height=0, drops=[], mix, convergeAt=Infinity, frame, timer, resolve;
    function words(rows){
      const next = rows.slice(0,60).flatMap(row=>row.prompt.slice(0,256).match(/[\p{L}\p{N}]+/gu) || []);
      if (next.length) tokens = next;
    }
    function resize(){
      width = loading.clientWidth;
      height = loading.clientHeight;
      const ratio = Math.min(2,window.devicePixelRatio || 1);
      canvas.width = width*ratio;
      canvas.height = height*ratio;
      ctx.scale(ratio,ratio);
      drops = [];
      const columns = Math.max(1,Math.floor(width/92));
      for(let col=0; col<columns; col++){
        const speed = 42+Math.random()*40;
        const offset = Math.random()*height;
        for(let j=0; j<8; j++){
          drops.push({x:(col+.5)*width/columns,y:offset+j*(height+40)/8,speed,
            word:Math.floor(Math.random()*5000),rank:Math.random()});
        }
      }
      drops.sort((a,b)=>a.rank-b.rank);
    }
    function draw(now){
      if (width!==loading.clientWidth || height!==loading.clientHeight) resize();
      const progress = clamp((now-convergeAt)/600,0,1);
      // Let the streams settle before the final fade.
      const ease = 1-(1-Math.min(1,progress/.72))**3;
      const seconds = (now-started)/1000;
      ctx.clearRect(0,0,width,height);
      ctx.textBaseline = 'middle';
      ctx.textAlign = 'center';
      ctx.font = '12px "Geist Mono", monospace';
      const total = mix ? mix.nano+mix.mini+mix.full : 0;
      const first = total ? Math.round(drops.length*mix.nano/total) : 0;
      const second = total ? Math.round(drops.length*(mix.nano+mix.mini)/total) : 0;
      const peak = Math.max(1,first,second-first,drops.length-second);
      const slots = Math.max(1,Math.floor((width-72)/80));
      for (const [i,drop] of drops.entries()){
        const y = (drop.y+seconds*drop.speed)%(height+40)-20;
        const tier = i<first ? 0 : i<second ? 1 : 2;
        const index = i-(tier===0 ? 0 : tier===1 ? first : second);
        // Collapse adjacent drops into shared word positions. Stream lengths
        // follow the three model counts, excluding cache hits.
        const slot = Math.floor(index*slots/peak);
        const xEnd = 64+(slot+.5)*(width-72)/slots;
        const yEnd = (tier+1)*height/4;
        const leader = index===Math.ceil(slot*peak/slots);
        if (ease===1 && !leader) continue;
        const token = tokens[drop.word%tokens.length].slice(0,9);
        const left = drop.x+(xEnd-drop.x)*ease;
        const top = y+(yEnd-y)*ease;
        ctx.fillStyle = '#9ca3af';
        ctx.globalAlpha = .5*(1-ease);
        ctx.fillText(token,left,top);
        if (progress>0 && total){
          ctx.fillStyle = colors[tier];
          ctx.globalAlpha = leader ? ease : ease*(1-ease);
          ctx.fillText(token,left,top);
        }
      }
      if (progress>0){
        ctx.textAlign = 'left';
        ctx.font = '600 12px "Geist Mono", monospace';
        tiers.forEach((tier,i)=>{
          ctx.globalAlpha = ease;
          ctx.fillStyle = colors[i];
          ctx.fillText(tier.toUpperCase(),14,(i+1)*height/4);
        });
      }
      canvas.style.opacity = String(clamp((1-progress)*4,0,1));
    }
    function cancel(){
      cancelAnimationFrame(frame);
      clearTimeout(timer);
      loading.remove();
      resolve?.();
    }
    function tick(now){
      try {
        if (reduced.matches || !loading.isConnected) return cancel();
        draw(now);
        frame = requestAnimationFrame(tick);
      } catch { cancel(); }
    }
    frame = requestAnimationFrame(tick);
    function finish(data){
      if (!loading.isConnected) return;
      if (data.rows_preview) words(data.rows_preview);
      mix = data.mix;
      const now = performance.now();
      convergeAt = Math.max(started+1200,now);
      // A background tab may suspend animation frames. Never block the report on one.
      return new Promise(done=>{
        resolve = done;
        timer = setTimeout(cancel,convergeAt+600-now);
      });
    }
    return {words,finish,cancel};
  }

  function lens(report,rows){
    if (!rows?.length || !CSS.supports('clip-path','circle(90px at 50% 50%)')) return;
    const card = document.createElement('div');
    card.className = 'card xr-card';
    card.innerHTML = `
      <h2>Look inside the log</h2>
      <div class="xr-panel">
        <div class="xr-scroll" tabindex="0" aria-label="Sampled prompts"><div class="xr-list"></div></div>
        <div class="xr-clip" aria-hidden="true"><div class="xr-zoom"><div class="xr-list"></div></div></div>
        <div class="xr-lens" tabindex="0" role="group" aria-label="X-Ray lens. Drag or use arrow keys to move."></div>
      </div>
      <small class="xr-caption">Drag the lens to X-ray the log.</small>`;
    const panel = card.querySelector('.xr-panel');
    const glass = card.querySelector('.xr-lens');
    const scroll = card.querySelector('.xr-scroll');
    const [base,reveal] = panel.querySelectorAll('.xr-list');
    for (const row of rows.slice(0,40)){
      const plain = document.createElement('div');
      plain.className = 'xr-row';
      plain.textContent = row.prompt;
      const detailed = plain.cloneNode(true);
      const values = document.createElement('span');
      values.className = 'xr-values';
      const chip = document.createElement('span');
      chip.className = 'xr-chip '+row.better_route;
      const sent = row.sent_to==='full' ? 'GPT-5' : row.sent_to.toUpperCase();
      const route = row.better_route.toUpperCase();
      chip.textContent = row.sent_to===row.better_route ? 'needed '+route : sent+' → '+route;
      const waste = row.wasted_wh.toFixed(4)+' Wh';
      values.append(chip,document.createTextNode(waste));
      if (row.wasted_wh>0) detailed.classList.add('xr-waste');
      detailed.append(values);
      plain.setAttribute('aria-label',row.prompt+', '+chip.textContent+', '+waste+' wasted');
      base.append(plain);
      reveal.append(detailed);
    }
    if (window.SVGFEDisplacementMapElement && CSS.supports('backdrop-filter','url(#xr-glass)')){
      glass.innerHTML = `
        <svg width="0" height="0" aria-hidden="true" style="position:absolute">
          <filter id="xr-glass" color-interpolation-filters="sRGB">
            <feTurbulence type="fractalNoise" baseFrequency=".045" numOctaves="2" result="grain"/>
            <feDisplacementMap in="SourceGraphic" in2="grain" scale="7" xChannelSelector="R" yChannelSelector="G"/>
          </filter>
        </svg><span class="xr-edge"></span>`;
    }
    let x=0, y=0, drag, frame, drifting=!reduced.matches, visible=false;
    const started = performance.now();
    const events = new AbortController();
    const options = {signal:events.signal};
    let resize, observer;
    function cleanup(){
      cancelAnimationFrame(frame);
      resize?.disconnect();
      observer?.disconnect();
      events.abort();
      card.remove();
    }
    function guard(fn){
      return (...args)=>{
        try { fn(...args); } catch { cleanup(); }
      };
    }
    function move(left,top){
      const width = panel.clientWidth, height = panel.clientHeight;
      if (!width || !height) return;
      x = clamp(left,90,width-90);
      y = clamp(top,90,height-90);
      panel.style.setProperty('--x',x+'px');
      panel.style.setProperty('--y',y+'px');
    }
    function stop(){
      drifting=false;
      cancelAnimationFrame(frame);
    }
    const drift = guard(now=>{
      if (!drifting || reduced.matches || !visible || document.hidden) return;
      const t = (now-started)/1000;
      move(panel.clientWidth/2+Math.min(64,panel.clientWidth*.13)*Math.sin(t*.36),
           panel.clientHeight/2+24*Math.sin(t*.55));
      frame = requestAnimationFrame(drift);
    });
    function resume(){
      cancelAnimationFrame(frame);
      if (drifting && visible && !document.hidden && !reduced.matches) frame = requestAnimationFrame(drift);
    }
    function alignRows(){
      reveal.style.transform = 'translateY(' + (-scroll.scrollTop) + 'px)';
    }
    scroll.addEventListener('scroll',guard(alignRows),options);
    panel.addEventListener('pointerdown',guard(e=>{
      stop();
      if (e.button!==0 || !e.isPrimary) return;
      if (e.pointerType==='touch' && !glass.contains(e.target)) return;
      const box = panel.getBoundingClientRect();
      const dx = e.clientX-box.left-panel.clientLeft;
      const dy = e.clientY-box.top-panel.clientTop;
      if (!glass.contains(e.target)) move(dx,dy);
      drag = {id:e.pointerId,x:e.clientX-x,y:e.clientY-y};
      panel.setPointerCapture(e.pointerId);
      e.preventDefault();
    }),options);
    panel.addEventListener('pointermove',guard(e=>{
      if (drag?.id===e.pointerId) move(e.clientX-drag.x,e.clientY-drag.y);
    }),options);
    panel.addEventListener('lostpointercapture',()=>{drag=null;},options);
    glass.addEventListener('keydown',guard(e=>{
      const step = {ArrowLeft:[-16,0],ArrowRight:[16,0],ArrowUp:[0,-16],ArrowDown:[0,16]}[e.key];
      if (!step) return;
      e.preventDefault();
      stop();
      move(x+step[0],y+step[1]);
    }),options);
    try {
      report.querySelector('.table-wrap').before(card);
      // Leave enough scroll range for the lens centre to reach both end rows.
      scroll.scrollTop = Math.min(68, (scroll.scrollHeight-scroll.clientHeight)/2);
      alignRows();
      resize = new ResizeObserver(guard(()=>{
        if (!x || drifting) move(panel.clientWidth/2,panel.clientHeight/2);
        else move(x,y);
      }));
      resize.observe(panel);
      observer = new IntersectionObserver(guard(([entry])=>{
        visible=entry.isIntersecting;
        resume();
      }));
      observer.observe(panel);
      document.addEventListener('visibilitychange',resume,options);
      reduced.addEventListener('change',resume,options);
      return cleanup;
    } catch { cleanup(); }
  }

  let removeLens;
  window.xrayFx = {
    start(report){
      let effect;
      try {
        removeLens?.();
        removeLens = undefined;
        effect = rain(report);
      } catch { report.querySelector('.xr-loading')?.remove(); }
      return {
        words(rows){
          try { effect?.words?.(rows); } catch { effect?.cancel(); }
        },
        async finish(data){
          try { await effect?.finish?.(data); } catch { effect?.cancel(); }
        },
        reveal(rows){
          try { removeLens = lens(report,rows); } catch { report.querySelector('.xr-card')?.remove(); }
          if (!reduced.matches){
            try { report.animate([{opacity:0},{opacity:1}],{duration:240,easing:'ease-out'}); } catch {}
          }
        },
        cancel(){ effect?.cancel(); }
      };
    }
  };
})();
