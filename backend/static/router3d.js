import * as THREE from './vendor/three.module.min.js';

const TIERS = ['nano', 'mini', 'full'];
const COLORS = {local:0x0f766e, nano:0x16a34a, mini:0x9ca3af, full:0x131316, cache:0x16a34a};
const MAX_REQUESTS = 60;
const TRAIL = 10;
const V = THREE.Vector3;
const HUB = new V(0, .85, 1.35);
const RING = new V(0, .12, 3.7);
const RADIUS = .94;

// Round a subdivided box by projecting its edges onto a smaller inner box.
function roundedBox(){
  const geometry = new THREE.BoxGeometry(2.15, 1, 1.72, 12, 8, 10);
  const {position, normal} = geometry.attributes;
  const corner = new V(.94, .365, .725);
  const lower = corner.clone().negate();
  const point = new V(), nearest = new V(), delta = new V();
  for (let i=0; i<position.count; i++){
    point.fromBufferAttribute(position,i);
    nearest.copy(point).clamp(lower,corner);
    delta.subVectors(point,nearest).normalize();
    point.copy(nearest).addScaledVector(delta,.135);
    position.setXYZ(i,point.x,point.y,point.z);
    normal.setXYZ(i,delta.x,delta.y,delta.z);
  }
  return geometry;
}

function contactTexture(){
  const canvas = document.createElement('canvas');
  canvas.width = canvas.height = 128;
  const ctx = canvas.getContext('2d');
  const gradient = ctx.createRadialGradient(64,64,0,64,64,64);
  gradient.addColorStop(0,'rgba(19,19,22,.27)');
  gradient.addColorStop(.55,'rgba(19,19,22,.11)');
  gradient.addColorStop(1,'rgba(19,19,22,0)');
  ctx.fillStyle = gradient;
  ctx.fillRect(0,0,128,128);
  return new THREE.CanvasTexture(canvas);
}

// A fixed resolution keeps the sprites sharp on high-DPI screens. Repaint only
// when the count, name, or loaded font changes.
function makeLabel(scene, guest=false){
  const canvas = document.createElement('canvas');
  canvas.width = 384;
  canvas.height = 84;
  const ctx = canvas.getContext('2d');
  const texture = new THREE.CanvasTexture(canvas);
  texture.colorSpace = THREE.SRGBColorSpace;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({map:texture,depthTest:false,depthWrite:false}));
  sprite.renderOrder = guest ? 4 : 2;
  scene.add(sprite);
  let text;
  function write(value, force=false){
    if (!force && value===text) return;
    text = value;
    ctx.clearRect(0,0,384,84);
    ctx.font = '600 34px Geist, sans-serif';
    ctx.textAlign = 'center';
    ctx.textBaseline = 'middle';
    if (guest){
      const width = Math.min(380,ctx.measureText(value).width+40);
      ctx.fillStyle = '#131316';
      ctx.beginPath();
      ctx.roundRect(192-width/2,8,width,68,28);
      ctx.fill();
    }
    ctx.fillStyle = guest ? '#fff' : '#131316';
    ctx.fillText(value,192,43,344);
    texture.needsUpdate = true;
  }
  return {sprite,write,refresh:()=>{ if (text) write(text,true); }};
}

