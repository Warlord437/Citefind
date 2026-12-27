// The cartoon on the home page, drawn live. t is the time in seconds, and each scene is one function.
// The music and effects in citefind-film.mp3 were made for this film from plain sine waves and noise. No samples or outside tracks.
{
// Cut paper characters and props. Origin of a character is the ground between its feet.
const C={ink:'#10162F',sun:'#FFD91A',tomato:'#FF4A2E',leaf:'#00A36C',blue:'#2350F0',blueD:'#1A3DC0',pink:'#FF9CC4',pinkD:'#F277AB',orange:'#FF8B1A',orangeD:'#E56F00',sky:'#BFE4FF',skyD:'#8CCBF7',mint:'#A8EBCB',mintD:'#74D3A7',white:'#FFFFFF',line:'#C5CEE3',night:'#26305C'};
const rnd=s=>{let a=s*9301+49297;return()=>{a=(a*9301+49297)%233280;return a/233280}};
const g=(t,s,o='')=>`<g transform="${t}" ${o}>${s}</g>`;
const at=(x,y,s,k=1,r=0)=>g(`translate(${x} ${y})${r?` rotate(${r})`:''}${k!==1?` scale(${k})`:''}`,s);
// a quadrilateral cut by hand
const cut=(x,y,w,h,fill,seed=1,j=5)=>{const r=rnd(seed),q=()=>((r()-.5)*2*j).toFixed(1)*1;return `<path d="M${x+q()} ${y+q()}L${x+w/2} ${y+q()/2}L${x+w+q()} ${y+q()}L${x+w+q()} ${y+h+q()}L${x+w/2} ${y+h+q()/2}L${x+q()} ${y+h+q()}Z" fill="${fill}"/>`};
const arm=(x1,y1,x2,y2,c,b=12,w=13)=>{const mx=(x1+x2)/2+b*(y2-y1>0?1:-1)*.6,my=(y1+y2)/2+b;return `<path d="M${x1} ${y1}Q${mx} ${my} ${x2} ${y2}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round"/><circle cx="${x2}" cy="${y2}" r="${w*.72}" fill="${c}"/>`};
const eyes=(x,y,gap,r,look=[0,0],blink)=>[-1,1].map(s=>blink?`<path d="M${x+s*gap-r*.8} ${y}h${r*1.6}" stroke="${C.ink}" stroke-width="5" stroke-linecap="round"/>`:`<circle cx="${x+s*gap}" cy="${y}" r="${r}" fill="#fff"/><circle cx="${x+s*gap+look[0]*r*.42}" cy="${y+look[1]*r*.42}" r="${r*.52}" fill="${C.ink}"/>`).join('');
const mouths={smile:(x,y)=>`<path d="M${x-13} ${y}q13 13 26 0" fill="none" stroke="${C.ink}" stroke-width="5" stroke-linecap="round"/>`,flat:(x,y)=>`<path d="M${x-10} ${y+4}h20" stroke="${C.ink}" stroke-width="5" stroke-linecap="round"/>`,o:(x,y)=>`<ellipse cx="${x}" cy="${y+5}" rx="7" ry="9" fill="${C.ink}"/>`,talk:(x,y)=>`<path d="M${x-14} ${y-2}h28q-2 20 -14 20t-14-20z" fill="${C.ink}"/>`,sad:(x,y)=>`<path d="M${x-12} ${y+9}q12-12 24 0" fill="none" stroke="${C.ink}" stroke-width="5" stroke-linecap="round"/>`};
const legs=(a,b,c=C.ink)=>`<path d="M${a} -34V-6h-9M${b} -34V-6h9" fill="none" stroke="${c}" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>`;
function agent(kind,{look=[0,0],mouth='smile',l,r,blink,behind=''}={}){
 const B={
  blue:{c:C.blue,d:C.blueD,b:`<path d="M-60 -28L-66 -178L-44 -172L-30 -200L-12 -174L8 -204L24 -174L50 -196L64 -174L60 -28Z" fill="${C.blue}"/>`,e:[0,-130,24,17],m:[0,-96],s:[-58,58,-92],L:[-28,28]},
  pink:{c:C.pink,d:C.pinkD,b:`<path d="M-74 -28C-80 -96 -78 -124 -62 -146L-66 -186L-34 -166Q0 -178 34 -166L68 -188L62 -146C78 -122 80 -92 74 -28Z" fill="${C.pink}"/>`,e:[0,-118,26,18],m:[0,-84],s:[-70,70,-82],L:[-34,34]},
  orange:{c:C.orange,d:C.orangeD,b:`<path d="M-66 -28Q-70 -70 -44 -118Q-30 -190 4 -192Q34 -188 44 -122Q72 -72 66 -28Z" fill="${C.orange}"/><path d="M2 -188q-4-26 16-32" fill="none" stroke="${C.orangeD}" stroke-width="9" stroke-linecap="round"/>`,e:[2,-130,19,15],m:[2,-98],s:[-56,56,-84],L:[-30,30]},
  mint:{c:C.mintD,d:C.leaf,b:`<path d="M-56 -28L-70 -96L-52 -160L0 -182L52 -160L70 -96L56 -28Z" fill="${C.mintD}"/>`,e:[0,-116,24,17],m:[0,-82],s:[-62,62,-80],L:[-28,28]}}[kind];
 return behind+legs(...B.L)+(l?arm(B.s[0]+6,B.s[2],...l,B.d):'')+B.b+eyes(...B.e,look,blink)+mouths[mouth](...B.m)+(r?arm(B.s[1]-6,B.s[2],...r,B.d):'');
}
// Citefind: a magnifying glass with eyes
function lens({look=[0,.6],mouth='flat',l,r,blink}={}){
 return legs(-14,14)+(l?arm(-10,-78,...l,C.ink,10,12):'')+`<path d="M-17 -30L-15 -122H15L17 -30Z" fill="${C.ink}"/><path d="M-17 -64L-16 -80H16L17 -64Z" fill="${C.sun}"/><circle cx="0" cy="-178" r="68" fill="${C.ink}"/><circle cx="0" cy="-178" r="51" fill="${C.sky}"/><path d="M-36 -196A42 42 0 0 1 -14 -216" fill="none" stroke="#fff" stroke-width="7" stroke-linecap="round"/>`+eyes(0,-180,19,17,look,blink)+mouths[mouth](0,-150)+(r?arm(10,-78,...r,C.ink,10,12):'');
}
const stamper=(x,y,c=C.tomato)=>at(x,y,`<rect x="-9" y="-46" width="18" height="34" rx="8" fill="${C.orange}"/><circle cx="0" cy="-50" r="15" fill="${C.orangeD}"/><path d="M-34 -16H34L38 4H-38Z" fill="${c}"/>`);
const bars=(x,y,w,n,gap=17,c=C.line,seed=3)=>{const r=rnd(seed);return Array.from({length:n},(_,i)=>`<path d="M${x} ${y+i*gap}h${(w*(i===n-1?.55:.82+r()*.18)).toFixed(0)}" stroke="${c}" stroke-width="7" stroke-linecap="round"/>`).join('')};
const page=(w,h,{lines=6,mark=-1,seed=2,tag='',tagc=C.tomato,c=C.white}={})=>{const n=lines,gap=(h-44)/n;return `<path d="M0 0H${w-26}L${w} 26V${h}L0 ${h+2}Z" fill="${c}"/><path d="M${w-26} 0L${w} 26L${w-28} 28Z" fill="${C.line}"/>`+(mark>=0?`<path d="M10 ${28+mark*gap-10}L${w-12} ${26+mark*gap-10}L${w-10} ${28+mark*gap+10}L8 ${30+mark*gap+10}Z" fill="${C.sun}"/>`:'')+Array.from({length:n},(_,i)=>`<path d="M18 ${28+i*gap}h${(w-(i===0?60:38))*(i===n-1?.5:1)}" stroke="${i===mark?C.ink:C.line}" stroke-width="6" stroke-linecap="round"/>`).join('')+(tag?`<path d="M-8 ${h-34}H${tag.length*13+16}V${h-8}H-8Z" fill="${tagc}"/>`+txt(4,h-14,tag,17,'#fff',900):'')};
const note=(w,h,c,{lines=3,bad=-1}={})=>`<path d="M0 3L${w-3} 0L${w} ${h-14}L${w-16} ${h}L3 ${h-2}Z" fill="${c}"/><path d="M${w} ${h-14}L${w-16} ${h}L${w-17} ${h-16}Z" fill="#10162F" fill-opacity=".18"/>`+Array.from({length:lines},(_,i)=>{const y=h*.24+i*(h*.56/Math.max(1,lines-1||1));return i===bad?`<path d="M${w*.14} ${y}l8-7 8 7 8-7 8 7 8-7 8 7 8-7" fill="none" stroke="${C.tomato}" stroke-width="6" stroke-linecap="round" stroke-linejoin="round"/>`:`<path d="M${w*.14} ${y}h${w*(i===lines-1?.45:.7)}" stroke="${C.ink}" stroke-width="6" stroke-linecap="round"/>`}).join('');
const seal=k=>{if(k==='ok'){let p='';for(let i=0;i<24;i++){const a=i*Math.PI/12,r=i%2?44:52;p+=`${i?'L':'M'}${(r*Math.cos(a)).toFixed(1)} ${(r*Math.sin(a)).toFixed(1)}`}return `<path d="${p}Z" fill="${C.leaf}"/><path d="M-22 2l15 16 30-34" fill="none" stroke="#fff" stroke-width="12" stroke-linecap="round" stroke-linejoin="round"/>`}
 if(k==='no')return `<path d="M-20 -48L22 -47L49 -19L47 21L20 48L-21 47L-48 20L-47 -21Z" fill="${C.tomato}"/><path d="M-18 -18L18 18M18 -18L-18 18" stroke="#fff" stroke-width="13" stroke-linecap="round"/>`;
 return `<path d="M-44 -46L45 -42L47 43L-46 46Z" fill="${C.night}"/><path d="M-15 -13q0-17 16-17t16 15q0 10-10 14t-6 13" fill="none" stroke="#fff" stroke-width="10" stroke-linecap="round"/><circle cx="1" cy="28" r="6.5" fill="#fff"/>`};
const folder=(w,h,c=C.blue,d=C.blueD)=>`<path d="M0 ${h*.1}L${w*.06} 0H${w*.36}L${w*.43} ${h*.1}H${w}V${h}H0Z" fill="${d}"/>`;
const folderF=(w,h,c=C.blue)=>`<path d="M-6 ${h*.32}L${w+6} ${h*.28}L${w-4} ${h}H4Z" fill="${c}"/>`;
const bin=(w=110,h=100)=>`<path d="M0 0H${w}L${w-14} ${h}H14Z" fill="${C.night}"/><path d="M-8 -12H${w+8}V6H-8Z" fill="${C.ink}"/>`;
const txt=(x,y,s,size=24,fill=C.ink,weight=700,anchor='start',fam='')=>`<text x="${x}" y="${y}" font-size="${size}" fill="${fill}" font-weight="${weight}" text-anchor="${anchor}" class="${fam||(weight>=900?'d':'b')}">${String(s).replace(/&/g,'&amp;')}</text>`;
const arrow=(d,c=C.ink,w=9)=>{const n=d.match(/-?[\d.]+/g).map(Number),[a,b,x,y]=n.slice(-4),t=Math.atan2(y-b,x-a),q=(o,l)=>`${(x-l*Math.cos(t+o)).toFixed(1)} ${(y-l*Math.sin(t+o)).toFixed(1)}`;return `<path d="${d}M${q(.6,24)}L${x} ${y}L${q(-.6,24)}" fill="none" stroke="${c}" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/>`};
const moustache=(x,y,k=1)=>at(x,y,`<path d="M0 0C-10 -14 -30 -14 -40 4C-46 12 -56 8 -58 2C-56 24 -20 28 0 10C20 28 56 24 58 2C56 8 46 12 40 4C30 -14 10 -14 0 0Z" fill="${C.ink}"/>`,k);
const bubble=(x,y,w,h,c='#fff',tx=30,flip)=>`<path d="M${x} ${y+4}L${x+w-3} ${y}L${x+w} ${y+h}L${x+tx+34} ${y+h-1}L${flip?x+tx+46:x+tx-10} ${y+h+30}L${x+tx} ${y+h}L${x+4} ${y+h}Z" fill="${c}"/>`;
function person({l,r,look=[0,0],mouth='smile',shirt=C.tomato,sd='#D9331A'}={}){const skin='#8A5433';
 return `<path d="M-18 -44V-6h-10M18 -44V-6h10" fill="none" stroke="${C.ink}" stroke-width="15" stroke-linecap="round" stroke-linejoin="round"/>`+(l?arm(-34,-104,...l,sd,10,17)+`<circle cx="${l[0]}" cy="${l[1]}" r="12" fill="${skin}"/>`:'')+`<path d="M-46 -34L-42 -112Q-30 -128 0 -128Q30 -128 42 -112L46 -34Z" fill="${shirt}"/><path d="M-12 -140h24v18q-12 10-24 0z" fill="#744428"/><path d="M-38 -176Q-40 -138 0 -134Q40 -138 38 -176Q38 -206 0 -208Q-38 -206 -38 -176Z" fill="${skin}"/><path d="M-44 -168Q-54 -222 -8 -228Q46 -234 46 -168Q36 -178 32 -194Q0 -186 -24 -198Q-34 -186 -44 -168Z" fill="${C.ink}"/>`+eyes(0,-170,15,8,look)+mouths[mouth](0,-152)+(r?arm(34,-104,...r,sd,10,17)+`<circle cx="${r[0]}" cy="${r[1]}" r="12" fill="${skin}"/>`:'')}

const cl=x=>x<0?0:x>1?1:x,P=(t,a,b)=>cl((t-a)/(b-a)),io=x=>x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2,out=x=>1-Math.pow(1-x,3),back=x=>x<=0?0:x>=1?1:1+2.2*Math.pow(x-1,3)+1.2*Math.pow(x-1,2),L=(a,b,x)=>a+(b-a)*x;
const G=612;
const cap=(s,t,a,b,fill=C.ink,y=104,size=50)=>{if(t<a||t>b)return'';const x=back(P(t,a,a+.45)),o=1-P(t,b-.2,b);return `<g opacity="${o}" transform="translate(640 ${y}) scale(${.8+.2*x})">${txt(0,0,s,size,fill,900,'middle')}</g>`};
const floor=c=>`<path d="M0 ${G-8}L1280 ${G-14}V720H0Z" fill="${c}"/>`,bg=c=>`<path d="M0 0H1280V720H0Z" fill="${c}"/>`;
const bob=(t,s=0)=>Math.sin(t*5+s)*3;
// breathing, blinking wrapper
const who=(x,y,k,fn,o,t,seed=0,jump=0)=>{const b=((t+seed*1.7)%3.1)<.12,q=1+Math.sin(t*4.2+seed)*.012;return `<g transform="translate(${x} ${y-jump}) scale(${k/ q} ${k*q})">${fn({...o,blink:b})}</g>`};
const words=(w,lines,c,o={})=>`<path d="M0 3L${w-3} 0L${w} ${lines.length*30+20}L${w-18} ${lines.length*30+36}L3 ${lines.length*30+34}Z" fill="${c}"/>`+lines.map((l,i)=>txt(16,38+i*30,l,o.size||24,o.fill||C.ink,700)).join('');
const FL=['"My Sentimental Friend" is a','song written by Geoff Stephens','and John Carter and performed','by the Herman\'s Hermits.'];
const bigfile=(k,hl=[])=>`<path d="M0 0H384L420 36V330L0 334Z" fill="#fff"/><path d="M384 0L420 36L382 38Z" fill="${C.line}"/>`+txt(26,46,'My Sentimental Friend.txt',18,'#5B6685',700)+hl.map(([l,x,w,p])=>`<path d="M${20+x} ${72+l*38}h${w*p}v34h${-w*p}z" fill="${C.sun}"/>`).join('')+FL.map((l,i)=>txt(26,97+i*38,l,24,C.ink,700)).join('')+[0,1,2].map(i=>`<path d="M26 ${250+i*24}h${[350,330,190][i]}" stroke="${C.line}" stroke-width="8" stroke-linecap="round"/>`).join('');
function s1(t){ // the mistake spreads
 const pan=io(P(t,4.1,5.1))*620+io(P(t,6.3,7.2))*560;let s=bg(C.sun)+floor(C.orange);
 let w='';w+=at(70,190+Math.min(0,-400+400*back(P(t,.1,.7))),bigfile(1));
 const wr=P(t,1.7,2.3);
 w+=who(650,G,1.15,o=>agent('blue',o),{look:t<1.7?[-1,-.2]:t<4?[.8,-.2]:[1,0],mouth:t<1.7?'flat':'talk',l:[-90,-60],r:[96,-120]},t,1);
 const pass=(a,b,x0,x1)=>{const p=io(P(t,a,b));return[L(x0,x1,p),-Math.sin(p*Math.PI)*70]};
 let nx=715,ny=310,[a1,h1]=pass(4.2,5,0,470),[a2,h2]=pass(5.4,6,0,330),[a3,h3]=pass(6.5,7.1,0,330);
 nx+=a1+a2+a3;ny+=h1+h2+h3;
 w+=who(1330,G,1.1,o=>agent('pink',o),{look:t>5.4?[1,0]:[-1,-.2],mouth:t>5?'talk':'smile',l:[-96,-120],r:[96,-120]},t,2,Math.abs(Math.sin(P(t,5,5.4)*Math.PI))*26);
 w+=who(1650,G,1.1,o=>agent('orange',o),{look:t>6.5?[1,0]:[-1,-.2],mouth:t>6?'talk':'o',l:[-90,-120],r:[90,-120]},t,3,Math.abs(Math.sin(P(t,6,6.4)*Math.PI))*26);
 w+=who(1985,G,1.1,o=>agent('mint',o),{look:t>7.3?[1,-.2]:[-1,-.2],mouth:t>7.2?'talk':'smile',l:[-90,-120],r:[90,-100]},t,4,Math.abs(Math.sin(P(t,7.1,7.5)*Math.PI))*26);
 w+=who(2290,G,1.15,o=>person(o),{look:[-1,0],mouth:t>8?'smile':'flat',l:[-62,-60],r:[60,-60]},t,5);
 if(wr>0)w+=`<g transform="translate(${nx} ${ny}) rotate(-5) scale(${back(wr)})">${words(214,['performed by','The Hollies'],C.pink)}${t>2.6?`<path d="M14 82q12-10 24 0t24 0 24 0 24 0 24 0" fill="none" stroke="${C.tomato}" stroke-width="6" stroke-linecap="round" stroke-dasharray="160" stroke-dashoffset="${160*(1-P(t,2.6,3.1))}"/>`:''}</g>`;
 if(t>7.6){const k=back(P(t,7.6,8));w+=`<g transform="translate(1980 330) scale(${k})">${bubble(-20,-120,280,80,'#fff',30,1)}${txt(120,-68,'The Hollies!',30,C.tomato,900,'middle')}</g>`}
 s+=g(`translate(${-pan} 0)`,w);
 return s+cap('An AI agent reads a file',t,.2,2)+cap('It writes one wrong word',t,2.1,4.1)+cap('Nobody checks the note',t,4.3,7.2)+cap('Now the mistake is the answer',t,7.4,9.5)}
function check(t,q){ // t local
 const {lines,col,hl,ok}=q;let s=bg(C.sky)+floor(C.blue);const T=q.t0||0;
 const drop=q.drop?back(P(t,.3,.9)):1,slam=T+3.4,sh=t>slam&&t<slam+.3?Math.sin(t*90)*7*(1-(t-slam)/.3):0;
 s+=at(110,G-172+0,`<g transform="translate(0 0)"></g>`);
 let w=who(112,G,1.05,o=>agent('blue',o),{look:[1,-.1],mouth:t<T+1.2?'talk':ok?'smile':'flat',l:[-60,-50],r:[92,t<T+1.4?-140:-70]},t,1);
 w+=at(620,176,bigfile(1,hl.map(([l,x,wd],i)=>[l,x,wd,io(P(t,T+1.8+i*.35,T+2.2+i*.35))])));
 const st=t<slam-.25?0:t<slam?io(P(t,slam-.25,slam)):1-io(P(t,slam+.25,slam+.6));
 const lx=t<T+1.3?430:L(430,470,io(P(t,T+1.3,T+1.8)));
 w+=who(lx,G-(1-drop)*700,1.35,o=>lens(o)+stamper(L(84,40,st),L(-100,-54,st),ok?C.leaf:C.tomato),{look:t<T+1.3?[-1,.2]:t<slam-.4?[1,-.3]:[.2,1],mouth:t>slam?(ok?'smile':'o'):'flat',l:[-60,-50],r:[L(82,38,st),L(-146,-100,st)]},t,2);
 w+=who(1184,G,.98,o=>agent('pink',o),{look:[-1,-.1],mouth:ok&&t>slam+1.2?'talk':ok?'smile':t>slam?'o':'smile',l:[-88,ok&&t>slam+.8?-140:-60],r:[60,ok&&t>slam+1.2?-150:-60]},t,3,ok?Math.abs(Math.sin(P(t,slam+1.2,slam+1.7)*Math.PI))*34:0);
 if(!ok)w+=at(910,G-104,bin(130,110));
 // the note
 const p0=io(P(t,T+.4,T+1.2)),fly=io(P(t,slam+.7,slam+1.35));let nx=L(170,470,p0),ny=L(400,540,p0)-Math.sin(p0*Math.PI)*60,rot=L(-6,2,p0),k=1;
 if(ok){nx=L(nx,1000,fly);ny=L(ny,300,fly)-Math.sin(fly*Math.PI)*120;rot=L(rot,-6,fly)}else{nx=L(nx,930,fly);ny=L(ny,540,fly)-Math.sin(fly*Math.PI)*190;rot=L(rot,24,fly);k=L(1,.5,fly)}
 const noteG=`<g transform="translate(${nx} ${ny}) rotate(${rot}) scale(${back(P(t,T,T+.35))*k})">${words(ok?250:214,lines,col)}${t>slam?at(ok?222:186,82,seal(ok?'ok':'no'),L(2.4,1.05,out(P(t,slam,slam+.14))),-10):''}</g>`;
 if(!ok&&fly>.86)w=w.replace(/$/,'');
 w+=(!ok&&fly>=1)?'':noteG;
 if(!ok&&fly>.7)w+=at(910,G-104,bin(130,110))+txt(975,G-44,'draft',24,'#fff',900,'middle');
 if(!ok&&fly<=.7)w+=txt(975,G-44,'draft',24,'#fff',900,'middle');
 if(t>slam&&t<slam+.35){const e=(t-slam)/.35;for(let i=0;i<10;i++){const a=i*Math.PI/5;w+=`<path d="M${nx+100+Math.cos(a)*L(70,130,e)} ${ny+60+Math.sin(a)*L(60,110,e)}l${Math.cos(a)*24} ${Math.sin(a)*24}" stroke="${ok?C.leaf:C.tomato}" stroke-width="8" stroke-linecap="round" opacity="${1-e}"/>`}}
 return `${s}<g transform="translate(${sh} ${sh*.6})">${w}</g>`}
const s2=t=>check(t,{drop:1,t0:1,lines:['performed by','The Hollies'],col:C.pink,ok:false,hl:[[2,254,112],[3,0,292]]})+cap('Put Citefind in the middle',t,.2,2.5)+cap('It opens the file',t,2.6,4.3)+cap('The file says Herman\'s Hermits',t,4.45,7.2,C.ink);
const s3=t=>check(t,{t0:0,lines:['written by Geoff','Stephens and','John Carter'],col:C.sun,ok:true,hl:[[1,60,316],[2,0,190]]})+cap('This one is in the file',t,.9,3.3)+cap('So the next agent can use it',t,3.5,6);
function s4(t){let s=bg(C.pink)+floor(C.pinkD);const q='swap the knowledge source without retraining',n=Math.floor(P(t,.7,2.3)*q.length);
 s+=at(60,G,[0,1,2,3,4,5,6,7,8].map(i=>{const f=t>2.4&&t<3.4?Math.sin(t*30+i)*6:0;return cut(i%2*10+f,-28-i*25,190,20,[C.white,C.sky,C.white,C.mint,C.sun,C.white,C.orange,C.white,C.sky][i],i+2,3)}).join(''));
 s+=who(370,G,1.2,o=>person(o),{look:t<2.4?[.4,-1]:[1,0],mouth:t>4.2?'talk':'flat',l:[-60,-60],r:[t>4.2?74:58,t>4.2?-150:-60]},t,1);
 s+=`<g transform="translate(${150} ${150}) scale(${back(P(t,.4,.8))})"><path d="M0 3L980 0L976 74L4 78Z" fill="#fff"/><circle cx="40" cy="36" r="13" fill="none" stroke="${C.ink}" stroke-width="7"/><path d="M50 46l11 11" stroke="${C.ink}" stroke-width="8" stroke-linecap="round"/>${txt(84,49,q.slice(0,n),34,C.ink,700)}</g>`;
 for(let i=0;i<9;i++){const a=2.4+i*.13,p=P(t,a,a+.4);if(p>0&&p<1)s+=`<g transform="translate(${L(160,1300,p)} ${L(420,250,Math.sin(p*Math.PI))}) rotate(${p*70-20})">${page(150,200,{lines:6,seed:i})}</g>`}
 const e=back(P(t,3.5,4));if(e>0){s+=`<g transform="translate(${560} ${262+(1-e)*460}) rotate(${L(6,-1.5,e)})"><path d="M0 0H520L560 40V330H0Z" fill="#fff"/><path d="M520 0L560 40L518 42Z" fill="${C.line}"/>${[0,1].map(i=>`<path d="M30 ${42+i*26}h${[440,470][i]}" stroke="${C.line}" stroke-width="8" stroke-linecap="round"/>`).join('')}${['the retrieval index can be hot-swapped','to update the model without requiring','any retraining.'].map((l,i)=>`<path d="M20 ${92+i*42}h${[500,496,210][i]*io(P(t,4+i*.25,4.3+i*.25))}v37h${-[500,496,210][i]*io(P(t,4+i*.25,4.3+i*.25))}z" fill="${C.sun}"/>`+txt(28,120+i*42,l,26,C.ink,700)).join('')}${[0,1,2].map(i=>`<path d="M30 ${244+i*26}h${[480,440,260][i]}" stroke="${C.line}" stroke-width="8" stroke-linecap="round"/>`).join('')}</g>`;
 const z=back(P(t,4.9,5.2));if(z>0)s+=`<g transform="translate(1010 196) rotate(5) scale(${z})"><path d="M0 0H190V84L4 88Z" fill="${C.blue}"/>${txt(95,58,'page 9',36,'#fff',900,'middle')}</g>`;
 s+=who(1190,G,1,o=>lens(o),{look:[-1,-.2],mouth:'smile',l:[-70,-120],r:[50,-50]},t,4,Math.abs(Math.sin(P(t,4.9,5.4)*Math.PI))*30)}
 return s+cap('It finds lines for you too',t,.1,3.3)+cap('Your words, the exact line',t,3.5,7)}
const spotMemo={},spots=n=>spotMemo[n]||(spotMemo[n]=(()=>{let r=0,k=0;return Array.from({length:100},(_,i)=>{const hit=(i*37)%100<n;return{hit,rank:hit?r++:0,st:hit?0:k++}})})());
function s5(t){let s=bg('#fff')+`<path d="M0 0H640V720H0Z" fill="${C.pink}"/><path d="M640 0H1280V720H640Z" fill="${C.sky}"/>`;
 const lane=(x0,n,lab)=>{let o='';for(let i=0;i<100;i++){const{hit,rank,st}=spots(n)[i];const a=.5+(i%20)*.09+Math.floor(i/20)*.14,p=P(t,a,a+.55),x=x0+100+(i%20)*22,W=20;
   const tx=hit?x0+100+(rank%20)*22:x0+100+(st%20)*22,ty=hit?640-Math.floor(rank/20)*22:330-Math.floor(st/20)*22;const q=p*p;if(p>0)o+=`<path d="M0 0H17L18 17H1Z" transform="translate(${L(x,tx,io(p))} ${L(-30,ty,q)}) rotate(${(1-p)*160})" fill="${hit?C.tomato:'#fff'}"/>`}
  if(n>50)o+=`<path d="M${x0+90} 354H${x0+550}" stroke="${C.pinkD}" stroke-width="6" stroke-dasharray="14 12"/>`;
  o+=(n<50?`<path d="M${x0+60} 356L${x0+580} 352V368H${x0+60}Z" fill="${C.ink}"/>`:'');
  const c=Math.round(n*P(t,1.2,3));return o+txt(x0+320,506,c,n<50?120:110,C.ink,900,'middle')+txt(x0+320,156,lab,38,C.ink,900,'middle')};
 s+=lane(0,61,'No checks')+lane(640,6,'With Citefind')+at(1190,354,lens({look:[-1,.8],mouth:'smile',l:[-64,-60],r:[60,-90]}),.6);
 s+=txt(640,694,'Out of every 100 wrong notes we planted, this many reached the answer. Qwen3 8B.',24,C.ink,700,'middle');
 return s+`<path d="M0 0H1280V96H0Z" fill="${C.ink}"/>`+cap('How many mistakes get through?',t,-1,99,C.sun,66,44)}
function s6(t){let s=bg(C.sun)+floor(C.blue);const j=x=>Math.abs(Math.sin(t*4+x))*18;
 s+=who(150,G,.95,o=>agent('orange',o),{mouth:'talk',l:[-80,-150],r:[84,-150]},t,1,j(0))+who(330,G,.95,o=>agent('blue',o),{mouth:'talk',l:[-90,-150],r:[90,-150]},t,2,j(1))+who(950,G,.95,o=>agent('pink',o),{mouth:'talk',l:[-100,-150],r:[100,-150]},t,3,j(2))+who(1140,G,1,o=>person(o),{mouth:'talk',l:[-70,-150],r:[70,-150]},t,4,j(3));
 s+=who(640,G,1.35,o=>lens(o)+stamper(84,-104,C.leaf),{look:[0,-.3],mouth:'smile',l:[-80,-140],r:[82,-150]},t,5);
 const n=Math.floor(P(t,.6,1.5)*21);s+=txt(640,120,'Citefind',84,C.ink,900,'middle')+`<path d="M330 158L952 154L948 230L334 234Z" fill="${C.ink}"/><text x="372" y="207" font-size="38" fill="#fff" class="m" font-weight="600">$ ${'pip install citefind'.slice(0,n)}${t%1<.5?'▌':''}</text>`;
 return s}
const SC=[[0,9.5,s1],[9.5,7.2,s2],[16.7,6,s3],[22.7,7,s4],[29.7,5.6,s5],[35.3,4.2,s6]],DUR=39.5;
function render(t){let i=SC.findIndex(([a,d])=>t<a+d);if(i<0)i=SC.length-1;const[a,d,f]=SC[i];let s=f(t-a);
 const wipe=[C.tomato,C.tomato,C.blue,C.pinkD,C.ink,C.blue];
 const W=(q,c)=>`<path d="M${L(-1500,1400,q)} 0h1400l-90 720h-1400z" fill="${c}"/>`; // paper sweeping across the cut
 const nx=SC[i+1];if(nx&&t>nx[0]-.25)s+=W(.5*P(t,nx[0]-.25,nx[0]),wipe[i+1]);if(i&&t<a+.25)s+=W(.5+.5*P(t,a,a+.25),wipe[i]);
 return s}
// The player. It starts silent when you scroll to it. Browsers only allow sound after a click.
const box=document.querySelector("[data-film]");
if(box){
 const svg=box.querySelector("svg"),play=box.querySelector("[data-play]"),sound=box.querySelector("[data-sound]"),line=box.querySelector(".line i"),track=box.querySelector("audio");
 const calm=matchMedia("(prefers-reduced-motion: reduce)").matches;let t=0,on=false,held=calm,seen=false,loud=false,last=0,ended=false;
 const draw=()=>{svg.innerHTML=render(Math.min(t,DUR-.001));line.style.width=t/DUR*100+"%"};
 const label=()=>{play.textContent=ended?"Play again":on?"Pause":"Play";sound.textContent=loud?"Sound off":"Turn on sound";sound.setAttribute("aria-pressed",loud)};
 const frame=now=>{if(!on)return;if(loud&&!track.paused)t=track.currentTime;else t+=Math.min(.1,(now-last)/1000);last=now;
  if(t>=DUR-.05){if(loud){ended=true;held=true;stop();return}t=0}
  draw();requestAnimationFrame(frame)};
 const go=()=>{if(ended){t=0;ended=false}if(!on){on=true;last=performance.now();requestAnimationFrame(frame)}if(loud){track.currentTime=t;track.play().catch(()=>{loud=false;label()})}label()};
 const stop=()=>{on=false;track.pause();label()};
 const toggle=()=>{if(on){held=true;stop()}else{held=false;go()}};
 play.addEventListener("click",toggle);svg.addEventListener("click",toggle);
 sound.addEventListener("click",()=>{loud=!loud;if(loud){t=0;held=false;ended=false;track.muted=false;go()}else{track.pause();label()}});
 new IntersectionObserver(e=>{seen=e[e.length-1].isIntersecting;if(seen&&!held)go();else if(!seen&&on)stop()},{threshold:.35}).observe(box);
 document.addEventListener("visibilitychange",()=>{if(document.hidden)on&&stop();else if(seen&&!held)go()});
 t=calm?14.8:0.9;draw();t=0;label();
}
}
