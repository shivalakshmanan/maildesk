// Draws each story's picture from its topic and title, since most newsletters carry no usable image.
// The topic picks the kind of drawing and the title seeds it, so a story always looks the same.
const hash=s=>{let h=2166136261;for(const c of String(s)){h^=c.charCodeAt(0);h=Math.imul(h,16777619)}return h>>>0};
const rng=s=>{let a=hash(s);return()=>{a=a+0x6D2B79F5|0;let t=Math.imul(a^a>>>15,1|a);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}};
const K={ink:'#1b1116',pink:'#ff9ec4',red:'#cf1020',blue:'#1d3fd6',sky:'#a9d8ff',yel:'#ffcf24',grn:'#0c5a3e',bone:'#fff4f0',or:'#ff6a2b',wine:'#7a0c2e'};
// [ground, form, light, shade, spark]
const PAL=[['pink','red','bone','wine','yel'],['yel','blue','bone','ink','red'],['sky','red','bone','wine','yel'],['blue','sky','bone','ink','yel'],['red','pink','bone','wine','yel'],['grn','pink','bone','ink','yel'],['or','blue','bone','ink','pink'],['pink','grn','bone','ink','yel'],['yel','red','bone','wine','sky'],['sky','blue','bone','ink','or']].map(p=>p.map(k=>K[k]));
const GR={Architecture:"arches",Design:"arches",Cities:"arches",Art:"arches","Real estate":"towers",Construction:"towers",Investing:"coins",Economy:"coins",Business:"coins",Philosophy:"sun",Spirituality:"sun",Psychology:"sun",Life:"sun",World:"sun",Travel:"sun",Politics:"sun",Sport:"sun",Celebrity:"sun",Tech:"pipes",AI:"pipes",Work:"pipes",Energy:"pipes",Books:"fan",Stories:"fan",Music:"fan",History:"fan",Language:"fan",Nature:"leaves",Climate:"leaves",Science:"leaves",Health:"leaves",Food:"leaves"};
const R=(x,y,w,h,f)=>`<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}"/>`,P=(d,f)=>`<path d="${d}" fill="${f}"/>`,C=(x,y,r,f)=>`<circle cx="${x}" cy="${y}" r="${r}" fill="${f}"/>`;
const G={
arches(r,[g,a,l,d,s]){ // a wall of openings, light from the left
 let o='';const u=100,cell=(x,y,w,h)=>{const k=r(),m=w*.13,X=x+m,W=w-2*m,B=y+h,rad=W/2,T=y+h*.12+rad,A=(i,f)=>P(`M${X+i} ${B}V${T}a${rad-i} ${rad-i} 0 0 1 ${W-2*i} 0V${B}z`,f);
  if(k<.6){o+=A(0,d)+P(`M${X+W*.34} ${B}V${T+rad*.12}a${rad*.86} ${rad*.98} 0 0 1 ${W*.66} ${-rad*.05}V${B}z`,k<.3?a:s)+P(`M${X+W*.34} ${B}L${X+W} ${B-h*.2}V${B}z`,l)}
  else if(k<.8){[a,l,s,d].forEach((f,i)=>o+=A(i*W*.115,f))}
  else if(k<.92){for(let i=0;i<5;i++)o+=R(x+i*w/5,y+h-(i+1)*h/5,w-i*w/5,h/5,i%2?a:l)}
  else o+=C(x+w/2,y+h/2,w*.36,l)+P(`M${x+w/2} ${y+h/2-w*.36}a${w*.36} ${w*.36} 0 0 1 0 ${w*.72}z`,s)};
 for(let x=0;x<400;){const w=r()<.45&&x<300?200:100;if(w===200)cell(x,0,200,300);else{const c=r()<.5?1:2;for(let y=0;y<3;y+=c)cell(x,y*u,100,Math.min(c,3-y)*u)}x+=w}return o},
towers(r,[g,a,l,d,s]){ // isometric blocks, three faces, one light
 let o=C(60+r()*280,70,38+r()*30,s);const w=46,q=23;for(let i=0;i<8;i++)for(let j=0;j<8;j++){const x=200+(j-i)*w,y=70+(i+j)*q;if(x<-50||x>450||r()<.22)continue;const h=18+Math.pow(r(),1.7)*(150),t=y-h,al=r()<.25;
  o+=P(`M${x-w} ${t}V${y+40}L${x} ${y+q+40}V${t+q}z`,al?s:a)+P(`M${x+w} ${t}V${y+40}L${x} ${y+q+40}V${t+q}z`,d)+P(`M${x-w} ${t}L${x} ${t-q}L${x+w} ${t}L${x} ${t+q}z`,l);
  if(h>50)for(let k=1;k<h/20;k++)o+=P(`M${x-w+9} ${t+8+k*20}l${w-18} ${(w-18)/2}v7l${18-w} ${(18-w)/2}z`,al?d:g)}return o},
coins(r,[g,a,l,d,s]){let o='',n=5+(r()*2|0),W=400/n,h=2+r()*3;for(let i=0;i<n;i++){h=Math.max(1.4,Math.min(9,h+(r()-.36)*4));const x=W*(i+.5),rx=W*.46,ry=rx*.34,t=17,al=r()<.3;
  for(let k=0;k<h;k++){const y=292-k*(t+3);o+=P(`M${x-rx} ${y-t}v${t}a${rx} ${ry} 0 0 0 ${2*rx} 0v${-t}z`,al?s:a)+P(`M${x+rx*.2} ${y+ry*.97}A${rx} ${ry} 0 0 0 ${x+rx} ${y}v${-t}h${-rx*.8}z`,d)+`<ellipse cx="${x}" cy="${y-t}" rx="${rx}" ry="${ry}" fill="${l}"/><ellipse cx="${x}" cy="${y-t}" rx="${rx*.68}" ry="${ry*.66}" fill="${al?s:a}"/>`}}return o},
sun(r,[g,a,l,d,s]){const y=150+r()*50,x=130+r()*140,R0=95+r()*35;let o='';[1.9,1.5,1.2].forEach((k,i)=>o+=`<circle cx="${x}" cy="${y}" r="${R0*k}" fill="none" stroke="${i%2?s:l}" stroke-width="${3+i*3}"/>`);o+=C(x,y,R0,a)+P(`M${x} ${y-R0}a${R0} ${R0} 0 0 1 0 ${2*R0}z`,s)+R(0,y,400,300,d);
 for(let i=0;i<9;i++){const w=R0*(1.05-i*.07)*(0.65+r()*.6),yy=y+8+i*i*1.5+i*5;o+=R(x-w,yy,w,5+i*.8,a)+R(x,yy,w,5+i*.8,s)}const b=x>200?70:330;return o+C(b,55+r()*50,16+r()*14,l)},
pipes(r,[g,a,l,d,s]){let o='';const u=r()<.5?100:67,n=Math.ceil(400/u);for(let i=0;i<n;i++)for(let j=0;j<Math.ceil(300/u);j++){const x=i*u,y=j*u,f=r()<.5,q=(cx,cy,a0)=>[[.68,d],[.6,a],[.5,l],[.4,a]].map(([k,c])=>`<path d="M${cx+(a0[0])*k*u} ${cy}A${k*u} ${k*u} 0 0 ${a0[2]} ${cx} ${cy+a0[1]*k*u}" fill="none" stroke="${c}" stroke-width="${u*.09}"/>`).join('');
  o+=`<svg x="${x}" y="${y}" width="${u+.5}" height="${u+.5}" viewBox="${x} ${y} ${u} ${u}">${r()<.12?C(x+u/2,y+u/2,u*.34,s)+C(x+u/2,y+u/2,u*.16,d):f?q(x,y,[1,1,1])+q(x+u,y+u,[-1,-1,1]):q(x+u,y,[-1,1,0])+q(x,y+u,[1,-1,0])}</svg>`}return o},
fan(r,[g,a,l,d,s]){let o='';const x=r()<.5?90+r()*60:250+r()*60,n=11,L=235+r()*50;for(let i=0;i<n;i++){const t=(-168+i*156/(n-1)),f=[a,l,s,l,a,d][(i+(r()*2|0))%6];o+=`<g transform="rotate(${t} ${x} 310)">${P(`M${x} 310L${x+L} ${310-46}q18 23 0 46z`,f)}${P(`M${x} 310L${x+L+7} 310q0 -12 -7 -20z`,d)}</g>`}return o+C(x,310,46,d)+C(x,310,22,s)},
leaves(r,[g,a,l,d,s]){let o=C(330-r()*260,80,44+r()*26,s);const n=3+(r()*2|0);for(let i=0;i<n;i++){const x=400*(i+.5)/n+(r()-.5)*30,top=20+r()*90,z=(46+r()*22)*(4/n),al=i%2;o+=R(x-2.5,top,5,300,d);for(let y=300;y>top;y-=z*.62)for(const e of[-1,1]){const yy=y-(e>0?z*.3:0),c=al?l:a;o+=P(`M${x} ${yy}q${e*z*.1} ${-z*.75} ${e*z} ${-z*.72}q${-e*z*.05} ${z*.7} ${-e*z} ${z*.72}z`,c)+P(`M${x} ${yy}L${x+e*z} ${yy-z*.72}q${-e*z*.05} ${z*.7} ${-e*z} ${z*.72}z`,al?a:d)}}return o}};

for (const box of document.querySelectorAll("[data-art]")) {
  const title = box.dataset.title, topic = box.dataset.art, palette = PAL[hash(title + topic) % PAL.length];
  box.innerHTML = `<svg viewBox="0 0 400 300" preserveAspectRatio="xMidYMid slice" aria-hidden="true">${R(-400, -400, 1200, 1100, palette[0])}${(G[GR[topic] || "sun"])(rng(title), palette)}</svg>`;
}