function buildScene(scene){
  scene.add(new THREE.AmbientLight(0xffffff,1.65));
  const key = new THREE.DirectionalLight(0xffffff,2.15);
  key.position.set(-4,8,5);
  scene.add(key);
  const plane = new THREE.PlaneGeometry();
  const shadow = new THREE.MeshBasicMaterial({map:contactTexture(),transparent:true,depthWrite:false});
  function ground(position, width, depth){
    const patch = new THREE.Mesh(plane,shadow);
    patch.rotation.x = -Math.PI/2;
    patch.position.set(position.x,.001,position.z);
    patch.scale.set(width,depth,1);
    scene.add(patch);
  }
  const white = new THREE.MeshPhongMaterial({color:0xffffff,shininess:35});
  white.onBeforeCompile = shader=>{
    shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
      float edge = pow(1.0 - max(0.0, dot(normal, normalize(vViewPosition))), 2.0);
      outgoingLight = mix(outgoingLight,vec3(0.12,0.72,0.29),edge * 0.65);
      #include <opaque_fragment>
    `);
  };
  const hub = new THREE.Mesh(new THREE.SphereGeometry(.69,40,24),white);
  hub.position.copy(HUB);
  scene.add(hub);
  ground(HUB,2.6,2.1);
  const box = roundedBox();
  const routes = {};
  for (const [index,tier] of TIERS.entries()){
    const mesh = new THREE.Mesh(box,new THREE.MeshStandardMaterial({color:COLORS[tier],roughness:.72}));
    mesh.position.set((index-1)*3.45,.4,-2);
    mesh.scale.y = .8;
    mesh.rotation.y = -.2;
    scene.add(mesh);
    ground(mesh.position,4.4,3.5);
    routes[tier] = {mesh,label:makeLabel(scene),height:.8};
  }
  const ring = new THREE.Mesh(new THREE.TorusGeometry(RADIUS,.05,12,80),
    new THREE.MeshBasicMaterial({color:COLORS.cache}));
  ring.rotation.x = -Math.PI/2;
  ring.position.copy(RING);
  scene.add(ring);
  routes.cache = {mesh:ring,label:makeLabel(scene)};
  return {routes,hub};
}

// Draw every particle and its fading trail in one call, even during a burst.
function makeParticles(scene){
  const capacity = MAX_REQUESTS * TRAIL;
  const geometry = new THREE.BufferGeometry();
  const positions = new THREE.BufferAttribute(new Float32Array(capacity*3),3).setUsage(THREE.DynamicDrawUsage);
  const colors = new THREE.BufferAttribute(new Float32Array(capacity*3),3).setUsage(THREE.DynamicDrawUsage);
  geometry.setAttribute('position',positions);
  geometry.setAttribute('tint',colors);
  const strengths = Float32Array.from({length:capacity}, (_,i)=>1-(i%TRAIL)/TRAIL);
  geometry.setAttribute('strength',new THREE.BufferAttribute(strengths,1));
  geometry.setDrawRange(0,0);
  const material = new THREE.ShaderMaterial({
    transparent:true, depthTest:false, depthWrite:false,
    uniforms:{size:{value:24}},
    vertexShader:`
      attribute vec3 tint;
      attribute float strength;
      varying vec3 color;
      varying float fade;
      uniform float size;
      void main(){
        fade = strength;
        color = tint;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position,1.0);
        gl_PointSize = size * (0.25 + 0.75 * fade);
      }`,
    fragmentShader:`
      varying vec3 color;
      varying float fade;
      void main(){
        float d = length(gl_PointCoord - 0.5) * 2.0;
        float glow = 0.4 * (1.0 - smoothstep(0.25,1.0,d));
        float core = 1.0 - smoothstep(0.30,0.42,d);
        gl_FragColor = vec4(color, max(core,glow) * fade * fade);
        #include <colorspace_fragment>
      }`
  });
  const dots = new THREE.Points(geometry,material);
  dots.frustumCulled = false;
  dots.renderOrder = 3;
  scene.add(dots);
  return {geometry,positions,colors,material};
}

function flight(row, routes){
  const tier = row.source.startsWith('cache') ? 'cache' : row.tier;
  const lane = ((row.id ?? 2)%5-2)*.48;
  const entry = new THREE.CubicBezierCurve3(
    new V(-4.8,1,3+lane),new V(-3.6,2.6,3+lane),new V(-1.2,.5,1),HUB);
  const path = new THREE.CurvePath();
  path.add(entry);
  if (tier==='cache'){
    const edge = RING.clone().add(new V(-RADIUS,0,0));
    path.add(new THREE.QuadraticBezierCurve3(HUB,new V(-1.4,1.1,2.8),edge));
    for(let i=0;i<4;i++){
      const angle = Math.PI+i*Math.PI/2;
      const at = a=>RING.clone().add(new V(Math.cos(a)*RADIUS,0,Math.sin(a)*RADIUS));
      const tangent = a=>new V(-Math.sin(a),0,Math.cos(a)).multiplyScalar(.552285*RADIUS);
      const next = angle+Math.PI/2;
      path.add(new THREE.CubicBezierCurve3(at(angle),at(angle).add(tangent(angle)),at(next).sub(tangent(next)),at(next)));
    }
    path.add(new THREE.QuadraticBezierCurve3(edge,new V(.7,.6,2.2),HUB));
  } else if (tier!=='local'){
    const target = key=>{
      const tower = routes[key];
      return new V(tower.mesh.position.x,tower.height,-2);
    };
    const hop = row.escalated && tier==='full';
    const first = target(hop?'mini':tier);
    path.add(new THREE.QuadraticBezierCurve3(HUB,new V(first.x*.4+lane,first.y+1.3,1),first));
    if (hop){
      const end = target('full');
      path.add(new THREE.QuadraticBezierCurve3(first,new V(1.7,Math.max(end.y,first.y)+1.45,-2),end));
    }
  }
  for (const segment of path.curves) segment.arcLengthDivisions = 32;
  return {path,tier,duration:tier==='cache'||row.escalated ? 2.1 : 1.65};
}

export function mountRouterScene(containerEl, {compact=false}={}){
  if (!containerEl) return;
  const scene = new THREE.Scene();
  const events = new AbortController();
  const options = {signal:events.signal};
  let renderer, resize, intersection, frame=0;
  function dispose(){
    if (events.signal.aborted) return;
    events.abort();
    cancelAnimationFrame(frame);
    resize?.disconnect();
    intersection?.disconnect();
    containerEl.removeAttribute('data-visible');
    containerEl.replaceChildren();
    scene.traverse(object=>{
      object.geometry?.dispose();
      object.material?.map?.dispose();
      object.material?.dispose();
    });
    renderer?.dispose();
  }
  function safe(fn){
    return (...args)=>{
      if (events.signal.aborted) return;
      try { fn(...args); } catch { dispose(); }
    };
  }
  function start(){
    const canvas = document.createElement('canvas');
    const settings = {alpha:true,antialias:true};
    const context = canvas.getContext('webgl2',settings) || canvas.getContext('webgl',settings);
    if (!context) return;
    renderer = new THREE.WebGLRenderer({canvas,context,...settings});
    renderer.debug.onShaderError = ()=>{throw Error('Router shader failed');};
    canvas.addEventListener('webglcontextlost',dispose,options);
    const camera = new THREE.OrthographicCamera(-6,6,4,-4,.1,60);
    const {routes,hub} = buildScene(scene);
    const particles = makeParticles(scene);
    const guests = [];
    const active = [];
    const reduced = matchMedia('(prefers-reduced-motion: reduce)');
    let visible=false, lastTime=0, elapsed=0, latest=null, dragging=null, angle=0;
    let unit=1, small=compact;
    const legend = document.createElement('small');
    legend.textContent = 'Each dot is a request. Tower height = energy used (est.)';
    containerEl.append(canvas,legend);
    canvas.setAttribute('role','img');
    function fit(){
      invalidate();
      const width = containerEl.clientWidth, height = containerEl.clientHeight;
      if (!width || !height) return;
      small = compact || width<700;
      const reserved = small ? legend.offsetHeight+14 : 0;
      const pixels = Math.min(width/11.9,(height-reserved)/7.55);
      unit = 1/pixels;
      camera.left = -width*unit/2;
      camera.right = -camera.left;
      camera.top = (height-reserved)*unit/2;
      camera.bottom = camera.top - height*unit;
      camera.updateProjectionMatrix();
      renderer.setPixelRatio(Math.min(devicePixelRatio||1,2));
      renderer.setSize(width,height,false);
      particles.material.uniforms.size.value = (small ? 21 : 28)*renderer.getPixelRatio();
    }
    function updateStats({detail:{summary,recent}}){
      const newest = recent[0]?.id ?? 0;
      if (newest===latest) return;
      invalidate();
      const energy = summary.energy_wh_by_route;
      const peak = Math.max(...TIERS.map(t=>energy[t]),.000001);
      const descriptions = [];
      for (const [tier,route] of Object.entries(routes)){
        const count = summary.mix[tier].toLocaleString();
        route.label.write(tier.toUpperCase()+'  '+count);
        descriptions.push(tier+' '+count+' requests, '+energy[tier].toFixed(4)+' Wh');
        if(tier!=='cache'){
          route.height = .8+2.15*energy[tier]/peak;
          if (latest===null || !visible) route.mesh.scale.y = route.height;
        }
      }
      canvas.setAttribute('aria-label','Prompt Router. Estimated energy. '+descriptions.join('. '));
      if (!compact && visible && !document.hidden && latest!==null){
        for (let i=recent.length-1;i>=0;i--){
          if(recent[i].id>latest) spawn(recent[i]);
        }
      }
      latest = newest;
    }
    function release(index){
      const [item] = active.splice(index,1);
      if(item.guest){
        item.guest.sprite.visible = false;
        guests.push(item.guest);
      }
    }
    function spawn(row){
      if (active.length>=MAX_REQUESTS) release(0);
      const item = flight(row,routes);
      item.began = elapsed;
      item.capped = row.budget_capped;
      item.color = new THREE.Color(COLORS[item.tier]);
      if (row.org?.startsWith('live:')){
        let name = row.org.slice(5);
        try { name = decodeURIComponent(name); } catch {}
        item.guest = guests.pop() || makeLabel(scene,true);
        item.guest.write(name.slice(0,40));
        item.guest.sprite.visible = true;
      }
      active.push(item);
      invalidate();
    }
    const pos = new V();
    const screen = new V(), other = new V();
    function placeGuest(sprite){
      // Offset in screen space so the name stays legible during a hop or drag.
      screen.copy(pos).project(camera);
      const pixelX = 2*unit/(camera.right-camera.left);
      const pixelY = 2*unit/(camera.top-camera.bottom);
      const edge = Math.max(0,1-65*pixelX);
      const top = 1-15*pixelY;
      screen.x = THREE.MathUtils.clamp(screen.x,-edge,edge);
      screen.y = Math.min(top,screen.y+24*pixelY);
      for (const route of Object.values(routes)){
        other.copy(route.label.sprite.position).project(camera);
        if (Math.abs(other.y-screen.y)<23*pixelY && Math.abs(other.x-screen.x)<92*pixelX){
          const above = other.y + 24*pixelY;
          screen.y = above<=top ? above : other.y-24*pixelY;
        }
      }
      sprite.position.copy(screen).unproject(camera);
      sprite.scale.set(132*unit,29*unit,1);
    }
    const red = new THREE.Color(0xdc2626);
    function drawRequests(){
      let count = 0;
      for (let i=active.length-1; i>=0; i--){
        const item = active[i];
        const age = elapsed-item.began;
        const duration = reduced.matches ? .45 : item.duration;
        if(age>Math.max(duration+.15,item.guest ? 2 : 0)){
          release(i);
          continue;
        }
        const t = reduced.matches ? 1 : Math.min(1,age/duration);
        const color = item.capped && age<.28 ? red : item.color;
        for (let j=0;j<TRAIL;j++){
          const time = Math.max(0,t-j*.012);
          item.path.getPoint(time,pos);
          if (j===0 && item.guest){
            const sprite = item.guest.sprite;
            placeGuest(sprite);
            sprite.material.opacity = THREE.MathUtils.clamp((2-age)*4,0,1);
          }
          particles.positions.setXYZ(count,pos.x,pos.y,pos.z);
          particles.colors.setXYZ(count,color.r,color.g,color.b);
          count++;
        }
      }
      particles.geometry.setDrawRange(0,count);
      if (count){
        particles.positions.needsUpdate = true;
        particles.colors.needsUpdate = true;
      }
    }
    function render(now){
      if (!visible || document.hidden) return;
      const dt = lastTime ? Math.min(.1,(now-lastTime)/1000) : 0;
      lastTime = now;
      elapsed += dt;
      const orbit = reduced.matches ? 0 : Math.sin(elapsed*.24)*8;
      const yaw = THREE.MathUtils.degToRad(5+angle+orbit);
      camera.position.set(18*Math.sin(yaw),9.6,18*Math.cos(yaw));
      camera.lookAt(0,1.18,0);
      camera.updateMatrixWorld();
      hub.scale.setScalar(reduced.matches ? 1 : 1+.034*Math.sin(elapsed*2.3));
      for (const [tier,{mesh,label,height}] of Object.entries(routes)){
        const sprite = label.sprite;
        const size = (small ? 121 : 152)*unit;
        sprite.scale.set(size,size*84/384,1);
        if (tier==='cache'){
          sprite.position.set(2.65,.14,RING.z);
        } else {
          mesh.scale.y = reduced.matches ? height : THREE.MathUtils.damp(mesh.scale.y,height,6,dt);
          mesh.position.y = mesh.scale.y/2;
          sprite.position.set(mesh.position.x,mesh.scale.y+.42+unit*14,-2);
        }
      }
      drawRequests();
      renderer.render(scene,camera);
      frame = 0;
      if (!reduced.matches || active.length) frame = requestAnimationFrame(tick);
    }
    const tick = safe(render);
    function invalidate(){
      if (!frame && visible && !document.hidden) frame = requestAnimationFrame(tick);
    }
    function visibility(){
      containerEl.toggleAttribute('data-visible',visible && !document.hidden);
      cancelAnimationFrame(frame);
      frame = 0;
      lastTime = 0;
      if (visible && !document.hidden){
        fit();
      } else {
        while(active.length) release(active.length-1);
      }
    }
    intersection = new IntersectionObserver(safe(([entry])=>{
      visible = entry.isIntersecting;
      visibility();
    }));
    intersection.observe(containerEl);
    resize = new ResizeObserver(safe(fit));
    resize.observe(containerEl);
    document.addEventListener('visibilitychange',safe(visibility),options);
    reduced.addEventListener('change',invalidate,options);
    document.addEventListener('promptprint:stats',safe(updateStats),options);
    if (compact) document.addEventListener('promptprint:ask',safe(e=>spawn(e.detail)),options);
    document.fonts.ready.then(safe(()=>{
      for (const route of Object.values(routes)) route.label.refresh();
      invalidate();
    }));
    canvas.addEventListener('pointerdown',safe(e=>{
      dragging = {x:e.clientX,angle};
      canvas.setPointerCapture(e.pointerId);
    }),options);
    canvas.addEventListener('pointermove',safe(e=>{
      if (!dragging) return;
      angle = THREE.MathUtils.clamp(dragging.angle+(e.clientX-dragging.x)*.12,-14,14);
      invalidate();
    }),options);
    canvas.addEventListener('lostpointercapture',()=>{dragging=null;},options);
  }
  safe(start)();
  return dispose;
}
