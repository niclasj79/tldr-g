// Canvas adaptation of the After Hours receipt. The two shells, steel bands
// and latch share the film's geometry. Scroll controls their separation.
function createReceiptArt({ctx: c, bead, trace, curve, requestPaint}) {
  const { TAU: tau, random, clamp, ease, mix } = AtlasSphere;
  const { sin, cos, min, PI } = Math;
  const cool = '#85fff0', warm = '#ffcb79';
  const colors = {aqua: cool, white: '#f0faff', silver: '#c4e6ff', amber: warm, pass: '#44f68a', fail: '#ff4555'};
  const seed = random(4307);
  const motes = Array.from({length: 68}, () => [seed(), seed(), seed(), seed()]);
  const A = {};
  let T = 0;
  const normal = () => { c.globalCompositeOperation = 'source-over'; };
  const add = () => { c.globalCompositeOperation = 'lighter'; };
  const alpha = a => { c.globalAlpha = clamp(a); };
  function img(image, x, y, w, h, opacity) {
    if (!image?.naturalWidth) return;
    alpha(opacity);
    c.drawImage(image, x, y, w, h);
  }
  function linear(x, y, X, Y, stops) {
    const grad = c.createLinearGradient(x, y, X, Y);
    stops.forEach(([at, color]) => grad.addColorStop(at, color));
    return grad;
  }
  function dot(x, y, r, color, a) {
    c.beginPath();
    c.arc(x, y, r, 0, tau);
    c.fillStyle = colors[color] || color;
    alpha(a);
    c.fill();
  }
  function glow(x, y, r, color, a) {
    const gradient = c.createRadialGradient(x, y, 0, x, y, r);
    gradient.addColorStop(0, colors[color]);
    gradient.addColorStop(1, colors[color] + '00');
    dot(x, y, r, gradient, a);
  }
  function flash(x, y, r, color, a) {
    glow(x, y, r, color, a * .25);
    glow(x, y, r * .34, color, a);
    dot(x, y, r * .046, color, a);
  }
  function ellipse(x, y, rx, ry, tilt, color, a, width, start = 0, end = tau) {
    c.beginPath();
    c.ellipse(x, y, rx, ry, tilt, start, end);
    c.strokeStyle = color;
    alpha(a);
    c.lineWidth = width;
    c.stroke();
  }
  function line(x, y, X, Y, color, a, width) {
    c.beginPath();
    c.moveTo(x, y);
    c.lineTo(X, Y);
    c.strokeStyle = color;
    c.lineWidth = width;
    alpha(a);
    c.stroke();
  }

  /* Two glass caps, unhinged. The steel bands each carry half of a magnetic channel. */
  function steel(r){
   let shift=.033*sin(T*1.88);
   return linear(-r,0,r,0,[[0,'#1b303a'],[.052,'#a5bac6'],[.076,'#f1ffff'],[.15+shift,'#718a9a'],[.207+shift,'#334555'],[.303,'#a4b7c5'],[.387,'#edffff'],[.439,'#b4c6ce'],[.54+shift,'#263b49'],[.626+shift,'#7793ab'],[.67+shift,'#b6cfd3'],[.72,'#fff8dd'],[.84,'#30495e'],[.923,'#95adbf'],[.97,'#c7e9f9'],[1,'#305263']])
  }
  function hemisphere(r,dir,gap,opacity,close){
   if(opacity<.003)return;
   c.save();c.translate(0,gap*dir);
   const top=dir<0, d=r*(.057+.058*(1-close)),w=.997*r,metal=steel(r);
   const start=top?PI:0;
   c.save();c.beginPath();c.arc(0,0,r,start,start+PI);c.ellipse(0,0,r,d,0,start+PI,start+tau);c.closePath();c.clip();
   normal();dot(0,0,r,'#052133',opacity*.53);
   img(A.aqua,-r,-r,r*2,r*2,.4*opacity);
   add();img(A.shell,-r,-r,2*r,2*r,.94*opacity);
   ellipse(0,0,r*.991,r*.991,0,'#d7f9ff',.85*opacity,.005*r);
   ellipse(0,0,r*.977,r*.977,0,'#5bdece',.53*opacity,.008*r);
   ellipse(0,0,r*.941,r*.941,0,'#a0dfff',.46*opacity,.004*r);
   ellipse(0,0,r*.912,r*.9,.4,'#ffdea6',.53*opacity,.004*r,.65,2.44);
   ellipse(0,0,r*.856,r*.828,.18,'#d7feff',.45*opacity,.007*r,3.37,4.23);
   let z=sin(T*1.12)*.15;
   ellipse(0,0,r*.784,r*.841,z,'#dcfcff',opacity*.58,.025*r,3.941,4.53);
   for(let j=0;j<(innerWidth < 600 ? 34 : 68);j++){
    const [u,v,q,b]=motes[j];
    let th=tau*u+.23*T,rho=.55+.407*v;
    let xx=rho*r*cos(th),yy=rho*r*sin(th);
    dot(xx,yy,r*.006*b,q<.43?'aqua':'white',opacity*(.34+.3*cos(T*2+j)));
    if(b>.79)glow(xx,yy,r*.079,'aqua',opacity*.4)
   }
   c.restore();
   add();let z1=top?3.94+.155*sin(T):.81+.207*cos(T);
   flash(r*.986*cos(z1),r*.986*sin(z1),r*.316,'silver',opacity*.96);
   if(!top){
    normal();c.beginPath();c.ellipse(0,0,w,d,0,0,tau);c.fillStyle='#15394b';alpha(opacity*.61*(1-close));c.fill();
    add();ellipse(0,0,w,d,0,'#d5ffff',opacity*.96*(1-close),1.74);
    ellipse(0,0,w*.95,d*.84,0,cool,opacity*.92*(1-close),1.4);
   }
   normal();
   const h=dir*.074*r;
   c.beginPath();c.moveTo(w,0);c.ellipse(0,0,w,d,0,0,PI);c.lineTo(-w,h);c.ellipse(0,h,w,d,0,PI,0,true);c.closePath();
   c.fillStyle=metal;alpha(opacity);c.fill();
   ellipse(0,0,w,d,0,'#111f2a',.91*opacity,.016*r,0,PI);
   ellipse(0,h,w,d,0,'#cde4e9',.91*opacity,.006*r,0,PI);
   ellipse(0,h*.84,w,d,0,'#203646',.71*opacity,.005*r,0,PI);
   ellipse(0,h*.66,w,d,0,'#f2ffff',.76*opacity,.003*r,0,PI);
   if(r>115)for(let i=0;i<130;i++){
    const th=(i+.5)*PI/130;
    const x=w*cos(th),y=d*sin(th);
    line(x,y+.13*h,x,y+(i%5?.28:.49)*h,'#0e293a',.7*opacity,.003*r)
   }
   add();ellipse(0,0,w,d,0,close>.87?cool:warm,.96*opacity,.009*r,0,PI);
   ellipse(0,0,w,d,0,close>.87?cool:warm,.18*opacity,.041*r,0,PI);
   flash(w*.76,.63*d+.34*h,r*.205,'silver',opacity*.66);
   c.restore()
  }
  function badge(r,y,op,locked,result){
   if(op<.002)return;
   c.save();c.translate(0,y);
   normal();dot(0,0,r*1.04,'#041728',op);
   ellipse(0,0,r*.956,r*.956,0,steel(r),op,r*.123);
   dot(0,0,r*.89,'#082530',op);
   img(A.shell,-r*.88,-r*.88,1.76*r,1.76*r,op*.58);
   const checked = result === 'pass' || result === 'fail';
   const k = checked ? result : 'amber', ink = colors[k];
   add();glow(0,0,1.28*r,k,op*locked*.57);
   ellipse(0,0,r*.73,r*.73,0,ink,op*locked,r*.026);
   const a = checked ? 0 : op * locked;
   c.strokeStyle=ink;c.lineWidth=.066*r;c.lineJoin='round';c.lineCap='round';alpha(a);
   c.beginPath();c.arc(0,-.139*r,r*.223,PI,tau);c.lineTo(.223*r,.017*r);c.moveTo(-.223*r,-.139*r);c.lineTo(-.223*r,.017*r);c.stroke();
   c.beginPath();c.roundRect(-.338*r,-.03*r,r*.676,r*.436,.066*r);c.stroke();
   dot(0,.154*r,r*.057,ink,a);
   if (checked) {
     normal();
     dot(0,0,r*.69,result === 'pass' ? '#032d1b' : '#380812',op);
     c.beginPath();
     if (result === 'pass') {
       c.moveTo(-r*.38,0); c.lineTo(-r*.09,r*.28); c.lineTo(r*.4,-r*.31);
     } else {
       c.moveTo(-r*.31,-r*.31); c.lineTo(r*.31,r*.31);
       c.moveTo(-r*.31,r*.31); c.lineTo(r*.31,-r*.31);
     }
     c.strokeStyle = ink;
     c.lineWidth = r * .14;
     alpha(op * locked);
     c.stroke();
   }
   c.restore()
  }
  function load() {
    for (const [layer, file] of [['aqua','aqua'], ['shell','glass']]) {
      const image = A[layer] = new Image();
      image.onload = requestPaint;
      image.src = 'assets/seal-' + file + '.webp';
    }
  }

  return function drawReceipt(x, y, radius, p, time, result) {
    if (!A.shell) load();
    T = time;
    const gather = ease(p / .24);
    const pull = clamp((p - .21) / .16);
    const opening = 1 - .19 * gather - .81 * pull ** 5;
    const locked = ease((p - .37) / .09);
    const echo = Math.max(0, p - .37);
    const r = radius * (1 + locked * .12);
    const closure = 1 - min(1, opening * 2.7);
    c.save();
    c.translate(x, y + r * .036 * Math.exp(-echo * 28) * sin(echo * 123));
    c.rotate(mix(-.11, -.045, locked));
    add();
    glow(0, 0, 1.8 * r, 'aqua', .22);
    for (const dir of [-1, 1]) hemisphere(r, dir, r * .52 * opening, 1, closure);
    normal();
    c.globalAlpha = 1;
    const centers = [[-.37 * r, -.33 * r], [.32 * r, -.31 * r]];
    for (let i = 0; i < 10; i++) {
      const angle = time * .16 + i * tau / 10;
      const distance = r * (.62 + .12 * sin(i * 19) + (1 - gather) * .81);
      const pt = [distance * cos(angle), distance * sin(angle)];
      trace(curve(centers[i % 2], pt, .11), i % 2 ? 'ice' : 'gold', .35, .9);
      bead(...pt, r * (.03 + .012 * cos(i)), i % 2 ? 'ice' : 'teal', .91, i);
    }
    trace(curve(...centers, -.2), 'gold', .87, 1.25);
    centers.forEach(([cx, cy], i) => bead(cx, cy, r * .128, i ? 'teal' : 'gold', 1, i));
    if (locked) {
      normal();
      alpha(locked);
      c.fillStyle = colors[result] || cool;
      c.font = '550 ' + Math.max(10, r * .13) + 'px "Geist Mono", monospace';
      c.textAlign = 'center';
      c.fillText(result === 'fail' ? 'ALTERED' : result === 'pass' ? 'VERIFIED' : 'SIGNED', 0, r * .63);
    }
    badge(Math.max(17, r * .32), .057 * r, closure, locked, result);
    c.restore();
  };
}
