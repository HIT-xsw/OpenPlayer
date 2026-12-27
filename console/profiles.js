"use strict";

// Only the selected seat's current projection is passed to a renderer.
// Display labels are optional. Unknown games still use the generic controls.
const OpenPlayerProfiles = (() => {
  const registry = new Map();
  const games = Object.create(null);
  const actions = Object.create(null);
  function register(key, game, title, labels, draw) {
    games[game] = title;
    Object.assign(actions, labels);
    if (draw) registry.set(key, draw);
  }

  const colors = {
    local:"#70c7ff", ally:"#4ef3c2", enemy:"#ff7e82", zone:"#ffd273",
    wall:"#7186a8", grid:"#26436a", text:"#d7e5fa",
  };
  const xy = p => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[1]);
  const xz = p => Array.isArray(p) && Number.isFinite(p[0]) && Number.isFinite(p[2]) ? [p[0],p[2]] : null;
  const round = n => Math.round(n * 10) / 10;
  const coords = p => xy(p) ? p.map(round).join(", ") : "未知";
  let history = [], lastScope, lastMs, lastTick;
  function trail(point, scope, ms, tick) {
    if (scope !== lastScope || (ms != null && (ms < lastMs || ms - lastMs > 1500)) ||
        (tick != null && tick < lastTick)) history = [];
    lastScope = scope;
    lastMs = ms;
    lastTick = tick;
    if (xy(point) && (!history.length || history.at(-1).some((v,i) => v !== point[i]))) {
      history.push(point);
      if (history.length > 64) history.shift();
    }
    return history;
  }
  function text(ctx, value, x, y, color = colors.text, align = "center") {
    ctx.fillStyle = color;
    ctx.textAlign = align;
    ctx.textBaseline = "middle";
    ctx.font = '600 11px "Segoe UI", "Microsoft YaHei UI", sans-serif';
    ctx.fillText(String(value), x, y);
  }
  function circle(ctx, x, y, r, fill) {
    ctx.fillStyle = fill;
    ctx.beginPath();
    ctx.arc(x,y,r,0,2*Math.PI);
    ctx.fill();
  }
  function grid(ctx, width, height, cols, rows) {
    const cell = Math.min((width - 16) / cols, (height - 16) / rows);
    const left = (width - cols * cell) / 2;
    const top = (height - rows * cell) / 2;
    ctx.fillStyle = "#193758";
    ctx.fillRect(left,top,cell * cols,cell * rows);
    ctx.strokeStyle = colors.grid;
    ctx.lineWidth = .8;
    ctx.beginPath();
    const stride = Math.max(1, Math.ceil(Math.max(cols,rows) / 48));
    for (let i=0; i<=cols; i+=stride) {
      ctx.moveTo(left + i*cell, top);
      ctx.lineTo(left + i*cell, top + rows*cell);
    }
    for (let i=0; i<=rows; i+=stride) {
      ctx.moveTo(left, top + i*cell);
      ctx.lineTo(left + cols*cell, top + i*cell);
    }
    ctx.stroke();
    return {
      cell, left, top,
      project:([x,y]) => [left + x*cell,top + y*cell],
      center:([x,y]) => [left + (x + .5)*cell,top + (y + .5)*cell],
    };
  }
  function dots(ctx, points, project, size) {
    points.forEach((p,i) => {
      ctx.globalAlpha = .2 + .6 * (i+1)/points.length;
      circle(ctx,...project(p),size,colors.local);
    });
    ctx.globalAlpha = 1;
  }

  function tanks({ctx,width,height,frame,remember}) {
    const [cols, rows] = frame.size || [];
    if (![cols,rows].every(v => Number.isInteger(v) && v > 0 && v <= 512)) return;
    const {cell,project,center} = grid(ctx,width,height,cols,rows);
    const me = frame.self, ally = frame.ally;
    for (const area of frame.zones || []) {
      const [x,y] = project([area.x,area.y]);
      ctx.fillStyle = "#ffce5333";
      ctx.fillRect(x,y,cell*area.width,cell*area.height);
      ctx.strokeStyle = colors.zone;
      ctx.lineWidth = 1.3;
      ctx.strokeRect(x,y,cell*area.width,cell*area.height);
    }
    ctx.fillStyle = colors.wall;
    for (const wall of frame.walls || []) {
      if (!xy(wall)) continue;
      const [x,y] = project(wall);
      ctx.fillRect(x+.5,y+.5,Math.max(1,cell-1),Math.max(1,cell-1));
    }
    dots(ctx,remember(me?.xy),center,Math.max(1.5,cell*.21));
    for (const shot of frame.shots || []) {
      if (xy(shot.xy)) circle(ctx,...center(shot.xy),Math.max(2,cell*.19),colors.zone);
    }
    const vehicle = (t,color) => {
      if (!xy(t?.xy)) return;
      const [x,y] = center(t.xy), r = Math.max(4,cell*.56);
      ctx.save();
      ctx.translate(x,y);
      circle(ctx,0,0,r+1.5,"#0b2543");
      circle(ctx,0,0,r,color);
      ctx.rotate((t.turret || 0) * Math.PI / 2);
      ctx.strokeStyle = "#10294e";
      ctx.lineWidth = Math.max(2,r*.42);
      ctx.beginPath();
      ctx.moveTo(0,1);
      ctx.lineTo(0,-r);
      ctx.stroke();
      ctx.restore();
    };
    for (const enemy of frame.enemies || []) vehicle(enemy,colors.enemy);
    vehicle(ally,colors.ally);
    vehicle(me,colors.local);
    const scores = Object.entries(frame.score || {}).map(([team,n]) => `${team} ${n}`);
    return {
      title:"战场视野", legend:[["local","本席"],["ally","队友"],["enemy","可见敌人"],["zone","占领区"],["wall","墙"]],
      caption:`本席 (${coords(me?.xy)})　队友 (${coords(ally?.xy)})`,
      stats:scores.join("　") || `${cols} × ${rows}`,
    };
  }

  function minecraft({ctx,width,height,frame,remember}) {
    const me = xz(frame.position);
    if (!me) return;
    const leader = xz(frame.leader_position);
    const target = xz(frame.target);
    const path = remember(me,frame.dimension);
    const points = [me,leader,target,...path].filter(Boolean);
    const span = axis => {
      const a = points.map(p=>p[axis]);
      return [Math.min(...a),Math.max(...a)];
    };
    const [x0,x1] = span(0), [z0,z1] = span(1);
    const scale = Math.max((x1-x0+6)/(width-16),(z1-z0+6)/(height-16),1/26);
    const cols = Math.max(1,Math.ceil((width-16)*scale));
    const rows = Math.max(1,Math.ceil((height-16)*scale));
    if (cols > 100000 || rows > 100000) return;
    const {cell,project} = grid(ctx,width,height,cols,rows);
    const originX = Math.floor((x0+x1-cols)/2), originZ = Math.floor((z0+z1-rows)/2);
    const plot = ([x,z]) => project([x-originX,z-originZ]);
    dots(ctx,path,plot,2.3);
    if (target) {
      const [x,y] = plot(target);
      ctx.strokeStyle = colors.zone;
      ctx.lineWidth = 2;
      ctx.strokeRect(x,y,cell,cell);
    }
    const marker = (p,color,caption,dy) => {
      const [x,y] = plot(p);
      circle(ctx,x,y,12,color+"2e");
      circle(ctx,x,y,8,"#0d294a");
      circle(ctx,x,y,5.5,color);
      text(ctx,caption,x,y+dy,color);
    };
    const dy = leader && me[1] < leader[1] ? -20 : 20;
    if (leader) marker(leader,colors.ally,"队友",-dy);
    marker(me,colors.local,"本席",dy);
    text(ctx,"−Z ↑",width-13,19,colors.text,"right");
    text(ctx,"+X →",width-13,height-18,colors.text,"right");
    const dist = leader ? Math.hypot(leader[0]-me[0],leader[1]-me[1]) : null;
    const activity = frame.digging ? "采集中" : frame.moving ? "移动中" : "静止";
    return {
      title:"位置与轨迹",
      legend:[["local","本席轨迹"],["ally","队友"],["zone","采集目标"]],
      caption:`本席 (${coords(me)})　队友 (${coords(leader)})`,
      stats:`${activity}　${dist === null ? "队友不可见" : `相距 ${round(dist)} 格`}`,
    };
  }

  register("stereotanks.grid@1","org.openplayer.stereotanks","StereoTanks",
    {"stereotanks.guard@1":"守点"},tanks);
  register("minecraft.java@1","org.openplayer.minecraft-java","Minecraft Java",
    {"minecraft.collect@1":"采集"},minecraft);
  register(null,"demo.training","协作训练场");
  register(null,"demo.cards","回合牌桌");

  function paint(canvas, seat, match, ms) {
    const key = Object.keys(seat?.view || {}).find(k => registry.has(k));
    if (!key) { history = []; return; }
    const width = canvas.clientWidth, height = canvas.clientHeight;
    const ratio = Math.min(2,window.devicePixelRatio || 1);
    const ctx = canvas.getContext("2d");
    canvas.width = Math.round(width*ratio);
    canvas.height = Math.round(height*ratio);
    ctx.scale(ratio,ratio);
    try {
      return registry.get(key)({
        ctx,width,height,frame:seat.view[key],
        remember:(point,world) => trail(point,JSON.stringify([match,seat.id,key,world]),ms,seat.tick),
      });
    } catch { history = []; }
  }
  return {games,actions,paint,reset:() => { history = []; },
    has:seat => Object.keys(seat?.view || {}).some(key => registry.has(key))};
})();
