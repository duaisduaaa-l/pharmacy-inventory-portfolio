(function(){
"use strict";
/* ============ helpers ============ */
const $=s=>document.querySelector(s);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const uid=()=>Math.random().toString(36).slice(2,10);
const DAY=864e5;
const today0=()=>{const d=new Date();d.setHours(0,0,0,0);return d};
const ymd=d=>d.getFullYear()+"-"+String(d.getMonth()+1).padStart(2,"0")+"-"+String(d.getDate()).padStart(2,"0");
const monthsFromNow=n=>{const d=today0();d.setDate(1);d.setMonth(d.getMonth()+n+1);d.setDate(0);return ymd(d)};
const daysFromNow=n=>{const d=today0();d.setDate(d.getDate()+n);return ymd(d)};
const endOfMonth=ym=>{const [y,m]=ym.split("-").map(Number);return ymd(new Date(y,m,0))};
const rs=n=>"₹"+Number(n).toLocaleString("en-IN",{minimumFractionDigits:2,maximumFractionDigits:2});
const rs0=n=>"₹"+Math.round(n).toLocaleString("en-IN");
const fmtD=t=>new Date(t).toLocaleDateString("en-IN",{day:"numeric",month:"short",year:"numeric"});
const fmtM=s=>{if(!s)return"—";const d=new Date(s);return d.toLocaleDateString("en-IN",{month:"short",year:"numeric"})};
const fmtT=t=>new Date(t).toLocaleTimeString("en-IN",{hour:"2-digit",minute:"2-digit"});
const isToday=t=>new Date(t).toDateString()===new Date().toDateString();
const pl=(n,w)=>n+" "+w+(n===1?"":"s");
const initials=n=>{const p=String(n).replace(/^Dr\.?\s*/i,"").trim().split(/\s+/);return (p[0]?.[0]||"")+(p[1]?.[0]||"")};
function words(n){n=Math.round(n);if(n===0)return"Zero";const a=["","One","Two","Three","Four","Five","Six","Seven","Eight","Nine","Ten","Eleven","Twelve","Thirteen","Fourteen","Fifteen","Sixteen","Seventeen","Eighteen","Nineteen"],b=["","","Twenty","Thirty","Forty","Fifty","Sixty","Seventy","Eighty","Ninety"];
 const two=x=>x<20?a[x]:b[Math.floor(x/10)]+(x%10?"-"+a[x%10]:"");const three=x=>(x>=100?a[Math.floor(x/100)]+" Hundred"+(x%100?" ":""):"")+(x%100?two(x%100):"");
 let s="",l=Math.floor(n/100000),t=Math.floor((n%100000)/1000),r=n%1000;if(l)s+=three(l)+" Lakh ";if(t)s+=two(t)+" Thousand ";if(r)s+=three(r);return s.trim()}
function rng(seed){return function(){seed|=0;seed=seed+0x6D2B79F5|0;let t=Math.imul(seed^seed>>>15,1|seed);t=t+Math.imul(t^t>>>7,61|t)^t;return((t^t>>>14)>>>0)/4294967296}}

/* ============ store ============ */
// Paint the last known colour at once; the server's theme replaces it as soon as it answers.
try{const t=localStorage.getItem("theme-cache");if(["teal","pink","black","navy","plum","dark"].includes(t))document.documentElement.className="t-"+t}catch(e){}
// S is only a copy of what the server sent. Nothing is kept in the browser except unsaved-form drafts (below).
let S={v:3,users:[],dealers:[],medicines:[],batches:[],bills:[],purchases:[],activity:[],clinic:{name:"",doctor:"",degrees:"",phone:"",address:""},theme:"teal",session:null,settings:{}};
// Old demo hook. Screens that are not connected to the server yet keep their data in memory only.
function save(){return true}
const UI={view:"dashboard",menu:false,modal:null,auth:"login",bill:{items:[],patient:"",phone:"",age:"",address:"",err:""},stock:{items:[],dealerId:"",billNo:"",date:daysFromNow(0),status:"received",expected:daysFromNow(5),err:""},
 page:{},filters:{},sys:{},storeFilter:{},draft:{},hist:[],previewId:null,combo:{},reportTab:"Sales",logQ:"",forgot:{user:"",step:1},firstUser:null};
const DKEY="ds-inventory-drafts";
/* ============ server connection ============ */
const csrfToken=()=>{const m=document.cookie.match(/(?:^|; )csrftoken=([^;]+)/);return m?decodeURIComponent(m[1]):""};
// api(method, url, body[, isForm]) -> {ok, status, data}. Errors never throw; data.detail is a message the screen can show.
async function api(method,url,body,isForm){
 const opt={method,credentials:"same-origin",headers:{"X-CSRFToken":csrfToken()}};
 if(isForm)opt.body=body;else if(body!==undefined){opt.headers["Content-Type"]="application/json";opt.body=JSON.stringify(body)}
 let r;try{r=await fetch(url,opt)}catch(e){return{ok:false,status:0,data:{detail:"Cannot reach the server. Check the internet and try again."}}}
 let data={};try{data=await r.json()}catch(e){}
 // 401 = the server says "not logged in": the idle timeout (or a deactivated user) ended the session. (403 means "not allowed", a different thing.)
 // Skipped while nobody is logged in here (wrong password on the login screen) and for logout itself, which shows its own message.
 if(r.status===401&&S.session&&!url.includes("/auth/logout/")){sessionEnded()}
 return{ok:r.ok,status:r.status,data}}
function clearClient(){ // forget everything on this screen (used on logout and when the session ends)
 UI.bill={items:[],patient:"",phone:"",age:"",address:"",err:""};UI.stock={items:[],dealerId:"",billNo:"",date:daysFromNow(0),status:"received",expected:daysFromNow(5),err:""};
 UI.draft={};UI.combo={};UI.sys={};UI.storeFilter={};S.ovF=null;UI.draftBills=null;UI.group=null;UI.lastSaved=null;UI.previewId=null;UI.hist=[];UI.filters={};UI.logQ="";UI.paperOverride=null;UI.modal=null;UI.auth="login";UI.view="dashboard";UI.firstUser=null;
 try{sessionStorage.removeItem(DKEY)}catch(e){}
 const keep={name:S.clinic.name,theme:S.theme,demo:S.demo};
 S={v:3,users:[],dealers:[],medicines:[],batches:[],bills:[],purchases:[],activity:[],clinic:{name:keep.name,doctor:"",degrees:"",phone:"",address:""},theme:keep.theme,session:null,settings:{},demo:keep.demo}}
const SESSION_MSG="Session expired, please log in again.";
function sessionEnded(){clearClient();render();UI.expiredAt=Date.now();toast(SESSION_MSG,true)}
async function loadUsers(){const r=await api("GET","/api/users/");if(r.ok)S.users=r.data.users}
function setMe(u){S.users=S.users.map(x=>x.id===u.id?u:x);if(!S.users.some(x=>x.id===u.id))S.users.push(u)}
async function loadStock(){const r=await api("GET","/api/stock/");if(r.ok){S.dealers=r.data.dealers;S.medicines=r.data.medicines;S.batches=r.data.batches;S.purchases=[...r.data.purchases,...S.purchases.filter(p=>p.status!=="pending")]}}
async function loadBills(){const r=await api("GET","/api/bills/");if(r.ok)S.bills=r.data.bills}
// Put a bill the server just sent (and the batches it touched) into the local copy.
function applyBill(d){
 for(const k of Object.keys(BH.days))BH.days[k]=BH.days[k].map(x=>x.id===d.bill.id?d.bill:x);BH.results=BH.results.map(x=>x.id===d.bill.id?d.bill:x);
 if(isDoc()){BH.stale=true;refreshOverview();if(UI.view==="bills"&&!BH.loading){BH.stale=false;loadBillsHistory()}}
if(S.bills.some(x=>x.id===d.bill.id))S.bills=S.bills.map(x=>x.id===d.bill.id?d.bill:x);else S.bills.unshift(d.bill);
 for(const nb of d.batches||[]){const i=S.batches.findIndex(x=>x.id===nb.id);if(i>=0)S.batches[i]=nb;else S.batches.push(nb)}}
// The server can answer a save with several bills (a cart with more than one system): put every one of them in.
function applyBills(d){for(const b of d.bills||[d.bill]){applyBill({bill:b,batches:d.batches});const st=(S.stores||[]).find(x=>x.system===b.system);if(st&&b.no+1>(st.nextNumber||0))st.nextNumber=b.no+1}}
// ---- Owner screens that load their own data from the server (stale data stays visible while the new data loads) ----
const BH={ready:false,loading:false,stale:false,seq:0,tree:[],days:{},results:[],count:0,open:new Set(),opened:false,err:"",t:null}; // Bills History
const DL={ready:false,loading:false,stale:false,seq:0,rows:[],count:0,summary:null,t:null};                                  // Dealers & Purchases
const RP={sales:null,dues:null,staleSales:true,staleDues:true,loadingSales:false,loadingDues:false,from:"",to:"",seqS:0};       // Reports
// S.ov: the numbers of ALL stores (the menu badge of cancel requests comes from it). S.ovF: the numbers of the one store chosen on the dashboard.
async function loadOverview(){const r=await api("GET","/api/reports/overview/");if(r.ok)S.ov=r.data;
 const f=storeSel("dash");if(f==="All"){S.ovF=null;return}
 const r2=await api("GET","/api/reports/overview/?system="+encodeURIComponent(f));if(r2.ok&&storeSel("dash")===f)S.ovF=r2.data}
function refreshOverview(){if(!isDoc())return;loadOverview().then(()=>{if(me()&&!UI.modal&&(UI.view==="dashboard"||UI.view==="bills"))render()})}
function mergeBills(list){for(const b of list){const i=S.bills.findIndex(x=>x.id===b.id);if(i>=0)S.bills[i]=b;else S.bills.push(b)}}
function mergePurchases(list){for(const p of list){const i=S.purchases.findIndex(x=>x.id===p.id);if(i>=0)S.purchases[i]=p;else S.purchases.push(p)}}
const billQuery=extra=>{const f=UI.filters.bills||{q:"",st:"all",when:"all"};const p=new URLSearchParams(extra||{});if(f.st!=="all")p.set("status",f.st);if(f.sys&&f.sys!=="All")p.set("system",f.sys);if(f.when!=="all")p.set("when",f.when);return p};
const dayLoads={}; // a date that is already being loaded is not requested again
function loadBillDay(date){if(dayLoads[date])return dayLoads[date];
 return dayLoads[date]=api("GET","/api/bills/?"+billQuery({date})).then(r=>{delete dayLoads[date];if(r.ok){BH.days[date]=r.data.bills;mergeBills(r.data.bills)}})}
async function loadBillsHistory(){
 const my=++BH.seq;BH.loading=true;const f=UI.filters.bills||{q:"",st:"all",when:"all"};const q=f.q.trim();
 if(q){const r=await api("GET","/api/bills/?"+billQuery({q}));if(my!==BH.seq)return;BH.loading=false;BH.ready=true;BH.err=r.ok?"":(r.data.detail||"Could not search.");if(r.ok){BH.results=r.data.bills;BH.count=r.data.count;mergeBills(r.data.bills)}render();return}
 const r=await api("GET","/api/bills/summary/?"+billQuery());if(my!==BH.seq)return;
 if(!r.ok){BH.loading=false;BH.ready=true;BH.err=r.data.detail||"Could not load the bills.";render();return}
 BH.err="";BH.tree=r.data.years;if(S.ov)S.ov.cancelRequests=r.data.requests;
 // First time on this screen: open the newest year, month and date, and every date with a cancel request.
 const want=[];
 if(!BH.opened){BH.open=new Set();BH.opened=true;
  BH.tree.forEach((y,yi)=>y.months.forEach((m,mi)=>m.days.forEach((d,di)=>{const first=yi===0&&mi===0&&di===0;if(first||d.requests){BH.open.add("y"+y.year);BH.open.add("m"+y.year+"-"+m.month);BH.open.add("d"+d.date);want.push(d.date)}})))}
 else BH.tree.forEach(y=>y.months.forEach(m=>m.days.forEach(d=>{if(BH.open.has("d"+d.date))want.push(d.date)})));
 BH.days={};await Promise.all(want.slice(0,12).map(loadBillDay));
 if(my!==BH.seq)return;BH.loading=false;BH.ready=true;render()}
function reloadBills(){clearTimeout(BH.t);BH.t=setTimeout(()=>{BH.opened=false;loadBillsHistory()},250)}
async function loadDealersView(){
 const my=++DL.seq;DL.loading=true;const f=UI.filters.dl||{dealer:"all",pay:"all",q:""};const p=new URLSearchParams();
 if(f.dealer!=="all")p.set("dealer",f.dealer);if(f.pay!=="all")p.set("pay",f.pay);if((f.q||"").trim())p.set("q",f.q.trim());
 const r=await api("GET","/api/purchases/?"+p);if(my!==DL.seq)return;DL.loading=false;DL.ready=true;
 if(r.ok){DL.rows=r.data.purchases;DL.count=r.data.count;DL.summary=r.data.summary;mergePurchases(r.data.purchases)}
 render()}
function reloadDealers(){clearTimeout(DL.t);DL.t=setTimeout(loadDealersView,250)}
async function loadSales(){
 const my=++RP.seqS;RP.loadingSales=true;if(!RP.from){RP.from=daysFromNow(0).slice(0,8)+"01";RP.to=daysFromNow(0)}
 const st=storeSel("reports");const r=await api("GET",`/api/reports/sales/?from=${RP.from}&to=${RP.to}${st==="All"?"":"&system="+encodeURIComponent(st)}`);if(my!==RP.seqS)return;RP.loadingSales=false;
 if(r.ok){RP.sales=r.data;RP.err=""}else{toast(r.data.detail||"Could not load the report",true);if(RP.sales){RP.from=RP.sales.from;RP.to=RP.sales.to}else RP.err=r.data.detail||"Could not load the report."}render()}
async function loadDues(){RP.loadingDues=true;const r=await api("GET","/api/dealers/dues/");RP.loadingDues=false;if(r.ok)RP.dues=r.data;render()}
const AH={ready:false,loading:false,stale:false,seq:0,tree:[],days:{},results:[],count:0,users:[],types:[],open:new Set(),opened:false,err:"",t:null}; // Activity Log
const actQuery=extra=>{const f=UI.filters.log||{user:"all",type:"all",date:""};const p=new URLSearchParams(extra||{});if(f.user!=="all")p.set("user",f.user);if(f.type!=="all")p.set("action",f.type);if(f.date)p.set("date",f.date);return p};
const actLoads={};
function loadActDay(date){if(actLoads[date])return actLoads[date];
 return actLoads[date]=api("GET","/api/activity/?"+actQuery({date,limit:1000})).then(r=>{delete actLoads[date];if(r.ok)AH.days[date]=r.data.entries})}
async function loadActivity(){
 const my=++AH.seq;AH.loading=true;const q=UI.logQ.trim();
 if(q){const r=await api("GET","/api/activity/?"+actQuery({q,limit:200}));if(my!==AH.seq)return;AH.loading=false;AH.ready=true;AH.err=r.ok?"":(r.data.detail||"Could not search.");if(r.ok){AH.results=r.data.entries;AH.count=r.data.count}render();return}
 const r=await api("GET","/api/activity/summary/?"+actQuery());if(my!==AH.seq)return;
 if(!r.ok){AH.loading=false;AH.ready=true;AH.err=r.data.detail||"Could not load the activity log.";render();return}
 AH.err="";AH.tree=r.data.years;AH.users=r.data.users;AH.types=r.data.types;const want=[];
 if(!AH.opened){AH.open=new Set();AH.opened=true;const y=AH.tree[0],m=y&&y.months[0],d=m&&m.days[0];if(d){AH.open.add("y"+y.year);AH.open.add("m"+y.year+"-"+m.month);AH.open.add("d"+d.date);want.push(d.date)}}
 else AH.tree.forEach(y=>y.months.forEach(m=>m.days.forEach(d=>{if(AH.open.has("d"+d.date))want.push(d.date)})));
 AH.days={};await Promise.all(want.slice(0,12).map(loadActDay));
 if(my!==AH.seq)return;AH.loading=false;AH.ready=true;render()}
function reloadActivity(){clearTimeout(AH.t);AH.t=setTimeout(()=>{AH.opened=false;loadActivity()},250)}
// A store setting changed on the server: copy it here (and forget the one-off paper choice made on a bill preview).
function applyStore(d){Object.assign(S.clinic,d.clinic);if(d.stores)S.stores=d.stores;S.settings=Object.assign({},S.settings,d.settings);S.theme=d.theme;UI.paperOverride=null;setPaperCss()}
async function loadStore(){const r=await api("GET","/api/store/");if(r.ok){Object.assign(S.clinic,r.data.clinic);S.stores=r.data.stores||S.stores;S.settings=Object.assign({},S.settings,r.data.settings);S.theme=r.data.theme}}
async function loadPublic(){const p=await api("GET","/api/public/");if(p.ok){S.clinic.name=p.data.storeName;S.theme=p.data.theme;S.demo=p.data.demo||null}document.title=S.clinic.name||"Inventory"}
// After a successful login (or when the page opens with a live session).
async function enterApp(user,quiet){
 S.users=[user];
 if(user.mustChange){S.session=null;UI.firstUser=user.id;UI.auth="first";quiet?render():swapScreen(render);return}
 S.session=user.id;UI.view="dashboard";UI.lastView="dashboard";UI.hist=[];
 if(user.role==="Owner")await loadUsers();
 await Promise.all([loadPublic(),loadStock(),loadStore(),user.role==="Owner"?loadOverview():loadBills()]);
 if(quiet)render();else swapScreen(()=>{render();toast(`Welcome, ${user.name}`)})}

try{const d=JSON.parse(sessionStorage.getItem(DKEY)||"null");if(d){Object.assign(UI.draft,d.draft||{});if(d.bill)UI.bill=d.bill;if(d.stock)UI.stock=d.stock;if(d.combo)UI.combo=d.combo}}catch(e){}
function saveDraft(){try{sessionStorage.setItem(DKEY,JSON.stringify({draft:UI.draft,bill:UI.bill,stock:UI.stock,combo:UI.combo}))}catch(e){}}
function clearDraft(prefix){for(const k of Object.keys(UI.draft))if(k.startsWith(prefix))delete UI.draft[k];saveDraft()}
const draftable=el=>el&&el.id&&el.closest&&el.closest("#main")&&!el.dataset.f&&!el.dataset.combo&&!el.dataset.aInput&&el.type!=="password"&&!el.closest(".pw")&&el.type!=="file";
function restoreDrafts(){for(const [id,v] of Object.entries(UI.draft)){const el=document.getElementById(id);if(draftable(el)&&el.value!==v)el.value=v}}
const me=()=>S.users.find(u=>u.id===S.session);
const isDoc=()=>me()?.role==="Owner"
// The server decides who may see what the shop paid for its stock (user.canSeeBuy); a Receptionist is never sent the
// numbers. These screens only follow that, so the setting lives in one place (RECEPTIONIST_SEES_BUY_PRICE on the server).
const buyVisible=()=>!!me()?.canSeeBuy;
const med=id=>S.medicines.find(m=>m.id===id);
const dealer=id=>S.dealers.find(d=>d.id===id);
function log(type,kind,detail,warn){const u=me()||{name:"System",role:""};S.activity.unshift({id:uid(),ts:Date.now(),user:u.name,role:u.role,type,kind,detail,warn:!!warn})}

/* ============ stock math ============ */
// w = page width in mm. PRINT_SIDE_MM = empty space kept on the left and right of every printed bill (must stay >= 8).
const PRINT_SIDE_MM=10;
const PAPERS={A2:{w:420,size:"420mm 594mm",screen:1},A3:{w:297,size:"297mm 420mm",screen:1},A4:{w:210,size:"210mm 297mm",screen:1},A5:{w:148,size:"148mm 210mm",screen:.86},A6:{w:105,size:"105mm 148mm",screen:.62}};
const defaultPaper=()=>{const p=S.settings&&S.settings.billPaper;return PAPERS[p]?p:"A5"}; // saved in Settings
const billPaper=()=>PAPERS[UI.paperOverride]?UI.paperOverride:defaultPaper(); // the Paper box on a bill preview only overrides it for now
function setPaperCss(){const p=billPaper();let st=document.getElementById("page-size");if(!st){st=document.createElement("style");st.id="page-size";document.head.appendChild(st)}
 // @page has NO margin. Chrome and Edge print the date, the page title and the web address only inside a page margin,
 // so with margin 0 they have no room to print, even when "Headers and footers" is ticked. The 10 mm of free space is
 // part of the bill itself instead (see app.css): padding on the left and right, and a 10 mm gap at the top and bottom
 // of EVERY page. The bill is scaled to the width between the left and right space.
 const px=(PAPERS[p].w-2*PRINT_SIDE_MM)*3.78;st.textContent=`@page{size:${PAPERS[p].size};margin:0}:root{--ppz:${Math.min(2.7,px/600).toFixed(3)};--print-side:${PRINT_SIDE_MM}mm}`}
function printBill(){const pv=[...document.querySelectorAll("#main .paper")];if(!pv.length){toast("Open a bill first",true);return}setPaperCss();let r=document.getElementById("print-root");if(!r){r=document.createElement("div");r.id="print-root";document.body.appendChild(r)}
 // Each bill sits in its own table whose header and footer rows are empty 10 mm gaps. A browser repeats those rows on every
 // page, so a long bill that runs onto a second page still has free space at the top and bottom of each page.
 // When a cart made more than one bill there is one table per bill, and every table after the first starts a new page (see app.css),
 // so each bill is printed on its own page, one after the other.
 r.innerHTML=pv.map(()=>'<table class="pr-frame"><thead><tr><td><div class="pr-gap"></div></td></tr></thead><tbody><tr><td class="pr-body"></td></tr></tbody><tfoot><tr><td><div class="pr-gap"></div></td></tr></tfoot></table>').join("");
 r.querySelectorAll(".pr-body").forEach((cell,i)=>{const c=pv[i].cloneNode(true);c.style.removeProperty("--pz");cell.appendChild(c)});
 setTimeout(()=>{try{window.print()}catch(e){toast("Printing is blocked here. Open the app in a normal browser tab.",true)}},60)}
const paperPick=()=>`<label class="paper-pick">Paper<select class="in" id="pv-paper">${Object.keys(PAPERS).map(k=>`<option ${billPaper()===k?"selected":""}>${k}</option>`).join("")}</select></label>`;
const expDays=()=>(S.settings&&S.settings.expiryDays)||30;
const usable=m=>S.batches.filter(b=>b.medId===m&&b.qty>0&&new Date(b.exp)>=today0()).sort((a,b)=>a.exp.localeCompare(b.exp));
const stockOf=m=>usable(m).reduce((s,b)=>s+b.qty,0);
function medStatus(m){const st=stockOf(m.id);const bs=S.batches.filter(b=>b.medId===m.id&&b.qty>0);
 const expired=bs.some(b=>new Date(b.exp)<today0());const near=bs.some(b=>{const d=(new Date(b.exp)-today0())/DAY;return d>=0&&d<=expDays()});
 if(st===0)return["Stock out","red"];if(st<m.low)return["Low stock","amb"];if(expired)return["Has expired","red"];if(near)return["Near expiry","amb"];return["In stock","grn"]}
function alerts(sel){const out=[];const keep=m=>!sel||sel==="All"||sysOf(m)===sel;
 for(const b of S.batches){if(b.qty<=0)continue;const m=med(b.medId);if(!m||!keep(m))continue;const d=(new Date(b.exp)-today0())/DAY;
  if(d<0)out.push({m,b,label:"Expired",k:"red",rank:0});else if(d<=expDays())out.push({m,b,label:"Near expiry",k:"amb",rank:2})}
 for(const m of S.medicines.filter(x=>x.active&&keep(x))){const st=stockOf(m.id);if(st===0)out.push({m,b:null,label:"Stock out",k:"red",rank:1});else if(st<m.low)out.push({m,b:usable(m.id)[0],label:"Low stock",k:"amb",rank:3,qty:st})}
 return out.sort((a,b)=>a.rank-b.rank)}
function allocate(medId,qty){let need=qty;const plan=[];for(const b of usable(medId)){if(!need)break;const take=Math.min(b.qty,need);plan.push({batchId:b.id,batch:b.batch,exp:b.exp,qty:take});need-=take}return need>0?null:plan}

/* ============ rendering ============ */
const icons={
 box:'<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 8l-9-5-9 5v8l9 5 9-5z"/><path d="M3 8l9 5 9-5M12 13v8"/></svg>',
 menu:'<svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M4 7h16M4 12h16M4 17h16"/></svg>',
 tick:'<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12l5 5 9-10"/></svg>',
 eye:'<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/></svg>',
 eyeOff:'<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17.9 17.9A10.1 10.1 0 0 1 12 19c-6.5 0-10-7-10-7a17.5 17.5 0 0 1 4.1-5M9.9 5.2A9.7 9.7 0 0 1 12 5c6.5 0 10 7 10 7a17.6 17.6 0 0 1-2.2 3.2M9.9 9.9a3 3 0 0 0 4.2 4.2M2 2l20 20"/></svg>'};
/* A password box with a show/hide eye. Always starts hidden. `attrs` carries id, name, autocomplete and placeholder unchanged. */
const pwBox=attrs=>`<span class="pw"><input class="in" type="password" ${attrs}><button class="pw-eye" type="button" aria-label="Show password" aria-pressed="false">${icons.eye}</button></span>`;
function setPwShown(btn,show){const inp=btn.closest(".pw")?.querySelector("input");if(!inp)return;inp.type=show?"text":"password";btn.setAttribute("aria-label",show?"Hide password":"Show password");btn.setAttribute("aria-pressed",show?"true":"false");btn.innerHTML=show?icons.eyeOff:icons.eye}
const hidePasswords=root=>(root||document).querySelectorAll(".pw-eye").forEach(b=>setPwShown(b,false));
document.addEventListener("click",e=>{const b=e.target.closest&&e.target.closest(".pw-eye");if(b)setPwShown(b,b.getAttribute("aria-pressed")!=="true")});
document.addEventListener("submit",e=>hidePasswords(e.target),true);
addEventListener("pagehide",()=>hidePasswords());
const badge=(t,k)=>`<span class="badge b-${k==="tl"?"tl":k}">${esc(t)}</span>`;
// zoom=true: a real photo can be clicked to open the lightbox (My Profile and the Users list only; the initials fallback never is).
const avatar=(u,cls="",zoom=false)=>`<span class="av ${u.role==="Owner"?"dark":""} ${cls}">${u.photo?`<img src="${u.photo}" alt=""${zoom?` data-zoom="${esc(u.name)}" role="button" tabindex="0" aria-label="View photo of ${esc(u.name)}"`:""}>`:esc(initials(u.name)||"?")}</span>`;
/* Photo lightbox. It is built outside render(), so a screen refresh can never remove it. */
const LB={el:null,opener:null,src:""};
function openLightbox(img){if(LB.el)return;const label="Photo of "+(img.dataset.zoom||"user");
 const ov=document.createElement("div");ov.id="lightbox";ov.className="lightbox";ov.setAttribute("role","dialog");ov.setAttribute("aria-modal","true");ov.setAttribute("aria-label",label);
 const big=document.createElement("img");big.src=img.getAttribute("src");big.alt=label;
 const x=document.createElement("button");x.type="button";x.className="lb-close";x.textContent="Close";
 ov.append(big,x);document.body.appendChild(ov);LB.el=ov;LB.opener=img;LB.src=img.getAttribute("src");x.focus()}
function closeLightbox(){if(!LB.el)return false;LB.el.remove();LB.el=null;
 let o=LB.opener;if(!o||!o.isConnected)o=[...document.querySelectorAll("img[data-zoom]")].find(i=>i.getAttribute("src")===LB.src);// the screen may have been redrawn meanwhile
 LB.opener=null;if(o)o.focus();return true}
const MENU_D=[["dashboard","Dashboard"],["new-bill","New Bill"],["stock-in","Stock In"],["medicines","Medicines"],["orders","Pending Orders"],["dealers","Dealers & Purchases"],["bills","Bills History"],["reports","Reports"],["activity","Activity Log"],["users","Users & Settings"]];
const MENU_R=[["dashboard","Dashboard"],["new-bill","New Bill"],["stock-in","Stock In"],["medicines","Medicines"],["orders","Pending Orders"],["today","Today's Bills"],["profile","My Profile"]];

// Public demo site only (the server sends S.demo only when DEMO_MODE is on): banner and sample logins.
const demoStrip=()=>S.demo?`<div class="demo-strip"><span>Demo</span>Sample data only. Nothing here is real, and it is reset every night.</div>`:"";
const demoBox=()=>S.demo?`<div class="demo-box"><div><b>Demo accounts</b> (sample data, reset every night):</div><div class="row"><button class="btn sm" type="button" data-a="demo-login" data-u="owner">Enter as Owner</button><button class="btn sm" type="button" data-a="demo-login" data-u="receptionist">Enter as Receptionist</button></div><div>Owner: <b>${esc(S.demo.owner.username)}</b> \u00b7 Receptionist: <b>${esc(S.demo.receptionist.username)}</b> \u00b7 Password: <b>${esc(S.demo.owner.password)}</b></div></div>`:"";
function render(){
 if(S.theme==="indigo")S.theme="black";if(S.theme==="purple")S.theme="navy";if(!["teal","pink","black","navy","plum","dark"].includes(S.theme))S.theme="teal";
 document.documentElement.className="t-"+S.theme;try{localStorage.setItem("theme-cache",S.theme)}catch(e){}
 const root=$("#root");
 const anim=UI.view!==UI.lastView||UI.previewId!==UI.lastPrev;UI.lastView=UI.view;UI.lastPrev=UI.previewId;
 UI.manim=!!UI.modal&&UI.modal!==UI.lastModal;UI.lastModal=UI.modal;
 if(!me()){root.innerHTML=authView();focusFirst();return}
 const m=isDoc()?MENU_D:MENU_R;const u=me();
 const reqCount=isDoc()&&S.ov?S.ov.cancelRequests:0;const late=S.purchases.filter(p=>p.status==="pending"&&p.expected<daysFromNow(0)).length;
 const body=demoStrip()+(views[UI.view]?views[UI.view]():views.dashboard());
 const modal=UI.modal?modalView():"";
 let app=root.querySelector(".app");const sig=S.session+"|"+S.theme;
 if(!app||app.dataset.sig!==sig){
  root.innerHTML=`<div class="app" data-sig="${sig}">
  <header class="topbar"><button data-a="menu" aria-label="Open menu">${icons.menu}</button><div class="brand" id="tb-name"></div><span id="tb-av"></span></header>
  <aside class="side" aria-label="Main menu">
   <div class="brand"><span class="brand-mark">${icons.box}</span><span id="sb-name"></span></div>
   <nav class="menu" id="nav"></nav>
   <div class="side-foot"><button class="who" data-go="profile" id="who"></button></div>
  </aside>
  <main class="main" id="main"></main>
  </div><div id="modal-host"></div>`;app=root.querySelector(".app")}
 app.classList.toggle("menu-open",UI.menu);
 const navEl=$("#nav");const keys=m.map(x=>x[0]).join();
 if(navEl.dataset.keys!==keys){navEl.innerHTML=m.map(([k,l])=>`<button data-go="${k}"><span>${l}</span><span class="cnt"></span></button>`).join("");navEl.dataset.keys=keys}
 navEl.querySelectorAll("[data-go]").forEach(b=>{b.classList.toggle("on",b.dataset.go===UI.view);const c=b.dataset.go==="bills"?reqCount:b.dataset.go==="orders"?late:0;b.querySelector(".cnt").innerHTML=c?`<span class="count">${c}</span>`:""});
 $("#sb-name").textContent=S.clinic.name;$("#tb-name").textContent=S.clinic.name;$("#tb-av").innerHTML=avatar(u);
 $("#who").innerHTML=`${avatar(u)}<span>${esc(u.name)}<small>${u.role==="Owner"?"Full access":"Billing &amp; stock entry"}</small></span>`;
 const backBtn=UI.view!=="dashboard"?`<button class="back" data-a="back"><span aria-hidden="true">\u2190</span> Back</button>`:"";
 const main=$("#main");main.className="main"+(anim?" enter":"");main.innerHTML=backBtn+body;restoreDrafts();
 $("#modal-host").innerHTML=modal;labelCards();saveDraft();
}
/* Only these columns hold long free text, so only they may wrap (between words). Every other column (numbers, prices, dates, bill numbers,
   status badges, batch, type ...) never breaks: its cells get the class "nw" (white-space:nowrap), so the column is as wide as its longest value. */
const TEXT_COLS=new Set(["Medicine","Medicine / Company","Company","Firm / Dealer","Dealer","Medicines","Patient","Name","Username","Store","Address"]);
function markColumns(){document.querySelectorAll("#main .scroll>table,#modal-host .scroll>table").forEach(tb=>{if(UI.view==="preview"&&tb.closest("#main"))return;
 const hs=[...tb.querySelectorAll("thead th")].map(th=>th.textContent.trim());
 tb.querySelectorAll("tbody tr").forEach(tr=>{[...tr.children].forEach((td,i)=>{if(td.colSpan>1||td.querySelector(".acts"))return;td.classList.add(TEXT_COLS.has(hs[i]||"")?"tx":"nw")})})})}
function labelCards(){if(UI.view==="preview"&&!UI.modal)return;markColumns();
 document.querySelectorAll("#main .scroll>table:not(.tbl-cards),#modal-host .scroll>table").forEach(tb=>{if(UI.view==="preview"&&tb.closest("#main"))return;
  tb.classList.add("tbl-auto");const hs=[...tb.querySelectorAll("thead th")].map(th=>th.textContent.trim());
  tb.querySelectorAll("tbody tr").forEach(tr=>{[...tr.children].forEach((td,i)=>{if(td.colSpan>1)return;if(td.querySelector(".acts,button")){if(td.querySelector(".acts"))td.classList.add("td-acts");return}
   if(i>0&&hs[i]&&!td.dataset.l)td.dataset.l=hs[i]})})})}
function focusFirst(){const el=document.querySelector(".auth-card input");if(el)el.focus()}
function toast(msg,bad){if(UI.expiredAt&&msg!==SESSION_MSG&&Date.now()-UI.expiredAt<2000)return;/* the failed call that found the session ended must not add its own error next to "Session expired" */if(!bad&&UI.saveFail&&Date.now()-(UI.saveFailAt||0)<400)return;const t=document.createElement("div");t.dataset.at=Date.now();t.className="toast"+(bad?" bad":"");t.textContent=msg;$("#toasts").appendChild(t);setTimeout(()=>t.remove(),3200)}
function pushHist(){const cur={view:UI.view,previewId:UI.previewId};const last=UI.hist[UI.hist.length-1];if(!last||last.view!==cur.view||last.previewId!==cur.previewId)UI.hist.push(cur);if(UI.hist.length>30)UI.hist.shift()}
function pushHistFor(v){UI.hist.push({view:v,previewId:null})}
function goBack(){const prev=UI.hist.pop();if(!prev){go("dashboard",true);return}UI.previewId=prev.previewId;go(prev.view,true)}
function go(v,noHist){if(isDoc()){if(v==="dashboard")refreshOverview();if(v==="users")loadStore().then(()=>{if(UI.view==="users"&&!UI.modal)render()});if(v==="bills"){BH.stale=true;BH.opened=false}if(v==="dealers")DL.stale=true;if(v==="activity"){AH.stale=true;AH.opened=false}if(v==="reports"){RP.staleSales=true;RP.staleDues=true}}
 if(!noHist&&v!==UI.view)pushHist();if(v==="dashboard"&&!noHist)UI.hist=[];const same=v===UI.view;UI.view=v;UI.menu=false;UI.modal=null;const main=$("#main");
 document.querySelectorAll("#nav [data-go]").forEach(b=>b.classList.toggle("on",b.dataset.go===v));
 const reduce=window.matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches;
 if(main&&me()&&!reduce&&!same){main.classList.add("leaving");clearTimeout(go.t);main.style.minHeight=main.offsetHeight+"px";go.t=setTimeout(()=>{window.scrollTo({top:0});render();const mm=$("#main");setTimeout(()=>{if(mm)mm.style.minHeight=""},260)},140)}else{if(same)UI.lastView=null;render();window.scrollTo(0,0)}}

/* ---------- auth ---------- */
function authSide(){return `<section class="auth-side"><div class="brand"><span class="brand-mark">${icons.box}</span>${esc(S.clinic.name)}</div>
 <div><h1>Inventory<br>Management</h1><div class="ticks"><div><span>${icons.tick}</span>Low stock and expiry alerts</div><div><span>${icons.tick}</span>Stock updates when a bill is made</div><div><span>${icons.tick}</span>Full record, any time</div></div></div>
 <div></div></section>`}
const LOGIN_PASSWORD_ATTRS='id="lg-pass" name="pass" autocomplete="current-password" placeholder="Enter password"';
function authView(){
 const a=UI.auth;let card="";
 if(a==="login")card=`<form class="auth-card" data-form="login" novalidate>
   <div class="center"><span class="icon-tile">${icons.box}</span><h2>Welcome back</h2><div style="color:var(--muted)">Log in to continue</div></div>
   <label class="f"><span>Username</span><input class="in" id="lg-user" name="user" autocomplete="username" placeholder="e.g. staff1"></label>
   <label class="f"><span>Password</span>${pwBox(LOGIN_PASSWORD_ATTRS)}</label>
   <div class="err" id="lg-err" hidden></div>
   <button class="btn primary lg block" type="submit">Log in</button>
   <button class="link" type="button" data-a="forgot" style="justify-self:center">Forgot password?</button>
   ${demoBox()}
  </form>`;
 if(a==="forgot1")card=`<form class="auth-card" data-form="forgot1" novalidate>
   <div class="center"><span class="icon-tile">${icons.box}</span><h2>Forgot password?</h2><div style="color:var(--muted)">Enter your username. We will email a 6-digit code to your registered email.</div></div>
   <label class="f"><span>Username</span><input class="in" id="fp-user" name="user" placeholder="e.g. staff1"></label>
   <div class="err" id="fp-err" hidden></div>
   <button class="btn primary lg block" type="submit">Send code</button>
   <div class="note"><b>No access to your email?</b> Ask the Owner to reset your password from Users &amp; Settings.</div>
   <button class="link" type="button" data-a="to-login" style="justify-self:center">← Back to login</button></form>`;
 if(a==="forgot2"){const u=S.users.find(x=>x.username===UI.forgot.user);const ph=(u?.phone||"").replace(/\D/g,"");
  card=`<form class="auth-card" data-form="forgot2" novalidate>
   <div class="center"><span class="icon-tile">${icons.box}</span><h2>Set a new password</h2><div style="color:var(--muted)">Enter the 6-digit code we emailed you</div></div>
   <div class="f"><span>6-digit code</span><div class="otp">${[0,1,2,3,4,5].map(i=>`<input class="in" id="otp${i}" inputmode="numeric" maxlength="1" aria-label="Digit ${i+1}">`).join("")}</div><small>The code works for 10 minutes.</small></div>
   <label class="f"><span>New password</span>${pwBox('id="fp-new" placeholder="At least 8 characters"')}</label>
   <label class="f"><span>Confirm new password</span>${pwBox('id="fp-new2" placeholder="Type it again"')}</label>
   <div class="err" id="fp2-err" hidden></div>
   <button class="btn primary lg block" type="submit">Reset password</button>
   <button class="link" type="button" data-a="to-login" style="justify-self:center">← Back to login</button></form>`}
 if(a==="first"){const u=S.users.find(x=>x.id===UI.firstUser);card=`<form class="auth-card" data-form="first" novalidate>
   <div class="center"><span class="icon-tile">${icons.box}</span><h2>Welcome, ${esc(u?.name||"")}!</h2><div style="color:var(--muted)">This is your first login. Set your own password. Nobody else, not even the Owner, can see it.</div></div>
   <label class="f"><span>New password</span>${pwBox('id="fl-new" placeholder="At least 8 characters"')}</label>
   <label class="f"><span>Confirm new password</span>${pwBox('id="fl-new2" placeholder="Type it again"')}</label>
   <div class="note">✓ At least 8 characters · ✓ One number · ✓ One symbol like @ or _</div>
   <div class="err" id="fl-err" hidden></div>
   <button class="btn primary lg block" type="submit">Save &amp; continue</button></form>`}
 return `<div class="auth">${authSide()}<section class="auth-main">${card}</section></div>`;
}
function swapScreen(fn){const r=$("#root");const reduce=window.matchMedia&&matchMedia("(prefers-reduced-motion: reduce)").matches;if(reduce){fn();return}r.classList.add("fade-out");setTimeout(()=>{fn();window.scrollTo(0,0);r.classList.remove("fade-out");r.classList.add("fade-in");setTimeout(()=>r.classList.remove("fade-in"),360)},200)}

/* ---------- shared bits ---------- */
function head(title,sub,right=""){return `<div class="head"><div><h1>${esc(title)}</h1>${sub?`<p>${sub}</p>`:""}</div><div class="row">${right}</div></div>`}
function card(l,n,h,cls="",go=""){return `<div class="card ${cls} ${go?"click":""}" ${go?`data-go="${go}" role="button" tabindex="0"`:""}><div class="l">${esc(l)}</div><div class="n num">${esc(n)}</div><div class="h">${esc(h)}</div></div>`}
function paged(key,list,size=10){const p=Math.min(UI.page[key]||0,Math.max(0,Math.ceil(list.length/size)-1));UI.page[key]=p;return{rows:list.slice(p*size,p*size+size),pager:`<div class="pager"><span>Showing ${list.length?p*size+1:0}–${Math.min(list.length,p*size+size)} of ${list.length}</span><span class="row"><button class="btn grey sm" data-a="pg" data-k="${key}" data-d="-1" ${p===0?"disabled":""}>Previous</button><button class="btn grey sm" data-a="pg" data-k="${key}" data-d="1" ${(p+1)*size>=list.length?"disabled":""}>Next</button></span></div>`}}
function alertsTable(limit,sel){const al=alerts(sel);const rows=(limit?al.slice(0,limit):al);
 return `<div class="box"><div class="box-h"><h2>Alerts</h2><button class="link" data-go="medicines">View medicines</button></div><div class="scroll"><table><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th class="r">Qty</th><th>Status</th></tr></thead><tbody>
 ${rows.length?rows.map(a=>`<tr class="click" data-a="batches" data-id="${a.m.id}"><td>${esc(a.m.name)}<small>${esc(a.m.company)}</small></td><td>${a.b?esc(a.b.batch):"—"}</td><td>${a.b?fmtM(a.b.exp):"—"}</td><td class="r num">${a.qty??(a.b?a.b.qty:0)}</td><td>${badge(a.label,a.k)}</td></tr>`).join(""):`<tr><td colspan="5" class="empty">No alerts. Everything is in stock and in date.</td></tr>`}
 </tbody></table></div></div>`}
function weekBars(){const days=((S.ov&&S.ov.week)||[]).map(w=>({d:new Date(w.date+"T00:00:00"),sum:w.sales}));
 const max=Math.max(1,...days.map(x=>x.sum));
 return `<div class="bars" role="img" aria-label="Sales for the last 7 days">${days.map((x,i)=>`<div class="bar ${i===days.length-1?"on":""}" title="${rs0(x.sum)}"><i style="height:${Math.max(2,x.sum/max*100)}%"></i></div>`).join("")}</div><div class="bar-x">${days.map(x=>`<span>${x.d.toLocaleDateString("en-IN",{weekday:"short"})}</span>`).join("")}</div>`}
const sumBills=f=>S.bills.filter(b=>b.status!=="cancelled"&&f(b)).reduce((s,b)=>s+b.total,0);
const billStatus=b=>b.status==="paid"?badge("Paid","grn"):b.status==="cancel_req"?badge("Cancel requested","amb"):badge("Cancelled","red");

/* ---------- systems: Homeopathic, Ayurvedic, Allopathic ---------- */
const SYSTEMS=["Homeopathic","Ayurvedic","Allopathic","Electrohomeopathic"];
// The short name of each store, written beside its bill numbers: "Homeopathic #1004", "Pharmacy #1001" (the same list as STORE_LABEL in core/models.py).
const STORE_LABEL={Homeopathic:"Homeopathic",Ayurvedic:"Ayurvedic",Allopathic:"Pharmacy",Electrohomeopathic:"Electrohomeopathic"};
const storeLabel=s=>STORE_LABEL[s]||s;
// Every store has its own bill numbers, so a number is always shown with its store.
const billRef=b=>storeLabel(b.system)+" #"+b.no;
const sysOf=m=>(m&&m.system)||"Homeopathic";
// The type of a medicine as it is shown: the words the user typed for "Other", else the type.
const typeLabel=m=>m.type==="Other"&&m.typeOther?m.typeOther:m.type;
const sysTag=(s,title)=>`<span class="badge b-${s==="Ayurvedic"?"grn":s==="Allopathic"?"blu":s==="Electrohomeopathic"?"pur":"tl"} sys-tag"${title?` title="${esc(title)}"`:""}>${esc(s)}</span>`;
const itemSystem=it=>it.system||sysOf(med(it.medId));
// The store name printed on a bill of this system (the Owner sets the three names in Users & Settings).
const storeInfo=s=>{const i=(S.stores||[]).find(x=>x.system===s);return i?{name:i.name,phone:i.phone,address:i.address,licence:i.licence,gstin:i.gstin,footer:i.footer}:{name:S.clinic.name,phone:S.clinic.phone,address:S.clinic.address,licence:S.clinic.licence||"",gstin:S.clinic.gstin||"",footer:S.clinic.footer||""}};
const storeNameFor=s=>storeInfo(s).name||S.clinic.name;
const sysButtons=(key,cur)=>`<div class="tabs sys-filter" role="group" aria-label="Show one system">${["All",...SYSTEMS].map(s=>`<button type="button" class="${cur===s?"on":""}" data-a="sys" data-k="${key}" data-s="${s}" aria-pressed="${cur===s}">${s}</button>`).join("")}</div>`;
// The store filter of the dashboard and of the reports: All stores, or one store (named by its label: Pharmacy for Allopathic).
const storeSel=k=>(UI.storeFilter&&UI.storeFilter[k])||"All";
const storeButtons=(key,cur)=>`<div class="tabs sys-filter" role="group" aria-label="Show all stores or one store">${[["All","All stores"],...SYSTEMS.map(s=>[s,storeLabel(s)])].map(([s,l])=>`<button type="button" class="${cur===s?"on":""}" data-a="store" data-k="${key}" data-s="${s}" aria-pressed="${cur===s}">${esc(l)}</button>`).join("")}</div>`;
const sysPick=key=>(UI.sys&&UI.sys[key])||"All";
// A typed text matches when every word of it is somewhere in "name company system" (so "arnica democo" and "arnica, democo" both work).
const medMatch=(m,q)=>{const t=String(q||"").toLowerCase().split(/[\s,]+/).filter(Boolean);const h=(m.name+" "+m.company+" "+sysOf(m)).toLowerCase();return t.every(x=>h.includes(x))};
// The cart as the bills it will become: one group per system, in a fixed order (the server does the same split when it saves).
function cartGroups(items){const g={};for(const it of items)(g[itemSystem(it)]=g[itemSystem(it)]||[]).push(it);return SYSTEMS.filter(s=>g[s]).map(s=>({system:s,items:g[s],total:g[s].reduce((a,i)=>a+i.qty*i.price,0)}))}
const splitMsg=gs=>`This cart will make ${gs.length} bills: ${gs.map(g=>`${storeLabel(g.system)} (${pl(g.items.length,"item")})`).join(", ").replace(/, ([^,]*)$/," and $1")}.`;
const cartNote=B=>{const gs=cartGroups(B.items);if(gs.length<2)return"";
 return `<div class="note" id="nb-split" role="status"><b>${esc(splitMsg(gs))}</b>${gs.map(g=>`<div class="row" style="justify-content:space-between;flex-wrap:nowrap;gap:8px"><span style="min-width:0">${esc(storeLabel(g.system))} · ${esc(storeNameFor(g.system))}</span><span class="num" style="white-space:nowrap">${rs(g.total)}</span></div>`).join("")}</div>`};
function savedBanner(){const sbs=(UI.lastSaved||[]).map(id=>S.bills.find(x=>x.id===id)).filter(Boolean);if(!sbs.length)return"";const one=sbs.length===1,first=sbs[0];
 const text=one?`${esc(billRef(first))} for ${esc(first.patient)} saved. Stock updated.`:`${sbs.length} bills saved for ${esc(first.patient)}: ${sbs.map(b=>esc(billRef(b))).join(", ")}. Stock updated.`;
 const g=one?"":' data-group="1"';
 return `<div class="note row" style="justify-content:space-between;background:var(--grn-bg);color:var(--grn)"><b>${text}</b><span class="row"><button class="btn sm" data-a="preview" data-id="${first.id}"${g}>View</button><button class="btn sm" data-a="print" data-id="${first.id}"${g}>${one?"Print":"Print all"}</button></span></div>`}
// One bill on paper. It is printed under its own store name, which was copied onto the bill when it was saved.
// Users & Settings: the details of each store (the first, Homeopathic, is the main store).
function storeCards(){const list=S.stores&&S.stores.length?S.stores:SYSTEMS.map(s=>({system:s,name:s==="Homeopathic"?S.clinic.name:"",phone:s==="Homeopathic"?S.clinic.phone:"",address:s==="Homeopathic"?S.clinic.address:"",licence:s==="Homeopathic"?(S.clinic.licence||""):"",gstin:s==="Homeopathic"?(S.clinic.gstin||""):"",footer:s==="Homeopathic"?(S.clinic.footer||""):"",nextNumber:1001}));
 return list.map(st=>{const k=st.system.toLowerCase(),main=st.system==="Homeopathic";
  return `<section class="store-box" aria-label="${esc(st.system)} store"><div class="store-head"><h3>${esc(st.system)} store${storeLabel(st.system)!==st.system?` <small>(bills say ${esc(storeLabel(st.system))})</small>`:""}${main?` <small>· main store</small>`:""}</h3>
   <span class="next-no">Next bill number <b id="c-next-${k}" aria-readonly="true">${esc(billRef({system:st.system,no:st.nextNumber||1001}))}</b></span></div>
   <div class="fgrid store-grid"><label class="f"><span>Store name</span><input class="in" id="c-name-${k}" value="${esc(st.name)}"></label><label class="f"><span>Licence no.</span><input class="in" id="c-lic-${k}" value="${esc(st.licence)}"></label><label class="f"><span>GSTIN (optional)</span><input class="in" id="c-gst-${k}" value="${esc(st.gstin||"")}" maxlength="20" placeholder="15 characters"></label>
   <label class="f"><span>Phone</span><input class="in" id="c-phone-${k}" value="${esc(st.phone)}"></label><label class="f"><span>Address</span><input class="in" id="c-addr-${k}" value="${esc(st.address)}"></label><label class="f"><span>Footer line (optional)</span><input class="in" id="c-foot-${k}" value="${esc(st.footer||"")}" maxlength="150" placeholder="Printed at the bottom of its bills"></label></div>
   <p class="hint">Only what is filled in is printed. Nothing is taken from another store. The next bill number is only shown: it goes up by itself when a bill is saved.</p></section>`}).join("")}
function paperHtml(b,draft){const c=S.clinic;const contact=[b.storeAddress,b.storePhone?"Ph: "+b.storePhone:""].filter(Boolean).join(" · "); // an empty line is not printed
 return `<div class="paper" style="--pz:${PAPERS[billPaper()].screen}"><div class="lh"><div class="cn">${esc(b.store||storeNameFor(b.system))}</div>${c.doctor?`<div style="font-weight:600">${esc(c.doctor)}</div>`:""}${contact?`<div class="addr">${esc(contact)}</div>`:""}${b.storeLicence?`<div class="addr">Licence No.: ${esc(b.storeLicence)}</div>`:""}${b.storeGstin?`<div class="addr">GSTIN: ${esc(b.storeGstin)}</div>`:""}</div>
 <div class="ttl">MEDICINE BILL ${b.status==="cancelled"?' <span class="stamp">CANCELLED</span>':""}${draft?' <span class="stamp" style="border-color:#D97706;color:#D97706">DRAFT</span>':""}</div>
 <div class="meta"><div><b>Bill No:</b> ${draft?"(given on save)":esc(billRef(b))}</div><div><b>Date:</b> ${fmtD(b.ts)}, ${fmtT(b.ts)}</div><div><b>Patient:</b> ${esc(b.patient)}</div><div><b>Age:</b> ${b.age?esc(b.age)+" yrs":"—"}</div><div><b>Address:</b> ${esc(b.address||"—")}</div><div><b>Phone:</b> ${esc(b.phone||"—")}</div></div>
 <div class="scroll"><table><thead><tr><th>#</th><th>Medicine / Company</th><th>Batch</th><th>Expiry</th><th class="r">Qty</th><th class="r">Rate</th><th class="r">Amount</th></tr></thead><tbody>
 ${b.items.map((it,i)=>`<tr><td>${i+1}</td><td>${esc(it.name)}<small>${esc(it.company)}</small></td><td>${it.alloc.map(a=>esc(a.batch)).join(", ")}</td><td>${fmtM(it.alloc[0]?.exp)}</td><td class="r">${it.qty}</td><td class="r">${it.price.toFixed(2)}</td><td class="r">${(it.qty*it.price).toFixed(2)}</td></tr>`).join("")}</tbody></table></div>
 <div class="tot"><div><span>Items</span><span>${b.items.length}</span></div><div><span>Subtotal</span><span>${rs(b.total)}</span></div><div class="g"><span>Total</span><span>${rs(b.total)}</span></div></div>
 <div style="font-size:12px;color:#475569;margin-top:8px">Amount in words: ${words(b.total)} Rupees Only</div>
 <div class="foot"><div></div><div class="sign"><i></i>Authorised Signature</div></div>
 <div style="text-align:center;font-size:11px;color:#64748B;margin-top:22px;border-top:1px dashed #CBD5E1;padding-top:10px">Thank you! Please check medicines and expiry before leaving the counter.</div>${b.storeFooter?`<div class="addr" style="margin-top:6px">${esc(b.storeFooter)}</div>`:""}</div>`}
// Save the cart. One request, one transaction on the server: every bill of the cart is saved, or none.
async function saveBills(fromDraft,btn){const B=UI.bill;if(UI.saving)return;UI.saving=true;if(btn)btn.disabled=true;
 const backToForm=()=>{if(UI.view!=="new-bill"){UI.view="new-bill";UI.previewId=null}render()};
 try{
  const r=await api("POST","/api/bills/",{patient:B.patient,age:B.age,address:B.address,phone:B.phone,items:B.items.map(i=>({medId:i.medId,qty:i.qty,price:i.price}))});
  if(!r.ok){ // nothing was saved: refresh stock and prices, keep the form as typed, show the reason
   if(r.status!==401){await loadStock();for(const it of B.items){const m=med(it.medId);if(m)it.price=m.price;const plan=allocate(it.medId,it.qty);if(plan)it.alloc=plan}B.err=r.data.detail||"The bill was not saved. Try again.";backToForm()}
   return}
  applyBills(r.data);const bills=r.data.bills||[r.data.bill],first=bills[0],ids=bills.map(b=>b.id);
  UI.bill={items:[],patient:"",phone:"",age:"",address:"",err:""};clearDraft("nb-");UI.sys.nb="All";
  const msg=bills.length===1?`${billRef(first)} saved. Stock updated.`:`${bills.length} bills saved (${bills.map(billRef).join(", ")}). Stock updated.`;
  UI.lastSaved=ids;UI.group=bills.length>1?ids:null;
  if(fromDraft){if(UI.hist.length&&UI.hist[UI.hist.length-1].view==="new-bill")UI.hist.pop();pushHistFor("new-bill");UI.previewId=first.id;UI.view="preview";render();toast(msg)}else{render();toast(msg)}
 }finally{UI.saving=false}}

/* ---------- views ---------- */
const views={
dashboard(){const u=me();const sel=isDoc()?storeSel("dash"):"All";const al=alerts(sel);const cnt=l=>al.filter(a=>a.label===l).length;
 const todayBills=S.bills.filter(b=>isToday(b.ts));
 const alertCards=card("Expired",cnt("Expired"),"Remove from shelf","red","medicines")+card("Near expiry",cnt("Near expiry"),`Within ${expDays()} days`,"amb","medicines")+card("Stock out",cnt("Stock out"),"Order now","red","orders")+card("Low stock",cnt("Low stock"),"Order in advance","amb","orders");
 if(isDoc()){const ready=sel==="All"?!!S.ov:!!(S.ovF&&S.ovF.store===sel);const ov=(sel==="All"?S.ov:ready?S.ovF:null)||{todaySales:0,todayBills:0,monthSales:0,monthBills:0,week:[],cancelRequests:0,byStore:[]};
  return head(`Good ${new Date().getHours()<12?"morning":new Date().getHours()<17?"afternoon":"evening"}, ${u.name.split(" ").slice(0,2).join(" ")}`,"Your whole store at a glance.",`<button class="btn" data-go="reports">Reports</button><button class="btn primary" data-go="new-bill">+ New Bill</button>`)+
  `${storeButtons("dash",sel)}<div class="cards">${card("Today's sales",ready?rs0(ov.todaySales):"…",pl(ov.todayBills,"bill"),"","bills")}${card("This month",ready?rs0(ov.monthSales):"…",pl(ov.monthBills,"bill"),"","reports")}${alertCards}</div>
  <div class="box"><div class="box-h"><h2>Sales by store</h2><span style="color:var(--muted);font-size:13px">${sel==="All"?"All stores":esc(storeLabel(sel))}</span></div><div class="scroll"><table><thead><tr><th>Store</th><th class="r">Sales today</th><th class="r">Bills today</th><th class="r">Sales this month</th><th class="r">Bills this month</th></tr></thead><tbody>${(ov.byStore||[]).map(r=>`<tr><td>${esc(r.store)} ${sysTag(r.system)}</td><td class="r num">${rs0(r.todaySales)}</td><td class="r num">${r.todayBills}</td><td class="r num">${rs0(r.monthSales)}</td><td class="r num">${r.monthBills}</td></tr>`).join("")||`<tr><td colspan="5" class="empty">${ready?"No stores.":"Loading…"}</td></tr>`}</tbody></table></div></div>
  <div class="grid2">${alertsTable(7,sel)}<div style="display:grid;gap:20px;min-width:0"><div class="box"><div class="box-h"><h2>This week's sales</h2><span style="color:var(--muted);font-size:13px">Today highlighted</span></div>${weekBars()}</div>
  <div class="box"><div class="box-h"><h2>Activity log</h2><button class="link" data-go="activity">Who did what</button></div>${((S.ov&&S.ov.recentActivity)||[]).map(a=>`<div class="logrow flat ${a.warn?"warn":""}"><time>${fmtT(a.ts)}</time><span class="dt">${esc(a.user)}: ${esc(a.detail)}</span></div>`).join("")}</div></div></div>`}
 return head("Good "+(new Date().getHours()<12?"morning":"day")+", "+u.name,"Start your day's work here.",`<button class="btn primary lg" data-go="new-bill">+ New Bill</button>`)+
  `<div class="cards">${card("Today's bills",todayBills.length,"Made today","","today")}${alertCards}</div>
  <div class="grid2">${alertsTable(7)}<div class="box"><div class="box-h"><h2>Today's bills</h2><button class="link" data-go="today">See all</button></div><div class="scroll"><table><thead><tr><th>Bill</th><th>Patient</th><th>Time</th><th class="r">Amount</th></tr></thead><tbody>
  ${todayBills.slice(-6).reverse().map(b=>`<tr class="click" data-a="preview" data-id="${b.id}"><td><b>${esc(billRef(b))}</b></td><td>${esc(b.patient)}</td><td>${fmtT(b.ts)}</td><td class="r num">${rs(b.total)}</td></tr>`).join("")||`<tr><td colspan="4" class="empty">No bills yet today.</td></tr>`}</tbody></table></div>
  <div class="note" style="margin:12px 20px 20px">Wrong bill? Open it and send a cancel request. The Owner approves it.</div></div></div>`},

"new-bill"(){const B=UI.bill;const sub=B.items.reduce((s,i)=>s+i.qty*i.price,0);
 return head("New Bill","Stock goes down automatically when the bill is saved.",`<span style="color:var(--muted)">Bill No. <b style="color:var(--ink)">given on save</b> · ${fmtD(Date.now())}</span>`)+
 savedBanner()+
 `<div class="grid-side"><div class="box pad">
  <div class="fgrid c2"><label class="f"><span>Patient name</span><input class="in" id="nb-patient" value="${esc(B.patient)}" placeholder="Full name"></label><label class="f"><span>Age</span><input class="in num" id="nb-age" type="number" min="0" max="120" value="${esc(B.age||"")}" placeholder="Years"></label><label class="f"><span>Address</span><input class="in" id="nb-addr" value="${esc(B.address||"")}" placeholder="Village / area, city"></label><label class="f"><span>Phone (optional)</span><input class="in" id="nb-phone" value="${esc(B.phone)}" inputmode="tel" placeholder="10-digit number"></label></div>
  ${sysButtons("nb",sysPick("nb"))}
  <div class="fline">${combo("nb","Select medicine",true)}<label class="f" style="width:100px"><span>Qty</span><input class="in num" id="nb-qty" type="number" min="1" value="${esc(UI.draft["nb-qty"]||"1")}"></label><button class="btn lg" data-a="bill-add">Add</button></div>
  <div class="err" id="nb-err" ${B.err?"":"hidden"}>${esc(B.err)}</div>
  <div class="note">The batch is picked automatically: the one that expires first goes out first.</div>
  <div class="scroll" style="border:1px solid var(--line);border-radius:8px"><table class="tbl-cards"><thead><tr><th>Medicine / Company</th><th>Batch</th><th>Expiry</th><th class="r">Qty</th><th class="r">Price</th><th class="r">Amount</th><th class="r"><span class="sr" style="position:absolute;left:-9999px">Remove</span></th></tr></thead><tbody>
  ${B.items.length?B.items.map((it,i)=>`<tr><td>${esc(it.name)} ${sysTag(itemSystem(it))}<small>${esc(it.company)}</small></td><td data-l="Batch">${it.alloc.map(a=>esc(a.batch)).join(", ")}</td><td data-l="Exp">${fmtM(it.alloc[0].exp)}</td><td class="r num" data-l="Qty">${it.qty}</td><td class="r num" data-l="Price">${it.price.toFixed(2)}</td><td class="r num" data-l="Amount">${(it.qty*it.price).toFixed(2)}</td><td class="r" style="margin-left:auto"><button class="x" data-a="bill-rm" data-i="${i}" aria-label="Remove ${esc(it.name)}">×</button></td></tr>`).join(""):`<tr><td colspan="7" class="empty">Pick a medicine above and press Add.</td></tr>`}
  </tbody></table></div></div>
  <aside class="box pad"><h2 style="font-size:17px">Summary</h2>
   <div class="row" style="justify-content:space-between"><span>Items</span><span class="num">${B.items.length}</span></div>
   <div class="row" style="justify-content:space-between"><span>Subtotal</span><span class="num">${rs(sub)}</span></div>
   <div class="row" style="justify-content:space-between;color:var(--muted)"><span>GST</span><span>Later</span></div>
   <div class="row" style="justify-content:space-between;border-top:1px solid var(--line);padding-top:12px;font-size:20px;font-weight:700"><span>Total</span><span class="num">${rs(sub)}</span></div>
   ${cartNote(B)}<button class="btn primary lg block" data-a="bill-save" ${B.items.length?"":"disabled"}>Save Bill</button>
   <div class="row" style="flex-wrap:nowrap"><button class="btn lg grow" data-a="bill-view" ${B.items.length?"":"disabled"}>View Bill</button><button class="btn lg grow" data-a="bill-view" data-print="1" ${B.items.length?"":"disabled"}>Print Bill</button></div>
   <button class="btn grey lg block" data-a="bill-clear">Clear</button>
   <small style="color:var(--muted);text-align:center">View and Print do not save. Only Save Bill saves the bill and updates stock.</small></aside></div>`},

preview(){const draft=UI.previewId==="draft";let list;
 if(draft)list=UI.draftBills||[];
 else{const one=S.bills.find(x=>x.id===UI.previewId);const grp=UI.group&&UI.group.length>1&&UI.group.includes(UI.previewId)?UI.group.map(id=>S.bills.find(x=>x.id===id)).filter(Boolean):null;list=grp&&grp.length>1?grp:(one?[one]:[])}
 if(!list.length)return views.dashboard();
 const multi=list.length>1,b=list[0];
 const acts=x=>(x.status==="paid"?`<button class="btn danger" data-a="cancel-ask" data-id="${x.id}">${isDoc()?"Cancel Bill":"Request Cancel"}</button>`:"")+(isDoc()&&x.status==="cancel_req"?`<button class="btn danger" data-a="approve" data-id="${x.id}">Yes, cancel bill</button><button class="btn primary" data-a="reject" data-id="${x.id}">No, keep bill</button>`:"");
 const title=draft?"Bill preview":multi?list.map(billRef).join(", "):billRef(b);
 const right=draft?`${paperPick()}<button class="btn" data-a="print">${multi?"Print all bills":"Print"}</button><button class="btn primary" data-a="bill-save" data-from="draft">${multi?"Save "+list.length+" bills":"Save Bill"}</button>`:`${multi?"":acts(b)}${paperPick()}<button class="btn" data-a="pdf">Download PDF</button><button class="btn" data-a="print">${multi?"Print all bills":"Print Bill"}</button><button class="btn primary" data-go="new-bill">+ New Bill</button>`;
 const cancelNote=x=>x.status==="cancel_req"?`<div class="note">Cancel requested: ${esc(x.reason)}. ${isDoc()?"Yes, cancel bill cancels it and puts the medicines back in stock. No, keep bill keeps it as paid.":"Waiting for the Owner."}</div>`:"";
 const bar=(x,i)=>`<div class="bill-bar row" style="--pz:${PAPERS[billPaper()].screen}"><b>${draft?"Bill "+(i+1)+" of "+list.length:esc(billRef(x))}</b>${sysTag(x.system)}<span>${esc(x.store||storeNameFor(x.system))}</span>${draft?"":billStatus(x)}<span class="grow"></span>${draft?"":acts(x)}</div>`;
 return `<div class="head"><div class="row"><h1>${esc(title)}</h1>${draft?badge("Not saved yet","amb"):multi?badge(list.length+" bills from one cart","gry"):billStatus(b)}</div><div class="row">${right}</div></div>
 ${draft?`<div class="note">This is a preview. Nothing is saved and stock has not changed. Go back to edit, or press ${multi?"Save "+list.length+" bills":"Save Bill"}.</div>`:""}
 ${multi?`<div class="note"><b>${draft?esc(splitMsg(cartGroups(list.flatMap(x=>x.items)))):"This cart made "+list.length+" bills, one for each system."}</b> One Print click prints each bill on its own page.</div>`:cancelNote(b)}
 ${list.map((x,i)=>(multi?bar(x,i)+cancelNote(x):"")+paperHtml(x,draft)).join("")}`},

bills(){const f=UI.filters.bills||(UI.filters.bills={q:"",st:"all",when:"all"});const q=f.q.trim();
 if((!BH.ready&&!BH.loading)||BH.stale){BH.stale=false;loadBillsHistory()}
 const top=head("Bills History",q?"Search results, newest first.":"All bills by year, month and date. Approve or reject cancel requests here.",`<button class="btn primary" data-go="new-bill">+ New Bill</button>`)+`${sysButtons("bills",f.sys||"All")}<div class="filters"><input class="in grow" id="f-bills-q" data-f="bills.q" value="${esc(f.q)}" placeholder="Search by bill no. (like Pharmacy #1001), patient name or phone"><select class="in" data-f="bills.when" id="f-bills-when"><option value="all">All dates</option><option value="today" ${f.when==="today"?"selected":""}>Today</option><option value="7" ${f.when==="7"?"selected":""}>Last 7 days</option></select><select class="in" data-f="bills.st" id="f-bills-st"><option value="all">All status</option><option value="paid" ${f.st==="paid"?"selected":""}>Paid</option><option value="cancel_req" ${f.st==="cancel_req"?"selected":""}>Cancel requested</option><option value="cancelled" ${f.st==="cancelled"?"selected":""}>Cancelled</option></select></div>`;
 if(!BH.ready)return top+`<div class="box"><div class="empty">Loading bills…</div></div>`;
 if(BH.err)return top+`<div class="note" style="background:var(--red-bg);color:var(--red)">${esc(BH.err)}</div>`;
 const acts=b=>`<div class="acts"><button class="btn sm" data-a="preview" data-id="${b.id}">View</button><button class="btn sm" data-a="print" data-id="${b.id}">Print</button>${b.status==="cancel_req"?`<button class="btn danger sm" data-a="approve" data-id="${b.id}">Yes, cancel bill</button><button class="btn primary sm" data-a="reject" data-id="${b.id}">No, keep bill</button>`:""}</div>`;
 const rowH=(b,wd)=>`<tr class="${b.status==="cancel_req"?"warn":""}"><td><b>${esc(billRef(b))}</b></td><td>${wd?fmtD(b.ts)+"<small>"+fmtT(b.ts)+"</small>":fmtT(b.ts)}</td><td>${esc(b.patient)}</td><td class="hide-md" data-l="Store">${sysTag(b.system,b.store)}</td><td class="r num">${b.items.length}</td><td class="r num">${rs(b.total)}</td><td class="hide-md">${esc(b.by)}</td><td>${billStatus(b)}</td><td>${acts(b)}</td></tr>`;
 const thead=d=>`<thead><tr><th>Bill No.</th><th>${d?"Date &amp; time":"Time"}</th><th>Patient</th><th class="hide-md">Store</th><th class="r">Items</th><th class="r">Amount</th><th class="hide-md">Billed by</th><th>Status</th><th class="r">Actions</th></tr></thead>`;
 if(q){const {rows,pager}=paged("bills",BH.results);return top+`<div class="row" style="justify-content:space-between"><span><b>${pl(BH.count,"result")}</b> <span style="color:var(--muted)">for “${esc(f.q)}”</span></span><button class="link" data-a="bills-q-clear">× Clear search</button></div>${BH.count>BH.results.length?`<div class="note">Showing the newest ${BH.results.length} of ${BH.count}. Type more of the name or number to narrow it down.</div>`:""}<div class="box"><div class="scroll"><table>${thead(1)}<tbody>${rows.map(b=>rowH(b,1)).join("")||`<tr><td colspan="9" class="empty">No bills match your search.</td></tr>`}</tbody></table></div>${pager}</div>`}
 const tag=(n,t)=>badge(pl(n,"bill")+" · "+rs0(t),"gry");const reqTag=n=>n?badge("Cancel request","amb"):"";
 const dayHtml=d=>{const k="d"+d.date,open=BH.open.has(k);const list=BH.days[d.date];
  return `<details class="grp d" data-key="${k}" data-day="${d.date}" ${open?"open":""}><summary>${new Date(d.date+"T00:00:00").toLocaleDateString("en-IN",{weekday:"long",day:"numeric",month:"short",year:"numeric"})}<span class="sum-r">${reqTag(d.requests)}${tag(d.count,d.total)}</span></summary>${list?`<div class="tree-tbl scroll"><table>${thead(0)}<tbody>${list.map(b=>rowH(b,0)).join("")}</tbody></table></div>`:`<div class="empty">Loading…</div>`}</details>`};
 return top+`<div class="box" style="overflow:hidden">${BH.tree.map(y=>{const ky="y"+y.year;
  return `<details class="grp y" data-key="${ky}" ${BH.open.has(ky)?"open":""}><summary>${y.year}<span class="sum-r">${reqTag(y.requests)}${tag(y.count,y.total)}</span></summary>${y.months.map(m=>{const km="m"+y.year+"-"+m.month;
   return `<details class="grp m" data-key="${km}" ${BH.open.has(km)?"open":""}><summary>${new Date(y.year,m.month-1,1).toLocaleDateString("en-IN",{month:"long",year:"numeric"})}<span class="sum-r">${reqTag(m.requests)}${tag(m.count,m.total)}</span></summary>${m.days.map(dayHtml).join("")}</details>`}).join("")}</details>`}).join("")||`<div class="empty">No bills match these filters.</div>`}</div>`},

today(){const list=S.bills.filter(b=>isToday(b.ts)).sort((a,b)=>b.ts-a.ts);
 return head("Today's Bills","Bills made today. To cancel one, send a request to the Owner.",`<button class="btn primary" data-go="new-bill">+ New Bill</button>`)+
 `<div class="cards">${card("Today's bills",list.length,fmtD(Date.now()))}${card("Cancel requests",list.filter(b=>b.status==="cancel_req").length,"Waiting for the Owner","amb")}</div>
 <div class="box"><div class="scroll"><table><thead><tr><th>Bill No.</th><th>Time</th><th>Patient</th><th>Store</th><th class="r">Items</th><th class="r">Amount</th><th>Status</th><th class="r">Actions</th></tr></thead><tbody>
 ${list.map(b=>`<tr class="${b.status==="cancel_req"?"warn":""}"><td><b>${esc(billRef(b))}</b></td><td>${fmtT(b.ts)}</td><td>${esc(b.patient)}</td><td>${sysTag(b.system,b.store)}</td><td class="r">${b.items.length}</td><td class="r num">${rs(b.total)}</td><td>${billStatus(b)}</td><td><div class="acts"><button class="btn sm" data-a="preview" data-id="${b.id}">View</button><button class="btn sm" data-a="print" data-id="${b.id}">Print</button>${b.status==="paid"?`<button class="btn danger sm" data-a="cancel-ask" data-id="${b.id}">Request Cancel</button>`:""}</div></td></tr>`).join("")||`<tr><td colspan="8" class="empty">No bills yet today.</td></tr>`}
 </tbody></table></div></div>`},

"stock-in"(){const T=UI.stock;const total=T.items.reduce((s,i)=>s+i.qty*i.buy,0);
 return head("Stock In","Enter medicines received from the dealer. Copy the details from the dealer's bill.",`<button class="btn" data-a="import-open">Import from Excel / CSV</button>`)+
 `<div class="box pad"><h2 style="font-size:16px">1. Dealer bill details</h2><div class="fgrid">
  <label class="f"><span>Firm / Dealer</span><select class="in" id="si-dealer"><option value="">Select dealer</option>${S.dealers.map(d=>`<option value="${d.id}" ${T.dealerId===d.id?"selected":""}>${esc(d.name)}</option>`).join("")}</select></label>
  <label class="f"><span>Dealer bill no.</span><input class="in" id="si-bill" value="${esc(T.billNo)}" placeholder="e.g. INV-2291"></label>
  <label class="f"><span>Bill date</span><input class="in" id="si-date" type="date" value="${T.date}"></label>
  <label class="f"><span>Status</span><select class="in" id="si-status"><option value="received">Received</option><option value="pending" ${T.status==="pending"?"selected":""}>Pending (ordered, not arrived)</option></select></label>
  ${T.status==="pending"?`<label class="f"><span>Expected by</span><input class="in" id="si-exp-by" type="date" value="${T.expected}"></label>`:""}</div>${isDoc()?`<p class="hint"><button class="link" data-a="dealer-add" type="button">+ Add new dealer</button></p>`:""}</div>
 <div class="box pad"><h2 style="font-size:16px">2. Add medicines from this bill</h2>
  ${sysButtons("si",sysPick("si"))}
  <div class="fline fill">${combo("si","Select medicine",false)}
   ${T.status==="received"?`<label class="f" style="width:130px"><span>Batch no.</span><input class="in" id="si-batch" value="${esc(UI.draft["si-batch"]||"")}" placeholder="e.g. PCM2511"></label><label class="f" style="width:150px"><span>Mfg month</span><input class="in" id="si-mfg" type="month" value="${esc(UI.draft["si-mfg"]||"")}"></label><label class="f" style="width:150px"><span>Expiry month</span><input class="in" id="si-expm" type="month" value="${esc(UI.draft["si-expm"]||"")}"></label>`:""}
   <label class="f" style="width:90px"><span>Quantity</span><input class="in num" id="si-qty" type="number" min="1" value="${esc(UI.draft["si-qty"]||"")}" placeholder="0"></label><label class="f" style="width:110px"><span>Buy price (₹)</span><input class="in num" id="si-buy" type="number" min="0" step="0.01" value="${esc(UI.draft["si-buy"]||"")}" placeholder="0.00"></label><button class="btn lg" data-a="stock-add">Add</button></div>
  <div class="err" id="si-err" ${T.err?"":"hidden"}>${esc(T.err)}</div>
  <div class="scroll" style="border:1px solid var(--line);border-radius:8px"><table class="tbl-cards"><thead><tr><th>Medicine / Company</th>${T.status==="received"?"<th>Batch</th><th>Mfg</th><th>Expiry</th>":""}<th class="r">Qty</th>${buyVisible()?`<th class="r">Buy price</th><th class="r">Amount</th>`:""}<th class="r"></th></tr></thead><tbody>
  ${T.items.length?T.items.map((it,i)=>{const m=med(it.medId);return `<tr><td>${esc(m.name)}<small>${esc(m.company)}</small></td>${T.status==="received"?`<td data-l="Batch">${esc(it.batch)}</td><td data-l="Mfg">${fmtM(it.mfg)}</td><td data-l="Exp">${fmtM(it.exp)}</td>`:""}<td class="r num" data-l="Qty">${it.qty}</td>${buyVisible()?`<td class="r num" data-l="Buy">${it.buy.toFixed(2)}</td><td class="r num" data-l="Amount">${(it.qty*it.buy).toFixed(2)}</td>`:""}<td class="r" style="margin-left:auto"><button class="x" data-a="stock-rm" data-i="${i}" aria-label="Remove">×</button></td></tr>`}).join(""):`<tr><td colspan="8" class="empty">No medicines added yet.</td></tr>`}
  </tbody></table></div>
  <div class="row" style="justify-content:space-between"><div class="row"><span style="color:var(--muted)">${T.items.length} items · ${T.items.reduce((s,i)=>s+i.qty,0)} units</span>${buyVisible()?`<b style="font-size:20px" class="num">Total ${rs(total)}</b>`:""}</div>
  <div class="row"><button class="btn grey lg" data-a="stock-clear">Clear</button><button class="btn primary lg" data-a="stock-save" ${T.items.length?"":"disabled"}>${T.status==="pending"?"Save Order":"Save Stock"}</button></div></div></div>`},

medicines(){const f=UI.filters.med||(UI.filters.med={q:"",type:"all",st:"all",sys:"All"});if(!f.sys)f.sys="All";const q=f.q.toLowerCase();
 const list=S.medicines.filter(m=>m.active).filter(m=>(!q||m.name.toLowerCase().includes(q)||m.company.toLowerCase().includes(q))&&(f.sys==="All"||sysOf(m)===f.sys)&&(f.type==="all"||m.type===f.type)&&(f.st==="all"||medStatus(m)[0]===f.st));
 const {rows,pager}=paged("med",list);const types=MED_TYPES.filter(t=>S.medicines.some(m=>m.type===t)); // the same order as the form: Other is last
 return head("Medicines","All medicines in the store. Add a medicine once, then pick it from the list in New Bill and Stock In.",`<button class="btn" data-a="import-open">Import from Excel / CSV</button><button class="btn primary" data-a="med-add">+ Add Medicine</button>`)+
 `${sysButtons("med",f.sys)}<div class="filters"><input class="in grow" id="f-med-q" data-f="med.q" value="${esc(f.q)}" placeholder="Search medicine or company"><select class="in" id="f-med-type" data-f="med.type"><option value="all">All types</option>${types.map(t=>`<option ${f.type===t?"selected":""}>${t}</option>`).join("")}</select><select class="in" id="f-med-st" data-f="med.st"><option value="all">All stock</option>${["In stock","Low stock","Near expiry","Has expired","Stock out"].map(t=>`<option ${f.st===t?"selected":""}>${t}</option>`).join("")}</select></div>
 <div class="box"><div class="scroll"><table class="tbl-cards"><thead><tr><th>Medicine</th><th>Company</th><th>System</th><th class="hide-md">Firm / Dealer</th><th>Type</th><th class="r">Price</th><th class="r">Stock</th><th class="r hide-md">Low limit</th><th>Status</th><th class="r">Actions</th></tr></thead><tbody>
 ${rows.map(m=>{const [s,k]=medStatus(m);return `<tr><td><b style="font-weight:500">${esc(m.name)}</b></td><td data-l="Company">${esc(m.company)}</td><td data-l="System">${sysTag(sysOf(m))}</td><td class="hide-md" data-l="Dealer">${esc(dealer(m.dealerId)?.name||"—")}</td><td class="ell" data-l="Type" title="${esc(typeLabel(m))}">${esc(typeLabel(m))}</td><td class="r num" data-l="Price \u20b9">${m.price.toFixed(2)}</td><td class="r num" data-l="Stock">${stockOf(m.id)}</td><td class="r num hide-md" data-l="Low limit">${m.low}</td><td>${badge(s,k)}</td><td class="td-acts"><div class="acts"><button class="btn sm" data-a="batches" data-id="${m.id}">Batches</button>${isDoc()?`<button class="btn sm" data-a="med-edit" data-id="${m.id}">Edit</button><button class="btn danger sm" data-a="med-del" data-id="${m.id}">Delete</button>`:""}</div></td></tr>`}).join("")||`<tr><td colspan="10" class="empty">No medicines match. Try another search or add a new medicine.</td></tr>`}
 </tbody></table></div>${pager}</div>`},

orders(){const list=S.purchases.filter(p=>p.status==="pending").sort((a,b)=>a.expected.localeCompare(b.expected));const t=daysFromNow(0);
 const st=p=>p.expected<t?["Late","red"]:p.expected===t?["Due today","amb"]:["On time","grn"];
 return head("Pending Orders","Medicines ordered from dealers that have not arrived yet.",`<button class="btn primary" data-a="new-order">+ New Order</button>`)+
 `<div class="cards">${card("Pending orders",list.length,"Waiting to arrive")}${card("Late",list.filter(p=>p.expected<t).length,"Past expected date","red")}${card("Due today",list.filter(p=>p.expected===t).length,"Expected today","amb")}</div>
 <div class="box"><div class="scroll"><table><thead><tr><th>Order date</th><th>Dealer</th><th>Medicines</th><th>Expected by</th><th>Status</th><th class="r">Actions</th></tr></thead><tbody>
 ${list.map(p=>{const [s,k]=st(p);const first=med(p.items[0].medId);return `<tr class="${k==="red"?"warn":""}"><td>${fmtD(p.date)}</td><td>${esc(dealer(p.dealerId)?.name)}</td><td>${esc(first.name)}, ${esc(first.company)} ×${p.items[0].qty}${p.items.length>1?`<small>+ ${p.items.length-1} more</small>`:""}</td><td>${fmtD(p.expected)}</td><td>${badge(s,k)}</td><td><div class="acts"><button class="btn sm" data-a="order-view" data-id="${p.id}">View</button><button class="btn primary sm" data-a="order-recv" data-id="${p.id}">Mark Received</button></div></td></tr>`}).join("")||`<tr><td colspan="6" class="empty">No pending orders. Use + New Order to record one.</td></tr>`}
 </tbody></table></div></div>
 <div class="note">"Mark Received" asks for the batch no. and expiry of each medicine, then adds them to stock.</div>`},

dealers(){const f=UI.filters.dl||(UI.filters.dl={dealer:"all",pay:"all",q:""});if(f.q===undefined)f.q="";
 if((!DL.ready&&!DL.loading)||DL.stale){DL.stale=false;loadDealersView()}
 const amt=p=>p.items.reduce((s,i)=>s+i.qty*i.buy,0);const pst=p=>p.paid>=amt(p)-0.01?["Paid","grn"]:p.paid>0?["Part paid","amb"]:["Unpaid","red"];
 const sm=DL.summary||{deliveries:0,total:0,paid:0,due:0,billsPaid:0,billsNotPaid:0,lastDate:"",lastBillNo:""};
 const {rows,pager}=paged("dl",DL.rows);
 return head("Dealers & Purchases","Every delivery from every dealer. Check what came in and what you still owe.",`<button class="btn primary" data-a="dealer-add">+ Add Dealer</button>`)+
 `<div class="filters"><input class="in grow" id="f-dl-q" data-f="dl.q" value="${esc(f.q)}" placeholder="Search dealer bill no., dealer or medicine"><select class="in" id="f-dl-dealer" data-f="dl.dealer"><option value="all">All dealers</option>${S.dealers.map(d=>`<option value="${d.id}" ${f.dealer===d.id?"selected":""}>${esc(d.name)}</option>`).join("")}</select><select class="in" id="f-dl-pay" data-f="dl.pay"><option value="all">All payments</option>${["Paid","Part paid","Unpaid"].map(x=>`<option ${f.pay===x?"selected":""}>${x}</option>`).join("")}</select></div>
 <div class="cards">${card("Total purchased",rs0(sm.total),sm.deliveries+" deliveries")}${card("Paid",rs0(sm.paid),sm.billsPaid+" bills paid","grn")}${card("Due (to pay)",rs0(sm.due),sm.billsNotPaid+" bills not fully paid","red")}${card("Last delivery",sm.lastDate?fmtD(sm.lastDate):"—",sm.lastBillNo)}</div>
 <div class="box"><div class="box-h"><h2>Delivery history</h2></div><div class="scroll"><table><thead><tr><th>Date</th><th>Dealer bill no.</th><th>Dealer</th><th class="r">Items</th><th class="r">Amount</th><th class="r">Due</th><th>Payment</th><th class="r">Actions</th></tr></thead><tbody>
 ${!DL.ready?`<tr><td colspan="8" class="empty">Loading…</td></tr>`:rows.map(p=>{const [s,k]=pst(p);return `<tr><td>${fmtD(p.date)}</td><td><b style="font-weight:500">${esc(p.billNo)}</b></td><td>${esc(dealer(p.dealerId)?.name)}</td><td class="r">${p.items.length}</td><td class="r num">${rs0(amt(p))}</td><td class="r num">${rs0(Math.max(0,amt(p)-p.paid))}</td><td>${badge(s,k)}</td><td><div class="acts"><button class="btn sm" data-a="order-view" data-id="${p.id}">View</button>${s!=="Paid"?`<button class="btn primary sm" data-a="pay" data-id="${p.id}">Record Payment</button>`:""}</div></td></tr>`}).join("")||`<tr><td colspan="8" class="empty">No deliveries match.</td></tr>`}
 </tbody></table></div>${pager}</div>${DL.count>DL.rows.length?`<div class="note">Showing the newest ${DL.rows.length} of ${DL.count}. Use the search to narrow it down.</div>`:""}`},

reports(){const tab=UI.reportTab;const tabs=`<div class="tabs" role="tablist">${["Sales","Stock","Expiry","Dealer Dues"].map(t=>`<button class="${tab===t?"on":""}" data-a="rtab" data-t="${t}" role="tab" aria-selected="${tab===t}">${t}</button>`).join("")}</div>`;
 let body="";
 if(tab==="Sales"){
  if(!RP.from){RP.from=daysFromNow(0).slice(0,8)+"01";RP.to=daysFromNow(0)}
  if(RP.staleSales&&!RP.loadingSales){RP.staleSales=false;loadSales()}
  const range=`<div class="filters"><label class="f"><span>From</span><input class="in" id="rp-from" type="date" value="${RP.from}" max="${daysFromNow(0)}"></label><label class="f"><span>To</span><input class="in" id="rp-to" type="date" value="${RP.to}" max="${daysFromNow(0)}"></label></div>`;
  const D=RP.sales;
  if(!D)body=range+`<div class="box"><div class="empty">${RP.err?esc(RP.err):"Loading…"}</div></div>`;
  else{const prev=D.previousSales;const byDay=Object.fromEntries(D.byDay.map(x=>[x.date,x.sales]));
   const span=Math.round((new Date(D.to+"T00:00:00")-new Date(D.from+"T00:00:00"))/DAY)+1;let bars=[];
   if(span<=92){for(let k=0;k<span;k++){const d=new Date(new Date(D.from+"T00:00:00").getTime()+k*DAY);bars.push({label:fmtD(d),s:byDay[ymd(d)]||0})}}
   else{const m={};for(const x of D.byDay){const k=x.date.slice(0,7);m[k]=(m[k]||0)+x.sales}let c=new Date(D.from.slice(0,7)+"-01T00:00:00");const end=new Date(D.to+"T00:00:00");while(c<=end){bars.push({label:c.toLocaleDateString("en-IN",{month:"short",year:"numeric"}),s:m[ymd(c).slice(0,7)]||0});c=new Date(c.getFullYear(),c.getMonth()+1,1)}}
   const max=Math.max(1,...bars.map(x=>x.s));
   body=range+`<div class="cards">${card("Sales",rs0(D.sales),prev?`${D.sales>=prev?"▲":"▼"} vs ${rs0(prev)} in the period before`:fmtD(D.from)+" to "+fmtD(D.to))}${card("Bills",D.bills,pl(D.units,"unit")+" sold")}${card("Average bill",rs0(D.average),"Per patient")}${card("Profit",rs0(D.profit),"Sale price minus buy price")}</div>
   <div class="box"><div class="box-h"><h2>Sales by store</h2></div><div class="scroll"><table><thead><tr><th>Store</th><th>System</th><th class="r">Bills</th><th class="r">Units</th><th class="r">Sales</th><th class="r">Profit</th></tr></thead><tbody>${(D.bySystem||[]).map(x=>`<tr><td>${esc(x.store)}</td><td>${sysTag(x.system)}</td><td class="r num">${x.bills}</td><td class="r num">${x.units}</td><td class="r num">${rs0(x.sales)}</td><td class="r num">${rs0(x.profit)}</td></tr>`).join("")}</tbody></table></div></div>
   <div class="grid2"><div class="box"><div class="box-h"><h2>${span<=92?"Daily":"Monthly"} sales</h2></div><div class="bars">${bars.map((x,i)=>`<div class="bar ${i===bars.length-1?"on":""}" title="${x.label}: ${rs0(x.s)}"><i style="height:${Math.max(2,x.s/max*100)}%"></i></div>`).join("")}</div><div class="bar-x"><span>${bars[0]?bars[0].label:""}</span><span style="text-align:right">${bars.length?bars[bars.length-1].label:""}</span></div></div>
   <div class="box"><div class="box-h"><h2>Top selling medicines</h2></div><div class="scroll"><table><thead><tr><th>Medicine</th><th class="r">Units</th><th class="r">Amount</th></tr></thead><tbody>${D.top.map(t=>`<tr><td>${esc(t.name)} ${sysTag(t.system)}<small>${esc(t.company)}</small></td><td class="r num">${t.units}</td><td class="r num">${rs0(t.amount)}</td></tr>`).join("")||`<tr><td colspan="3" class="empty">No sales in this period.</td></tr>`}</tbody></table></div></div></div>`}}
 if(tab==="Stock"){const rowsS=S.medicines.filter(m=>m.active&&(storeSel("reports")==="All"||sysOf(m)===storeSel("reports"))).map(m=>{const st=stockOf(m.id);const val=usable(m.id).reduce((s,b)=>s+b.qty*b.buy,0);return{m,st,val}});
  body=`<div class="cards">${card("Stock value (buy price)",rs0(rowsS.reduce((s,r)=>s+r.val,0)),"All usable batches")}${card("Medicines",rowsS.length,"In the list")}${card("Out of stock",rowsS.filter(r=>!r.st).length,"Need ordering","red")}</div>
  <div class="box"><div class="scroll"><table><thead><tr><th>Medicine</th><th>System</th><th class="r">Stock</th><th class="r">Low limit</th><th class="r">Value</th><th>Status</th></tr></thead><tbody>${rowsS.map(r=>`<tr><td>${esc(r.m.name)}<small>${esc(r.m.company)}</small></td><td>${sysTag(sysOf(r.m))}</td><td class="r num">${r.st}</td><td class="r num">${r.m.low}</td><td class="r num">${rs0(r.val)}</td><td>${badge(...medStatus(r.m))}</td></tr>`).join("")}</tbody></table></div></div>`}
 if(tab==="Expiry"){const list=S.batches.filter(b=>b.qty>0&&(storeSel("reports")==="All"||sysOf(med(b.medId))===storeSel("reports"))&&(new Date(b.exp)-today0())/DAY<=90).sort((a,b)=>a.exp.localeCompare(b.exp));const loss=list.filter(b=>new Date(b.exp)<today0()).reduce((s,b)=>s+b.qty*b.buy,0);
  body=`<div class="cards">${card("Expiring in 90 days",list.length,"Batches")}${card("Already expired, value",rs0(loss),"Loss at buy price","red")}</div>
  <div class="box"><div class="scroll"><table><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th class="r">Qty</th><th>Status</th></tr></thead><tbody>${list.map(b=>{const d=(new Date(b.exp)-today0())/DAY;return `<tr><td>${esc(med(b.medId).name)}<small>${esc(med(b.medId).company)}</small></td><td>${esc(b.batch)}</td><td>${fmtD(b.exp)}</td><td class="r num">${b.qty}</td><td>${d<0?badge("Expired","red"):badge(Math.round(d)+" days left","amb")}</td></tr>`}).join("")||`<tr><td colspan="5" class="empty">Nothing expires in the next 90 days.</td></tr>`}</tbody></table></div></div>`}
 if(tab==="Dealer Dues"){if(RP.staleDues&&!RP.loadingDues){RP.staleDues=false;loadDues()}
  body=!RP.dues?`<div class="box"><div class="empty">Loading…</div></div>`:`<div class="cards">${card("Total purchased",rs0(RP.dues.total),"Received bills")}${card("Paid",rs0(RP.dues.paid),"","grn")}${card("Due (to pay)",rs0(RP.dues.due),"Still to pay","red")}</div>
  <div class="box"><div class="scroll"><table><thead><tr><th>Dealer</th><th class="r">Total purchased</th><th class="r">Paid</th><th class="r">Due</th></tr></thead><tbody>${RP.dues.dealers.map(r=>`<tr><td>${esc(r.name)}<small>${esc(r.phone)}</small></td><td class="r num">${rs0(r.total)}</td><td class="r num">${rs0(r.paid)}</td><td class="r num">${r.due>0?`<b style="color:var(--red)">${rs0(r.due)}</b>`:rs0(0)}</td></tr>`).join("")||`<tr><td colspan="4" class="empty">No dealers yet.</td></tr>`}</tbody></table></div></div>`}
 const rsel=storeSel("reports");return head("Reports","See how the store is doing.")+tabs+(tab==="Dealer Dues"?`<div class="note">Dealer dues are for all stores together.</div>`:storeButtons("reports",rsel))+body},

activity(){const q=UI.logQ.trim();const ql=q.toLowerCase();const f=UI.filters.log||(UI.filters.log={user:"all",type:"all",date:""});if(f.date===undefined)f.date="";
 if((!AH.ready&&!AH.loading)||AH.stale){AH.stale=false;loadActivity()}
 const row=(a,flat)=>{const hi=t=>{const s=esc(t);if(!ql)return s;const i=t.toLowerCase().indexOf(ql);return i<0?s:esc(t.slice(0,i))+"<mark>"+esc(t.slice(i,i+ql.length))+"</mark>"+esc(t.slice(i+ql.length))};const u=S.users.find(x=>x.name===a.user)||{name:a.user,role:a.role};
  return `<div class="logrow ${flat?"flat":""} ${a.warn?"warn":""}"><time>${flat?fmtD(a.ts)+"<br>":""}${fmtT(a.ts)}</time><span class="u">${avatar(u)}<span>${esc(a.user)}<small>${esc(a.role)}</small></span></span><span class="k">${badge(a.type,a.kind)}</span><span class="dt">${hi(a.detail)}</span></div>`};
 const top=head("Activity Log","Every action in the app: who did it and when. Nobody can edit it. Only the Owner can delete old history, from Users &amp; Settings.")+
 `<div class="filters"><input class="in grow" id="f-log-q" data-a-input="logq" value="${esc(UI.logQ)}" placeholder="Search: medicine, bill no., patient…"><select class="in" id="f-log-user" data-f="log.user"><option value="all">All users</option>${AH.users.map(u=>`<option ${f.user===u?"selected":""}>${esc(u)}</option>`).join("")}</select><select class="in" id="f-log-type" data-f="log.type"><option value="all">All actions</option>${AH.types.map(t=>`<option ${f.type===t?"selected":""}>${esc(t)}</option>`).join("")}</select><input class="in" id="f-log-date" data-f="log.date" type="date" value="${esc(f.date)}" max="${daysFromNow(0)}" title="Show one day only" aria-label="Show one day only"></div>`;
 if(!AH.ready)return top+`<div class="box"><div class="empty">Loading…</div></div>`;
 if(AH.err)return top+`<div class="note" style="background:var(--red-bg);color:var(--red)">${esc(AH.err)}</div>`;
 if(q){const {rows,pager}=paged("logq",AH.results,15);
  return top+`<div class="row" style="justify-content:space-between"><span><b>${AH.count} results</b> <span style="color:var(--muted)">for “${esc(UI.logQ)}” · newest first</span></span><button class="link" data-a="logq-clear">× Clear search</button></div>${AH.count>AH.results.length?`<div class="note">Showing the newest ${AH.results.length} of ${AH.count}. Type more to narrow it down.</div>`:""}<div class="box">${rows.map(a=>row(a,true)).join("")||`<div class="empty">Nothing found.</div>`}${pager}</div>`}
 const dayHtml=d=>{const k="d"+d.date,list=AH.days[d.date];
  return `<details class="grp d" data-s="ah" data-key="${k}" data-day="${d.date}" ${AH.open.has(k)?"open":""}><summary>${new Date(d.date+"T00:00:00").toLocaleDateString("en-IN",{weekday:"short",day:"numeric",month:"short",year:"numeric"})}${badge(d.count+" actions","gry")}</summary>${list?list.map(a=>row(a)).join(""):`<div class="empty">Loading…</div>`}</details>`};
 return top+`<div class="box" style="overflow:hidden">${AH.tree.map(y=>{const ky="y"+y.year;
  return `<details class="grp y" data-s="ah" data-key="${ky}" ${AH.open.has(ky)?"open":""}><summary>${y.year}${badge(y.count+" actions","gry")}</summary>${y.months.map(m=>{const km="m"+y.year+"-"+m.month;
   return `<details class="grp m" data-s="ah" data-key="${km}" ${AH.open.has(km)?"open":""}><summary>${new Date(y.year,m.month-1,1).toLocaleDateString("en-IN",{month:"long",year:"numeric"})}${badge(m.count+" actions","gry")}</summary>${m.days.map(dayHtml).join("")}</details>`}).join("")}</details>`}).join("")||`<div class="empty">No activity.</div>`}</div>`},

users(){const c=S.clinic;const themes=[["teal","Teal","#115E59"],["pink","Pink","#F472B6"],["black","Black","#000000"],["navy","Navy","#011F65"],["plum","Plum","#2B124C"],["dark","Dark","#0F172A"]];
 return head("Users & Settings","Who can use the app, your store details and the app colours.",`<button class="btn primary" data-a="user-add">+ Add User</button>`)+
 `<div class="box"><div class="box-h"><h2>Users</h2></div><div class="scroll"><table><thead><tr><th>Name</th><th>Username</th><th>Role</th><th>Status</th><th>Last login</th><th class="r">Actions</th></tr></thead><tbody>
 ${S.users.map(u=>`<tr><td><span class="row" style="flex-wrap:nowrap">${avatar(u,"",true)}<span>${esc(u.name)}<small>${esc(u.phone)}</small></span></span></td><td>${esc(u.username)}</td><td>${badge(u.role,u.role==="Owner"?"tl":"blu")}</td><td>${u.active?badge("Active","grn"):badge("Inactive","gry")}</td><td>${u.last?fmtD(u.last)+", "+fmtT(u.last):"Never"}</td><td><div class="acts">${u.id===S.session?`<span style="color:var(--muted);font-size:13px">This is you</span>`:`<button class="btn sm" data-a="user-edit" data-id="${u.id}">Edit</button><button class="btn sm" data-a="user-reset" data-id="${u.id}">Reset Password</button>${u.active?`<button class="btn danger sm" data-a="user-toggle" data-id="${u.id}">Deactivate</button>`:`<button class="btn sm" data-a="user-toggle" data-id="${u.id}">Activate</button>`}`}</div></td></tr>`).join("")}
 </tbody></table></div><div class="note" style="margin:0 20px 20px">Nobody can sign up on their own. Only the Owner adds users. A new user gets a temporary password and sets their own at first login. Deactivated users cannot log in, but their history stays.</div></div>
 <div class="grid2"><form class="box pad" data-form="clinic"><div><h2 style="font-size:17px">Store details</h2><small style="color:var(--muted)">Each store has its own name, address, phone, licence number, GSTIN and footer line, printed on its bills (only what is filled in). Each store also has its own bill numbers, starting at 1001.</small></div>
  <div class="fgrid c2"><label class="f"><span>Owner name</span><input class="in" id="c-doctor" value="${esc(c.doctor)}"></label><label class="f"><span>Bill paper size</span><select class="in" id="c-paper">${Object.keys(PAPERS).map(k=>`<option ${defaultPaper()===k?"selected":""}>${k}</option>`).join("")}</select></label></div>
  <p class="hint">The bill fits the paper size when printed. You can also change it on the bill before printing.</p>
  ${storeCards()}
  <div class="form-foot"><button class="btn primary" type="submit">Save store details</button></div></form>
 <div class="box pad"><div><h2 style="font-size:17px">App colours</h2><small style="color:var(--muted)">Changes the look for everyone. Alert colours stay the same.</small></div>
  <div class="swatches" data-k="sw">${themes.map(([k,l,h])=>`<button class="sw ${S.theme===k?"on":""}" data-a="theme" data-t="${k}" aria-pressed="${S.theme===k}"><i style="background:${h}"></i>${l}${S.theme===k?" ✓":""}</button>`).join("")}</div>
  <form class="f" data-form="alerts" style="border-top:1px solid var(--line2);padding-top:14px"><span>Expiry alert: how many days before expiry?</span><div class="row"><input class="in num" id="set-exp" type="number" min="1" max="365" value="${expDays()}" style="width:110px"><span style="color:var(--muted)">days</span><button class="btn" type="submit">Save</button></div><small>Low stock limit is set for each medicine in Medicines \u2192 Add / Edit. There is no limit on how many users you can add.</small></form></div></div>
 <form class="box pad" data-form="purge" style="display:grid;gap:14px;border-color:#FECACA"><div><h2 style="font-size:17px">Delete history</h2><small style="color:var(--muted)">Only the Owner can do this. Deleted history cannot be brought back. Current stock and pending orders are not touched.</small></div>
  <div class="fgrid"><label class="f"><span>What to delete</span><select class="in" id="pg-what"><option value="bills">Bills History</option><option value="activity">Activity Log</option><option value="purchases">Dealer purchases &amp; payments</option><option value="all">Everything above</option></select></label>
  <label class="f"><span>Which period</span><select class="in" id="pg-when"><option value="3">Older than 3 months</option><option value="6">Older than 6 months</option><option value="12">Older than 1 year</option><option value="range">Between two dates</option><option value="ever">All history</option></select></label>
  <label class="f"><span>From date</span><input class="in" id="pg-from" type="date"></label><label class="f"><span>To date</span><input class="in" id="pg-to" type="date"></label></div>
  <p class="hint">From date and To date are used only for "Between two dates".</p>
  <div class="form-foot"><button class="btn danger" type="submit">Delete history…</button></div></form>`},

profile(){const u=me();return head("My Profile","Your own details, photo and password.")+
 `<div class="grid2"><form class="box pad" data-form="profile"><div class="row"><span style="position:relative">${avatar(u,"lg",true)}</span><div style="display:grid;gap:6px"><b style="font-size:20px">${esc(u.name)}</b><span class="row">${badge(u.role,u.role==="Owner"?"tl":"blu")}<span style="color:var(--muted);font-size:13px">Username: ${esc(u.username)}</span></span>
  <span class="row"><label class="btn sm" for="p-photo" style="cursor:pointer">Change photo</label><input type="file" id="p-photo" accept="image/*" hidden>${u.photo?`<button class="btn grey sm" type="button" data-a="photo-rm">Remove</button>`:""}</span></div></div>
  <div class="fgrid"><label class="f"><span>Full name</span><input class="in" id="p-name" value="${esc(u.name)}"></label><label class="f"><span>Phone</span><input class="in" id="p-phone" value="${esc(u.phone)}" required></label></div>
  <label class="f"><span>Email (required)</span><input class="in" id="p-email" type="email" value="${esc(u.email)}" placeholder="name@example.com"></label>
  <label class="f"><span>Current password</span>${pwBox('id="p-curpw" autocomplete="current-password"')}<small>Only needed when you change your email.</small></label>
  <small style="color:var(--muted)">${u.role==="Owner"?"You have full access to the app.":"Your role and username can only be changed by the Owner."} Your phone is used to send the password reset code.</small>
  <div class="row" style="justify-content:flex-end"><button class="btn primary" type="submit">Save changes</button></div></form>
 <form class="box pad" data-form="password"><div><h2 style="font-size:17px">Change password</h2><small style="color:var(--muted)">At least 8 characters, with one number and one symbol like @ or _. Do not share it.</small></div>
  <label class="f"><span>Current password</span>${pwBox('id="pw-cur" autocomplete="current-password"')}</label>
  <label class="f"><span>New password</span>${pwBox('id="pw-new" autocomplete="new-password"')}</label>
  <label class="f"><span>Confirm new password</span>${pwBox('id="pw-new2" autocomplete="new-password"')}</label>
  <div class="err" id="pw-err" hidden></div><div class="row" style="justify-content:flex-end"><button class="btn" type="submit">Update password</button></div></form></div>
 <div class="box pad" style="grid-template-columns:1fr auto;align-items:center"><div><b>Log out</b><div style="color:var(--muted);font-size:13px">Always log out when you leave the store computer.</div></div><button class="btn danger" data-a="logout">Log out</button></div>`}
};

/* ---------- combobox ---------- */
function combo(key,label,forBill){const st=UI.combo[key]||(UI.combo[key]={q:"",id:"",open:false});const sel=sysPick(key);
 const opts=st.open?S.medicines.filter(m=>m.active&&(sel==="All"||sysOf(m)===sel)&&medMatch(m,st.q)).slice(0,8):[];
 return `<div class="f grow combo" style="min-width:180px"><span>${label}</span><input class="in" id="${key}-med" data-combo="${key}" autocomplete="off" role="combobox" aria-expanded="${st.open}" value="${esc(st.q)}" placeholder="Type a medicine name…">
 ${st.open?`<div class="combo-list" role="listbox">${opts.map(m=>{const s=stockOf(m.id);const nb=usable(m.id)[0];const off=forBill&&s===0;
  return `<button class="opt ${off?"off":""}" data-pick="${key}" data-id="${m.id}" ${off?"disabled":""} role="option"><span><b>${esc(m.name)}, ${esc(m.company)} ${sysTag(sysOf(m))}</b><small>${esc(typeLabel(m))}${nb?` · Batch ${esc(nb.batch)} · Exp ${fmtM(nb.exp)}`:""} · ${rs(m.price)}</small></span>${s?badge("In stock: "+s,s<m.low?"amb":"grn"):badge("Out of stock","red")}</button>`}).join("")||`<div class="empty">No medicine found.</div>`}
  <button class="opt opt-add" data-a="med-add" data-from="${key}">${st.q.trim()?`+ Add new medicine &ldquo;${esc(st.q.trim())}&rdquo;`:"+ Add new medicine"}</button></div>`:""}</div>`}

/* ---------- modals ---------- */
function modalView(){const M=UI.modal;const w=(title,sub,body,foot,wide)=>`<div class="modal-wrap${UI.manim?" enter":""}" data-a="modal-bg"><div class="modal ${wide?"wide":""}" role="dialog" aria-modal="true" aria-label="${esc(title)}"><div class="modal-h"><div><h2>${title}</h2>${sub?`<p>${sub}</p>`:""}</div><button class="x" data-a="close" aria-label="Close">×</button></div>${body}<div class="err" id="m-err" hidden></div><div class="modal-f">${foot}</div></div></div>`;
 const btns=(ok,danger)=>`<button class="btn grey lg" data-a="close">Cancel</button><button class="btn ${danger?"danger":"primary"} lg" data-a="m-ok">${ok}</button>`;
 if(M.t==="confirm")return w(M.title,M.sub,"",btns(M.ok,M.danger));
 if(M.t==="import"){const R=M.res;
  const body=`<div style="display:grid;gap:12px"><div class="note" style="margin:0"><b>Columns (first row = headings):</b> Medicine name, Company, System, Type, Price, Low stock limit, Dealer, Batch no, Expiry, Qty, Buy price.<br>Only <b>Medicine name, Company and Price</b> are needed. <b>System</b> is Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic (empty means Homeopathic). Fill Batch no, Expiry and Qty to add stock too. Expiry can be like 03/2028 or Mar 2028.</div>
   <div class="row" style="gap:10px;flex-wrap:wrap"><label class="btn primary" style="cursor:pointer">Choose file (.xlsx or .csv)<input type="file" id="imp-file" accept=".csv,.xlsx" hidden></label><button class="btn" data-a="import-sample">Download sample file</button></div>
   ${R?`<div><b>${esc(M.file)}</b><div class="row" style="gap:8px;flex-wrap:wrap;margin-top:8px"><span class="badge b-grn">${pl(R.newMeds,"new medicine")}</span><span class="badge b-blu">${R.batches} ${R.batches===1?"batch":"batches"} of stock</span>${R.existing?`<span class="badge b-gry">${R.existing} already in list</span>`:""}${R.newDealers.length?`<span class="badge b-gry">${pl(R.newDealers.length,"new dealer")}</span>`:""}${R.errs.length?`<span class="badge b-red">${pl(R.errs.length,"row")} with a problem</span>`:""}</div></div>
   ${R.errs.length?`<div class="box" style="max-height:170px;overflow:auto;padding:10px 12px;font-size:13px"><b>These rows will be skipped:</b>${R.errs.slice(0,50).map(e=>`<div style="margin-top:4px">Row ${e.row}: ${esc(e.msg)}</div>`).join("")}${R.errs.length>50?`<div style="margin-top:4px">…and ${R.errs.length-50} more</div>`:""}</div>`:""}`:`<small style="color:var(--muted)">Nothing is added until you press Import. Medicines already in the list are not changed; only their new stock is added.</small>`}</div>`;
  return w("Import medicines and stock","Add many medicines at once from an Excel or CSV file.",body,R&&R.importable?btns("Import "+pl(R.importable,"row")):`<button class="btn grey lg" data-a="close">Close</button>`,true)}
 if(M.t==="med"){const m=M.id?med(M.id):{name:M.name||"",company:"",dealerId:"",system:M.system||"",type:"Tablet",typeOther:"",price:"",low:""};return w(M.id?"Edit medicine":"Add new medicine",M.id?"Changes are saved in the Activity Log.":"Save once. It will appear in the New Bill and Stock In lists.",
  `<label class="f"><span>Medicine name</span><input class="in" id="m-name" value="${esc(m.name)}" placeholder="e.g. Paracetamol 500mg"></label>
  <div class="fgrid c2"><label class="f"><span>Company name</span><input class="in" id="m-company" value="${esc(m.company)}" placeholder="Manufacturer"></label><label class="f"><span>System</span><select class="in" id="m-system"><option value="">Select system</option>${SYSTEMS.map(s=>`<option ${m.system===s?"selected":""}>${s}</option>`).join("")}</select></label>
  <label class="f"><span>Type</span><select class="in" id="m-type">${MED_TYPES.map(t=>`<option ${m.type===t?"selected":""}>${t}</option>`).join("")}</select></label><label class="f"><span>Price per unit (₹)</span><input class="in num" id="m-price" type="number" min="0" step="0.01" value="${m.price}"></label>
  <label class="f full" id="m-other-wrap" ${m.type==="Other"?"":"hidden"}><span>Specify type</span><input class="in" id="m-typeother" maxlength="30" value="${esc(m.typeOther||"")}" placeholder="e.g. Ointment, Powder (up to 30 characters)"></label>
  <label class="f"><span>Low stock limit</span><input class="in num" id="m-low" type="number" min="0" value="${m.low}" placeholder="e.g. 50"></label><label class="f"><span>Firm / Dealer</span><select class="in" id="m-dealer"><option value="">Select dealer</option>${S.dealers.map(d=>`<option value="${d.id}" ${m.dealerId===d.id?"selected":""}>${esc(d.name)}</option>`).join("")}</select></label></div>
  <p class="hint">You get a "Low stock" alert when stock goes below the low stock limit.</p>`,btns(M.id?"Save changes":"Save medicine"))}
 if(M.t==="batches"){const m=med(M.id);const bs=S.batches.filter(b=>b.medId===m.id).sort((a,b)=>a.exp.localeCompare(b.exp));
  return w(esc(m.name)+" · Batches",`${esc(m.company)} · ${esc(typeLabel(m))} · Usable stock: ${stockOf(m.id)}. Batches are sold in order of expiry, earliest first.`,
  `<div class="scroll" style="border:1px solid var(--line);border-radius:8px"><table><thead><tr><th>Batch</th><th>Mfg</th><th>Expiry</th><th class="r">Qty left</th><th>Dealer</th><th>Status</th><th class="r"></th></tr></thead><tbody>${bs.map(b=>{const d=(new Date(b.exp)-today0())/DAY;const s=b.removed&&b.qty<=0?badge("Removed","gry"):b.qty<=0?badge("Finished","gry"):d<0?badge("Expired","red"):d<=expDays()?badge("Near expiry","amb"):badge("In stock","grn");return `<tr class="${d<=expDays()&&b.qty>0?"warn":""}"><td><b style="font-weight:500">${esc(b.batch)}</b></td><td>${fmtM(b.mfg)}</td><td>${fmtM(b.exp)}</td><td class="r num">${b.qty}</td><td>${esc(dealer(b.dealerId)?.name||"—")}</td><td>${s}</td><td class="r">${isDoc()&&d<0&&b.qty>0?`<button class="btn danger sm" data-a="batch-rm" data-id="${b.id}">Remove</button>`:""}</td></tr>`}).join("")||`<tr><td colspan="7" class="empty">No batches yet. Add stock from Stock In.</td></tr>`}</tbody></table></div>`,`<button class="btn grey lg" data-a="close">Close</button>`,true)}
 if(M.t==="cancel"){const b=S.bills.find(x=>x.id===M.id);const D=isDoc();return w(D?`Cancel ${billRef(b)}?`:`Request to cancel ${billRef(b)}`,D?"The bill is marked Cancelled and the medicines go back into stock. This is saved in the Activity Log.":"The Owner will approve or reject your request. Stock comes back only after approval.",
  `<label class="f"><span>Reason</span><select class="in" id="m-reason"><option>Wrong medicine given</option><option>Wrong quantity</option><option>Patient returned medicine</option><option>Duplicate bill</option><option>Other</option></select></label><label class="f"><span>Note (optional)</span><textarea class="in" id="m-note" placeholder="Add details for the record…"></textarea></label>`,
  `<button class="btn grey lg" data-a="close">Go back</button><button class="btn danger lg" data-a="m-ok">${D?"Cancel bill":"Send request"}</button>`)}
 if(M.t==="dealer")return w("Add new dealer","Save once. The dealer appears in Stock In and Add Medicine.",`<label class="f"><span>Firm / Dealer name</span><input class="in" id="m-dname" placeholder="e.g. Sharma Medical Agency"></label><div class="fgrid c2"><label class="f"><span>Contact person</span><input class="in" id="m-dcontact"></label><label class="f"><span>Phone</span><input class="in" id="m-dphone" inputmode="tel"></label></div>`,btns("Save dealer"));
 if(M.t==="pay"){const p=S.purchases.find(x=>x.id===M.id);const amt=p.items.reduce((s,i)=>s+i.qty*i.buy,0);const due=Math.max(0,amt-p.paid);
  return w("Record payment · "+esc(p.billNo),`${esc(dealer(p.dealerId).name)} · Bill ${rs0(amt)} · Already paid ${rs0(p.paid)}`,`<div class="note row" style="justify-content:space-between;background:var(--red-bg);color:var(--red)"><b>Amount due</b><b style="font-size:20px">${rs0(due)}</b></div>
  <div class="fgrid c2"><label class="f"><span>Amount paid now (₹)</span><input class="in num" id="m-amt" type="number" min="1" value="${due.toFixed(0)}"></label><label class="f"><span>Payment date</span><input class="in" id="m-pdate" type="date" value="${daysFromNow(0)}"></label><label class="f"><span>Paid by</span><select class="in" id="m-mode"><option>UPI</option><option>Cash</option><option>Cheque</option><option>Bank transfer</option></select></label><label class="f"><span>Reference (optional)</span><input class="in" id="m-ref"></label></div><p class="hint">If you pay less than the due amount, the bill stays "Part paid".</p>`,btns("Save payment"))}
 if(M.t==="order-view"){const p=S.purchases.find(x=>x.id===M.id);return w(esc(p.billNo)+" · "+esc(dealer(p.dealerId).name),`${p.status==="pending"?"Ordered":"Received"} on ${fmtD(p.date)}${p.expected?` · Expected ${fmtD(p.expected)}`:""}`,`<div class="scroll" style="border:1px solid var(--line);border-radius:8px"><table><thead><tr><th>Medicine</th><th>Batch</th><th class="r">Qty</th>${buyVisible()?`<th class="r">Buy price</th><th class="r">Amount</th>`:""}</tr></thead><tbody>${p.items.map(i=>`<tr><td>${esc(med(i.medId).name)}<small>${esc(med(i.medId).company)}</small></td><td>${esc(i.batch||"—")}</td><td class="r num">${i.qty}</td>${buyVisible()?`<td class="r num">${i.buy.toFixed(2)}</td><td class="r num">${(i.qty*i.buy).toFixed(2)}</td>`:""}</tr>`).join("")}</tbody></table></div>`,`<button class="btn grey lg" data-a="close">Close</button>`,true)}
 if(M.t==="recv"){const p=S.purchases.find(x=>x.id===M.id);return w("Mark order received · "+esc(p.billNo),"Enter the batch no. and expiry printed on each medicine. They go into stock when you save.",`<div style="display:grid;gap:12px"><label class="f" style="max-width:220px"><span>Dealer bill date</span><input class="in" id="r-date" type="date" value="${daysFromNow(0)}" max="${daysFromNow(0)}"><small>The date printed on the dealer's bill.</small></label>${p.items.map((i,k)=>`<div class="fgrid" style="border-bottom:1px solid var(--line2);padding-bottom:12px"><div class="f"><span>${esc(med(i.medId).name)}, ${esc(med(i.medId).company)}</span><small>Qty ${i.qty}${buyVisible()?` · ₹${i.buy.toFixed(2)} each`:""}</small></div><label class="f"><span>Batch no.</span><input class="in" id="r-batch-${k}" placeholder="e.g. AMX2511"></label><label class="f"><span>Expiry month</span><input class="in" id="r-exp-${k}" type="month"></label></div>`).join("")}</div>`,btns("Add to stock"),true)}
 if(M.t==="user"){const u=M.id?S.users.find(x=>x.id===M.id):{name:"",phone:"",email:"",username:"",role:"Receptionist"};return w(M.id?"Edit user":"Add new user",M.id?"Change details or role.":"They log in with this username and a temporary password, then set their own.",
  `<div class="fgrid c2"><label class="f"><span>Full name</span><input class="in" id="m-uname" value="${esc(u.name)}" placeholder="e.g. Staff Member"></label><label class="f"><span>Phone (required)</span><input class="in" id="m-uphone" value="${esc(u.phone)}" inputmode="tel" placeholder="10-digit number"></label>
  <label class="f"><span>Email (required)</span><input class="in" id="m-uemail" type="email" value="${esc(u.email||"")}" placeholder="name@example.com"></label><label class="f"><span>Username</span><input class="in" id="m-uuser" value="${esc(u.username)}" placeholder="no spaces, e.g. staff1" ${M.id?"disabled":""}></label><label class="f"><span>Role</span><select class="in" id="m-urole"><option ${u.role==="Receptionist"?"selected":""}>Receptionist</option><option ${u.role==="Owner"?"selected":""}>Owner</option></select></label>${M.id?"":`<label class="f"><span>Temporary password</span><input class="in" id="m-upass" type="text" placeholder="At least 8 characters"></label>`}</div>
  ${M.id?"":`<p class="hint">Tell them the temporary password once. They must change it at first login.</p>`}
  <div class="note"><b>Receptionist</b> can make bills, add stock and medicines and see alerts. Cannot edit or delete bills, change prices, see sales totals or manage users. <b>Owner</b> has full access.</div>`,btns(M.id?"Save changes":"Create user"))}
 if(M.t==="reset-pw"){const u=S.users.find(x=>x.id===M.id);return w("Reset password for "+esc(u.name),"They will log in with this temporary password and must set a new one.",`<label class="f"><span>Temporary password</span><input class="in" id="m-tmp" type="text" placeholder="8+ characters, a number, a symbol"></label>`,btns("Reset password"))}
 return "";
}
const openModal=m=>{UI.modal=m;render();setTimeout(()=>{const el=document.querySelector(".modal input:not([disabled]),.modal select,.modal textarea,.modal .btn.primary,.modal .btn.danger");if(el)el.focus()},0)};
const mErr=t=>{const e=$("#m-err");if(e){e.textContent=t;e.hidden=false}};
const val=id=>{const e=document.getElementById(id);return e?e.value.trim():""};
const okEmail=e=>/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(e||"");
const okPhone=p=>{const d=p.replace(/\D/g,"");return /^[\d\s+\-]+$/.test(p)&&(d.length===10||(d.length===12&&d.startsWith("91")))};
const pwErr=a=>a.length<8?"Use at least 8 characters.":!/\d/.test(a)?"Add at least one number.":!/[^A-Za-z0-9]/.test(a)?"Add at least one symbol like @ or _.":"";

/* ---------- import from Excel / CSV ---------- */
const MED_TYPES=["Tablet","Capsule","Syrup","Injection","Sachet","Gel","Drops","Other"];
// The server reads the Excel / CSV file (nothing is saved by the preview). Rules: see inventory/importer.py.
function readImportFile(f){
 if(f.size>3e6){toast("This file is too big. Keep it under 3 MB.",true);return}
 const M=UI.modal;if(!M||M.t!=="import")return;M.file=f.name;M.fileObj=f;M.res=null;M.busy=true;render();
 const fd=new FormData();fd.append("file",f);
 api("POST","/api/import/preview/",fd,true).then(r=>{if(UI.modal!==M)return;M.busy=false;
  if(!r.ok){M.fileObj=null;M.file="";toast(r.data.detail||"Could not read this file.",true)}else M.res=r.data;render()})}
async function runImport(){const M=UI.modal,R=M.res;if(!R||!R.importable||!M.fileObj||M.busy)return;M.busy=true;
 const fd=new FormData();fd.append("file",M.fileObj);
 const r=await api("POST","/api/import/commit/",fd,true);
 if(!r.ok){M.busy=false;toast(r.data.detail||"The import failed. Nothing was saved.",true);render();return}
 await loadStock();UI.modal=null;render();
 toast(`Imported: ${pl(r.data.newMeds,"new medicine")}, ${r.data.batches} ${r.data.batches===1?"batch":"batches"} of stock`)}
function downloadSample(){const y=new Date().getFullYear(); // expiry years follow today's date, so the sample always imports
 const csv=`Medicine name,Company,System,Type,Price,Low stock limit,Dealer,Batch no,Expiry,Qty,Buy price\r\nArnica Montana 30C,DemoCo,Homeopathic,Drops,95,10,Sharma Pharma,ARN2601,03/${y+3},24,62\r\nAshwagandha Tablets 60,Sample Herbals,Ayurvedic,Tablet,180,10,Sharma Pharma,ASH2601,06/${y+3},12,120\r\nParacetamol 500mg Strip,Demo Pharma Co,Allopathic,Tablet,30,30,Sharma Pharma,PAR2601,09/${y+2},50,18\r\nElectro Homeopathy Red Spagyric 30ml,Demo Electro Labs,Electrohomeopathic,Drops,150,6,Sharma Pharma,ELR2601,12/${y+2},10,95\r\nCalendula Ointment 25g,DemoCo,Homeopathic,Gel,70,8,,,,,\r\n`;
 try{const a=document.createElement("a");a.href=URL.createObjectURL(new Blob([csv],{type:"text/csv"}));a.download="medicines-sample.csv";document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),2000)}catch(e){toast("Download is blocked here.",true)}}

/* ---------- actions ---------- */
async function onOk(){const M=UI.modal;
 if(M.t==="confirm"){M.run();return}
 if(M.t==="import"){runImport();return}
 if(M.t==="med"){const name=val("m-name"),company=val("m-company"),system=val("m-system"),type=val("m-type"),typeOther=val("m-typeother"),price=parseFloat(val("m-price")),low=parseInt(val("m-low"));
  if(!name||!company)return mErr("Enter the medicine name and company.");if(!system)return mErr("Choose the system: Homeopathic, Ayurvedic, Allopathic or Electrohomeopathic.");if(type==="Other"&&!typeOther)return mErr("Specify the type (up to 30 characters).");if(!(price>=0))return mErr("Enter the price per unit.");if(!(low>=0))return mErr("Enter the low stock limit.");
  const body={name,company,system,dealerId:val("m-dealer"),type,typeOther:type==="Other"?typeOther:"",price,low};
  const r=M.id?await api("PATCH","/api/medicines/"+M.id+"/",body):await api("POST","/api/medicines/",body);
  if(!r.ok)return mErr(r.data.detail||"Could not save the medicine.");
  await loadStock();
  if(M.id)toast("Medicine updated");else{toast(`${name} added to the list`);if(M.from&&UI.combo[M.from]){UI.combo[M.from]={q:name+", "+company,id:r.data.medicine.id,open:false}}}
  UI.modal=null;render();return}
 if(M.t==="cancel"){const b=S.bills.find(x=>x.id===M.id);const reason=val("m-reason")+(val("m-note")?": "+val("m-note"):"");const D=isDoc();
  const r=await api("POST","/api/bills/"+b.id+(D?"/cancel/":"/cancel-request/"),{reason});if(!r.ok)return mErr(r.data.detail||"Could not save.");
  applyBill(r.data);toast(D?`${billRef(b)} cancelled. Stock returned.`:"Cancel request sent to the Owner");
  UI.modal=null;render();return}
 if(M.t==="dealer"){const name=val("m-dname");if(!name)return mErr("Enter the dealer name.");if(val("m-dphone")&&!okPhone(val("m-dphone")))return mErr("Enter a 10-digit phone number, or leave phone empty.");
  const r=await api("POST","/api/dealers/",{name,contact:val("m-dcontact"),phone:val("m-dphone")});if(!r.ok)return mErr(r.data.detail||"Could not add the dealer.");
  await loadStock();if(UI.view==="stock-in")UI.stock.dealerId=r.data.dealer.id;UI.modal=null;render();toast("Dealer added");return}
 if(M.t==="pay"){const p=S.purchases.find(x=>x.id===M.id);const a=Math.round(parseFloat(val("m-amt"))*100)/100;if(!(a>0))return mErr("Enter the amount paid.");const due=Math.max(0,p.items.reduce((s,i)=>s+i.qty*i.buy,0)-p.paid);if(a>due+0.001)return mErr(`Only ${rs0(due)} is due on this bill. Enter ${rs0(due)} or less.`);
  const r=await api("POST","/api/purchases/"+p.id+"/payments/",{amount:a,date:val("m-pdate"),mode:val("m-mode"),reference:val("m-ref")});if(!r.ok)return mErr(r.data.detail||"Could not save the payment.");
  mergePurchases([r.data.purchase]);await loadDealersView();UI.modal=null;render();toast("Payment saved");return}
 if(M.t==="recv"){const p=S.purchases.find(x=>x.id===M.id);const rows=p.items.map((i,k)=>({batch:val("r-batch-"+k),exp:val("r-exp-"+k)}));if(rows.some(r=>!r.batch||!r.exp))return mErr("Enter the batch no. and expiry month for every medicine.");if(rows.some(r=>new Date(endOfMonth(r.exp))<today0()))return mErr("One of these expiry months has already passed. Check the dates.");
  const rdate=val("r-date")||daysFromNow(0);if(rdate>daysFromNow(0))return mErr("Bill date cannot be in the future.");
  const r=await api("POST","/api/purchases/"+M.id+"/receive/",{items:rows,date:rdate});if(!r.ok)return mErr(r.data.detail||"Could not save.");
  await loadStock();UI.modal=null;render();toast("Stock added from the order");return}
 if(M.t==="user"){const name=val("m-uname"),phone=val("m-uphone"),email=val("m-uemail"),role=val("m-urole");
  if(!name)return mErr("Enter the full name.");if(phone.replace(/\D/g,"").length<10)return mErr("Enter a 10-digit phone number.");if(!okEmail(email))return mErr("Enter a valid email. The password reset code is sent there.");
  if(M.id){const r=await api("PATCH","/api/users/"+M.id+"/",{name,phone,email,role});if(!r.ok)return mErr(r.data.detail||"Could not save.");await loadUsers();toast("User updated")}
  else{const username=val("m-uuser").toLowerCase(),pw=val("m-upass");if(!/^[a-z0-9._]{3,}$/.test(username))return mErr("Username: at least 3 letters or numbers, no spaces.");if(pw.length<8)return mErr("Temporary password must be at least 8 characters, with a number and a symbol.");
   const r=await api("POST","/api/users/",{name,username,email,phone,role,temp_password:pw});if(!r.ok)return mErr(r.data.detail||"Could not create the user.");await loadUsers();toast(`${name} can now log in as ${username}`)}
  UI.modal=null;render();return}
 if(M.t==="reset-pw"){const u=S.users.find(x=>x.id===M.id);if(val("m-tmp").length<8)return mErr("At least 8 characters.");
  const r=await api("POST","/api/users/"+M.id+"/reset-password/",{temp_password:val("m-tmp")});if(!r.ok)return mErr(r.data.detail||"Could not reset the password.");
  await loadUsers();UI.modal=null;render();toast(`${u.name} must set a new password at next login`);return}
}
function restock(b){for(const it of b.items)for(const a of it.alloc){const bt=a.batchId?S.batches.find(x=>x.id===a.batchId):S.batches.find(x=>x.medId===it.medId&&x.batch===a.batch&&!x.removed);if(bt)bt.qty+=a.qty}}

document.addEventListener("click",async e=>{
 const zi=e.target.closest("img[data-zoom]");if(zi){openLightbox(zi);return}
 if(e.target.closest("#lightbox")){closeLightbox();return}
 const pick=e.target.closest("[data-pick]");if(pick){const k=pick.dataset.pick;const m=med(pick.dataset.id);UI.combo[k]={q:m.name+", "+m.company,id:m.id,open:false};render();const q=document.getElementById(k==="nb"?"nb-qty":"si-batch")||document.getElementById("si-qty");if(q)q.focus();return}
 if(!e.target.closest(".combo")){let ch=false;for(const k in UI.combo)if(UI.combo[k].open){UI.combo[k].open=false;ch=true}if(ch&&!e.target.closest("[data-a],[data-go]")){render();return}}
 const g=e.target.closest("[data-go]");if(g){UI.previewId=null;go(g.dataset.go);return}
 const t=e.target.closest("[data-a]");if(!t)return;const a=t.dataset.a,id=t.dataset.id;
 if(a==="modal-bg"){if(e.target===t){UI.modal=null;render()}return}
 switch(a){
  case "menu":UI.menu=!UI.menu;render();break;
  case "close":UI.modal=null;render();break;
  case "m-ok":onOk();break;
  case "forgot":UI.auth="forgot1";swapScreen(render);break;
  case "to-login":UI.auth="login";swapScreen(render);break;
  case "demo-login":{const a=S.demo&&S.demo[t.dataset.u];if(!a)break;const r=await api("POST","/api/auth/login/",{username:a.username,password:a.password});if(!r.ok){toast(r.data.detail||"Could not log in",true);break}await enterApp(r.data.user);break}
  case "logout":{await api("POST","/api/auth/logout/");clearClient();swapScreen(()=>{render();toast("Logged out")});break}
  case "store":{const k=t.dataset.k,s=t.dataset.s;UI.storeFilter[k]=s;
   if(k==="reports"){RP.sales=null;RP.staleSales=true}else loadOverview().then(()=>{if(UI.view==="dashboard"&&!UI.modal)render()});
   render();break}
  case "sys":{const k=t.dataset.k,s=t.dataset.s;
   if(k==="med"){UI.filters.med.sys=s;UI.page.med=0;render();break}
   if(k==="bills"){UI.filters.bills.sys=s;UI.page.bills=0;reloadBills();render();break}
   UI.sys[k]=s;const c=UI.combo[k]||(UI.combo[k]={q:"",id:"",open:false});c.open=true;
   if(k==="si")keepStockHead();if(k==="nb"){const B=UI.bill;B.patient=val("nb-patient");B.phone=val("nb-phone");B.age=val("nb-age");B.address=val("nb-addr")}
   rerenderKeep(k+"-med");break}
  case "pg":UI.page[t.dataset.k]=(UI.page[t.dataset.k]||0)+Number(t.dataset.d);render();break;
  case "preview":pushHist();UI.previewId=id;UI.group=t.dataset.group&&UI.lastSaved&&UI.lastSaved.length>1?UI.lastSaved.slice():null;UI.view="preview";UI.modal=null;render();window.scrollTo(0,0);break;
  case "back":goBack();break;
  case "bill-add":{const B=UI.bill;B.patient=val("nb-patient");B.phone=val("nb-phone");B.age=val("nb-age");B.address=val("nb-addr");const c=UI.combo.nb||{};const m=med(c.id);const q=Number(val("nb-qty"));
   if(!m){B.err="Pick a medicine from the list first.";render();break}if(!(q>0)){B.err="Enter a quantity of 1 or more.";render();break}if(!Number.isInteger(q)){B.err="Quantity must be a whole number, like 2 or 3.";render();break}
   const already=B.items.filter(i=>i.medId===m.id).reduce((s,i)=>s+i.qty,0);const plan=allocate(m.id,already+q);if(!plan){B.err=`Only ${stockOf(m.id)-already} left in stock for ${m.name}.`;render();break}
   UI.lastSaved=null;B.items=B.items.filter(i=>i.medId!==m.id);B.items.push({medId:m.id,name:m.name,company:m.company,system:sysOf(m),qty:already+q,price:m.price,alloc:plan});B.err="";delete UI.draft["nb-qty"];UI.combo.nb={q:"",id:"",open:false};render();$("#nb-med").focus();break}
  case "bill-rm":UI.bill.items.splice(Number(t.dataset.i),1);render();break;
  case "bill-clear":clearDraft("nb-");UI.sys.nb="All";UI.bill={items:[],patient:"",phone:"",age:"",address:"",err:""};UI.combo.nb={q:"",id:"",open:false};render();break;
  case "bill-view":{const B=UI.bill;if($("#nb-patient")){B.patient=val("nb-patient");B.phone=val("nb-phone");B.age=val("nb-age");B.address=val("nb-addr")}if(!B.items.length)break;
   const items=[];for(const it of B.items){const plan=allocate(it.medId,it.qty);if(!plan){B.err=`Not enough stock for ${it.name} now.`;render();return}items.push({...it,alloc:plan})}
   // one preview page per system, exactly as the bills will be made
   const ts=Date.now();UI.draftBills=cartGroups(items).map(g=>({id:"draft",no:null,ts,system:g.system,store:storeInfo(g.system).name,storePhone:storeInfo(g.system).phone,storeAddress:storeInfo(g.system).address,storeLicence:storeInfo(g.system).licence,storeGstin:storeInfo(g.system).gstin,storeFooter:storeInfo(g.system).footer,patient:B.patient||"—",phone:B.phone,age:B.age,address:B.address,items:g.items,total:g.total,by:me().name,status:"draft",reason:""}));
   pushHist();UI.previewId="draft";UI.group=null;UI.view="preview";render();window.scrollTo(0,0);if(t.dataset.print)setTimeout(printBill,350);break}
  case "bill-save":{const B=UI.bill;/* on the form: use exactly what is typed now (an emptied box stays empty); on the preview the form values are already in B */if($("#nb-patient")){B.patient=val("nb-patient");B.phone=val("nb-phone");B.age=val("nb-age");B.address=val("nb-addr")}if(!B.patient){B.err="Enter the patient's name.";if(UI.view!=="new-bill"){UI.view="new-bill";UI.previewId=null}render();$("#nb-patient").focus();break}
   if(B.age&&!(Number(B.age)>=0&&Number(B.age)<=120)){B.err="Enter age in years (0 to 120), or leave it empty.";if(UI.view!=="new-bill"){UI.view="new-bill";UI.previewId=null}render();$("#nb-age").focus();break}
   if(B.phone&&!okPhone(B.phone)){B.err="Enter a 10-digit phone number, or leave phone empty.";if(UI.view!=="new-bill"){UI.view="new-bill";UI.previewId=null}render();$("#nb-phone").focus();break}
   const backToForm=()=>{if(UI.view!=="new-bill"){UI.view="new-bill";UI.previewId=null}render()};
   for(const it of B.items){const plan=allocate(it.medId,it.qty);if(!plan){B.err=`Not enough stock for ${it.name} now.`;backToForm();return}it.alloc=plan}
   const gs=cartGroups(B.items),fromDraft=t.dataset.from==="draft";
   // A cart with more than one system makes more than one bill: say so, and ask, before anything is saved.
   if(gs.length>1){openModal({t:"confirm",title:`Save ${gs.length} bills?`,sub:esc(splitMsg(gs))+" Each bill gets its own bill number and store name. Stock goes down for all of them together, or for none if anything is wrong.",ok:`Save ${gs.length} bills`,run:()=>{UI.modal=null;render();saveBills(fromDraft)}});break}
   saveBills(fromDraft,t);break}
  case "cancel-ask":openModal({t:"cancel",id});break;
  case "approve":{const b=S.bills.find(x=>x.id===id);const r=await api("POST","/api/bills/"+id+"/cancel/",{});if(!r.ok){toast(r.data.detail||"Could not cancel the bill",true);break}applyBill(r.data);render();toast(`${billRef(b)} cancelled. Stock returned.`);break}
  case "reject":{const b=S.bills.find(x=>x.id===id);const r=await api("POST","/api/bills/"+id+"/keep/",{});if(!r.ok){toast(r.data.detail||"Could not save",true);break}applyBill(r.data);render();toast(`${billRef(b)} kept. It stays paid.`);break}
  case "pdf":toast("In the print window, choose \"Save as PDF\" as the printer.");printBill();break;
  case "print":if(id&&S.bills.some(x=>x.id===id)&&!(UI.view==="preview"&&UI.previewId===id)){pushHist();UI.previewId=id;UI.group=t.dataset.group&&UI.lastSaved&&UI.lastSaved.length>1?UI.lastSaved.slice():null;UI.view="preview";UI.modal=null;render();window.scrollTo(0,0);setTimeout(printBill,350);break}printBill();break;
  case "stock-add":{const T=UI.stock;keepStockHead();const c=UI.combo.si||{};const m=med(c.id);const qty=Number(val("si-qty")),buy=parseFloat(val("si-buy"));
   if(!m){T.err="Pick a medicine from the list.";render();break}
   let batch="",mfg="",exp="";if(T.status==="received"){batch=val("si-batch");const em=val("si-expm"),mm=val("si-mfg");if(!batch||!em){T.err="Enter the batch no. and expiry month.";render();break}exp=endOfMonth(em);mfg=mm?endOfMonth(mm):"";if(new Date(exp)<today0()){T.err="This expiry date has already passed.";render();break}if(mm&&mm>ymd(today0()).slice(0,7)){T.err="Mfg month cannot be in the future.";render();break}if(mm&&mm>em){T.err="Mfg month cannot be after the expiry month.";render();break}}
   if(!(qty>0)||!(buy>=0)){T.err="Enter quantity and buy price.";render();break}if(!Number.isInteger(qty)){T.err="Quantity must be a whole number.";render();break}
   T.items.push({medId:m.id,qty,buy,batch,mfg,exp});T.err="";for(const k of DRAFT)if(k.startsWith("si"))delete UI.draft[k];UI.combo.si={q:"",id:"",open:false};render();break}
  case "stock-rm":keepStockHead();UI.stock.items.splice(Number(t.dataset.i),1);render();break;
  case "stock-clear":clearDraft("si-");UI.sys.si="All";UI.stock={items:[],dealerId:"",billNo:"",date:daysFromNow(0),status:"received",expected:daysFromNow(5),err:""};render();break;
  case "stock-save":{keepStockHead();const T=UI.stock;if(!T.dealerId){T.err="Select the dealer.";render();break}if(!T.billNo){T.err="Enter the dealer's bill no.";render();break}if(T.date>daysFromNow(0)){T.err="Bill date cannot be in the future.";render();break}if(S.purchases.some(p=>p.dealerId===T.dealerId&&p.billNo.trim().toLowerCase()===T.billNo.trim().toLowerCase())){T.err=`Bill no. ${T.billNo} from ${dealer(T.dealerId).name} is already saved. Check Dealers & Purchases.`;render();break}
   t.disabled=true;
   const body={dealerId:T.dealerId,billNo:T.billNo,date:T.date,status:T.status,expected:T.status==="pending"?T.expected:null,items:T.items.map(i=>({medId:i.medId,qty:i.qty,buy:i.buy,batch:i.batch,mfg:i.mfg,exp:i.exp}))};
   const r=await api("POST","/api/purchases/",body);
   if(!r.ok){T.err=r.data.detail||"Could not save.";render();break}
   await loadStock();toast(T.status==="pending"?"Order saved in Pending Orders":"Stock saved. Alerts updated.");
   clearDraft("si-");UI.sys.si="All";UI.stock={items:[],dealerId:"",billNo:"",date:daysFromNow(0),status:"received",expected:daysFromNow(5),err:""};go(T.status==="pending"?"orders":"medicines");break}
  case "new-order":clearDraft("si-");UI.stock={items:[],dealerId:"",billNo:"",date:daysFromNow(0),status:"pending",expected:daysFromNow(5),err:""};go("stock-in");break;
  case "med-add":{const from=t.dataset.from||null;const typed=from&&UI.combo[from]?UI.combo[from].q.trim():"";const sel=from?sysPick(from):((UI.filters.med||{}).sys||"All");openModal({t:"med",from,name:typed,system:sel==="All"?"":sel});break}
case "import-open":openModal({t:"import",res:null,file:""});break;
case "import-sample":downloadSample();break;
  case "med-edit":openModal({t:"med",id});break;
  case "med-del":{const m=med(id);const st=S.batches.filter(b=>b.medId===id).reduce((s,b)=>s+b.qty,0);
   if(st>0){openModal({t:"confirm",title:`Can't delete ${esc(m.name)}`,sub:`It still has ${st} units in stock. Sell or remove the stock first. Its old bills stay in the records either way.`,ok:"OK",run:()=>{UI.modal=null;render()}});break}
   openModal({t:"confirm",title:`Delete ${esc(m.name)}?`,sub:"It is removed from the list. Old bills that used it stay in the records.",ok:"Delete",danger:true,run:async()=>{const r=await api("DELETE","/api/medicines/"+id+"/");if(!r.ok){UI.modal=null;render();toast(r.data.detail||"Could not delete",true);return}await loadStock();UI.modal=null;render();toast("Medicine deleted")}});break}
  case "batches":openModal({t:"batches",id});break;
  case "batch-rm":{const bt=S.batches.find(x=>x.id===id);const m=med(bt.medId);
   openModal({t:"confirm",title:`Remove expired batch ${esc(bt.batch)}?`,sub:`${bt.qty} units of ${esc(m.name)} (expired ${fmtM(bt.exp)}) are taken out of stock. Throw them away or return them to the dealer. This is saved in the Activity Log.`,ok:"Remove from stock",danger:true,
    run:async()=>{const q=bt.qty;const r=await api("POST","/api/batches/"+id+"/remove/");if(!r.ok){toast(r.data.detail||"Could not remove the batch",true);openModal({t:"batches",id:m.id});return}await loadStock();toast(`${q} expired units removed`);openModal({t:"batches",id:m.id})}});break}
  case "order-view":openModal({t:"order-view",id});break;
  case "order-recv":openModal({t:"recv",id});break;
  case "dealer-add":if(UI.view==="stock-in")keepStockHead();openModal({t:"dealer"});break;
  case "pay":openModal({t:"pay",id});break;
  case "bills-q-clear":UI.filters.bills.q="";BH.opened=false;loadBillsHistory();render();break;
  case "rtab":UI.reportTab=t.dataset.t;render();break;
  case "logq-clear":UI.logQ="";AH.opened=false;loadActivity();render();break;
  case "user-add":openModal({t:"user"});break;
  case "user-edit":openModal({t:"user",id});break;
  case "user-reset":openModal({t:"reset-pw",id});break;
  case "user-toggle":{const u=S.users.find(x=>x.id===id);if(u.active){openModal({t:"confirm",title:`Deactivate ${esc(u.name)}?`,sub:"They will not be able to log in. Their bills and activity stay in the records. You can activate them again later.",ok:"Deactivate",danger:true,run:async()=>{const r=await api("POST","/api/users/"+id+"/set-active/",{active:false});if(!r.ok){UI.modal=null;render();toast(r.data.detail||"Could not deactivate",true);return}await loadUsers();UI.modal=null;render();toast(`${u.name} deactivated`)}})}else{const r=await api("POST","/api/users/"+id+"/set-active/",{active:true});if(r.ok){await loadUsers();render();toast(`${u.name} can log in again`)}else toast(r.data.detail||"Could not activate",true)}break}
  case "theme":{const r=await api("PATCH","/api/store/",{theme:t.dataset.t});if(!r.ok){toast(r.data.detail||"Could not change the colours",true);break}applyStore(r.data);render();toast("Colours changed for everyone");break}
  case "photo-rm":{const r=await api("DELETE","/api/auth/me/photo/");if(r.ok){setMe(r.data.user);render()}else toast(r.data.detail||"Could not remove the photo",true);break}
 }
});
function keepStockHead(){const T=UI.stock;if(!$("#si-dealer"))return;T.dealerId=val("si-dealer");T.billNo=val("si-bill");T.date=val("si-date")||T.date;if($("#si-exp-by"))T.expected=val("si-exp-by")}

const DRAFT=["nb-qty","si-batch","si-mfg","si-expm","si-qty","si-buy"];
document.addEventListener("input",e=>{const el=e.target;
 if(draftable(el)){UI.draft[el.id]=el.value;saveDraft()}
 if(el.id==="nb-patient"){UI.bill.patient=el.value;return}if(el.id==="nb-phone"){UI.bill.phone=el.value;return}if(el.id==="nb-age"){UI.bill.age=el.value;return}if(el.id==="nb-addr"){UI.bill.address=el.value;return}
 if(DRAFT.includes(el.id)){UI.draft[el.id]=el.value;return}
 if(el.id==="si-bill"){UI.stock.billNo=el.value;return}
 if(el.dataset.combo){const k=el.dataset.combo;UI.combo[k]={q:el.value,id:"",open:true};if(k==="si")keepStockHead();rerenderKeep(el.id);return}
 if(el.dataset.f){const [k,f]=el.dataset.f.split(".");UI.filters[k][f]=el.value;UI.page[k==="med"?"med":k]=0;if(k==="bills")reloadBills();if(k==="dl")reloadDealers();if(k==="log")reloadActivity();if(el.tagName==="INPUT")rerenderKeep(el.id);else render();return}
 if(el.dataset.aInput==="logq"){UI.logQ=el.value;UI.page.logq=0;reloadActivity();rerenderKeep(el.id);return}
 if(el.id&&el.id.startsWith("otp")&&el.value){const n=document.getElementById("otp"+(Number(el.id.slice(3))+1));if(n)n.focus()}
});
document.addEventListener("mousedown",e=>{const el=e.target;if(el.dataset&&el.dataset.combo){const k=el.dataset.combo;const st=UI.combo[k]||(UI.combo[k]={q:"",id:"",open:false});if(!st.open){e.preventDefault();st.open=true;if(k==="si")keepStockHead();rerenderKeep(el.id)}}});
// Opening a year, month or date in Bills History: remember it, and load the bills of a date the first time it is opened.
document.addEventListener("toggle",e=>{const d=e.target;if(!d||!d.dataset||!d.dataset.key)return;const k=d.dataset.key;
 const act=d.dataset.s==="ah",T=act?AH:BH;
 if(d.open)T.open.add(k);else T.open.delete(k);
 if(d.open&&d.dataset.day&&!T.days[d.dataset.day])(act?loadActDay:loadBillDay)(d.dataset.day).then(()=>{if(UI.view===(act?"activity":"bills"))render()})},true);
document.addEventListener("change",e=>{const el=e.target;
 if(el.id==="m-type"){const w=document.getElementById("m-other-wrap");if(w){w.hidden=el.value!=="Other";if(!w.hidden)document.getElementById("m-typeother").focus()}return}
 if(draftable(el)){UI.draft[el.id]=el.value;saveDraft()}
 if(el.id==="imp-file"){if(el.files[0])readImportFile(el.files[0]);return}
 if(el.id==="pv-paper"){UI.paperOverride=el.value;setPaperCss();render();toast("Bill paper: "+el.value);return}
 if(el.id==="si-status"){keepStockHead();UI.stock.status=el.value;UI.stock.items=[];render();return}
 if(el.id==="si-dealer"){keepStockHead();return}
 if(el.id==="p-photo"&&el.files[0]){const f=el.files[0];if(f.size>1.5e6){toast("Pick a photo smaller than 1.5 MB",true);return}const fd=new FormData();fd.append("photo",f);
  api("POST","/api/auth/me/photo/",fd,true).then(r=>{if(r.ok){setMe(r.data.user);render();toast("Photo updated")}else toast(r.data.detail||"Could not upload the photo",true)});el.value="";return}
 if(el.id==="rp-from"||el.id==="rp-to"){const a=el.id==="rp-from"?el.value:RP.from,b=el.id==="rp-to"?el.value:RP.to;if(!a||!b||a>b){toast("Pick a From date that is not after the To date",true);return}RP.from=a;RP.to=b;RP.staleSales=true;render();return}
 if(el.dataset.f&&el.tagName==="SELECT"){const [k,f]=el.dataset.f.split(".");UI.filters[k][f]=el.value;UI.page[k]=0;if(k==="bills")reloadBills();if(k==="dl")reloadDealers();if(k==="log")reloadActivity();render()}
});
document.addEventListener("keydown",e=>{
 if(LB.el){if(e.key==="Escape")closeLightbox();else if(e.key==="Tab"){e.preventDefault();LB.el.querySelector("button").focus()}return}// the lightbox is on top: Esc must not also close a modal below it
 if(e.key==="Enter"&&e.target.matches&&e.target.matches("img[data-zoom]")){e.preventDefault();openLightbox(e.target);return}
 if(e.key==="ArrowDown"&&e.target.dataset&&e.target.dataset.combo){const k=e.target.dataset.combo;const st=UI.combo[k]||(UI.combo[k]={q:"",id:"",open:false});if(!st.open){e.preventDefault();st.open=true;rerenderKeep(e.target.id);return}}
 if(e.key==="Escape"){if(UI.modal){UI.modal=null;render()}else{let ch=false;for(const k in UI.combo)if(UI.combo[k].open){UI.combo[k].open=false;ch=true}if(ch)render()}}
 if(e.key==="Enter"&&e.target.dataset&&e.target.dataset.combo){const first=document.querySelector(".combo-list .opt:not(.off):not(.opt-add)");if(first){e.preventDefault();first.click()}}
 if(e.key==="Enter"&&e.target.closest&&e.target.closest(".card.click")){e.target.closest(".card.click").click()}});
function rerenderKeep(id){const el=document.getElementById(id);const pos=el?el.selectionStart:null;const keep={};if(UI.view==="new-bill"){keep.p=val("nb-patient");keep.ph=val("nb-phone");keep.q=val("nb-qty")}if(UI.view==="stock-in"){["si-batch","si-mfg","si-expm","si-qty","si-buy"].forEach(k=>keep[k]=val(k))}
 render();if(UI.view==="new-bill"){if(keep.p!==undefined){$("#nb-patient").value=keep.p;$("#nb-phone").value=keep.ph;if(keep.q)$("#nb-qty").value=keep.q}}if(UI.view==="stock-in"){for(const k in keep){const x=document.getElementById(k);if(x)x.value=keep[k]}}
 const n=document.getElementById(id);if(n){n.focus();try{if(pos!=null)n.setSelectionRange(pos,pos)}catch(_){}}}

document.addEventListener("submit",async e=>{e.preventDefault();const f=e.target.dataset.form;
 const show=(id,t)=>{const x=document.getElementById(id);x.textContent=t;x.hidden=false};
 if(f==="login"){const un=val("lg-user").toLowerCase(),pw=val("lg-pass");
  if(!un||!pw)return show("lg-err","Enter your username and password.");
  const btn=e.target.querySelector("[type=submit]");btn.disabled=true;const r=await api("POST","/api/auth/login/",{username:un,password:pw});btn.disabled=false;
  if(!r.ok)return show("lg-err",r.data.detail||"Could not log in.");
  await enterApp(r.data.user);return}
 if(f==="first"){const a=val("fl-new"),b=val("fl-new2");if(pwErr(a))return show("fl-err",pwErr(a));if(a!==b)return show("fl-err","The two passwords don't match.");
  const r=await api("POST","/api/auth/set-password/",{new_password:a});if(!r.ok)return show("fl-err",r.data.detail||"Could not save the password.");
  UI.auth="login";await enterApp(r.data.user);return}
 if(f==="forgot1"){const un=val("fp-user").toLowerCase();if(!un)return show("fp-err","Enter your username.");
  const r=await api("POST","/api/auth/forgot/request/",{username:un});if(!r.ok)return show("fp-err",r.data.detail||"Could not send the code.");
  UI.forgot={user:un,step:2};UI.auth="forgot2";render();toast("If this username is registered, the code is on its way");return}
 if(f==="forgot2"){const code=[0,1,2,3,4,5].map(i=>val("otp"+i)).join("");if(code.length!==6)return show("fp2-err","Enter the 6-digit code.");const a=val("fp-new"),b=val("fp-new2");if(pwErr(a))return show("fp2-err",pwErr(a));if(a!==b)return show("fp2-err","The two passwords don't match.");
  const r=await api("POST","/api/auth/forgot/verify/",{username:UI.forgot.user,code,new_password:a});if(!r.ok)return show("fp2-err",r.data.detail||"Could not reset the password.");
  UI.auth="login";render();toast("Password changed. Log in with your new password.");return}
 if(f==="purge"){if(!isDoc()){toast("Only the Owner can delete history",true);return}
  const what=val("pg-what"),when=val("pg-when");const body={what,when};
  if(when==="range"){const a=val("pg-from"),b=val("pg-to");if(!a||!b){toast("Pick both From and To dates",true);return}if(a>b){toast("From date must be before To date",true);return}body.start=a;body.end=b}
  const pr=await api("POST","/api/history/preview/",body);if(!pr.ok){toast(pr.data.detail||"Could not check the history",true);return}
  const P=pr.data;if(!P.summary){toast("Nothing to delete for "+P.label+(P.keptNote?". "+P.keptNote:""),true);return}
  openModal({t:"confirm",title:"Delete "+P.summary+"?",sub:`History ${esc(P.label)} will be deleted forever. It cannot be brought back. Current stock and pending orders stay as they are.${P.keptNote?" "+esc(P.keptNote)+" They stay in Dealers &amp; Purchases until they are paid.":""}`,ok:"Yes, delete forever",danger:true,run:async()=>{
   const r=await api("POST","/api/history/delete/",{...body,confirm:true});UI.modal=null;
   if(!r.ok){render();toast(r.data.detail||"Could not delete",true);return}
   S.bills=[];S.purchases=S.purchases.filter(p=>p.status==="pending");BH.days={};BH.stale=true;BH.opened=false;DL.stale=true;AH.stale=true;AH.opened=false;await loadOverview();render();toast("History deleted"+(r.data.keptNote?". "+r.data.keptNote:""))}});return}
 if(f==="alerts"){const n=parseInt(val("set-exp"));if(!(n>=1&&n<=365)){toast("Enter days between 1 and 365",true);return}
  const r=await api("PATCH","/api/store/",{settings:{expiryDays:n}});if(!r.ok){toast(r.data.detail||"Could not save",true);return}
  applyStore(r.data);clearDraft("set-");render();toast(`Expiry alert: ${n} days before`);return}
 if(f==="clinic"){const stores=SYSTEMS.map(s=>{const k=s.toLowerCase();return{system:s,name:val("c-name-"+k),phone:val("c-phone-"+k),address:val("c-addr-"+k),licence:val("c-lic-"+k),gstin:val("c-gst-"+k),footer:val("c-foot-"+k)}});const m=stores[0];
  /* the first store is the main one: it goes in "clinic" with the owner's name; the other stores go in "stores" */
  const r=await api("PATCH","/api/store/",{clinic:{name:m.name,doctor:val("c-doctor"),phone:m.phone,address:m.address,licence:m.licence,gstin:m.gstin,footer:m.footer},stores:stores.slice(1),settings:{billPaper:val("c-paper")||defaultPaper()}});
  if(!r.ok){toast(r.data.detail||"Could not save",true);return}
  applyStore(r.data);clearDraft("c-");render();toast("Store details saved");return}
 if(f==="profile"){const ph=val("p-phone");if(!okEmail(val("p-email"))){toast("Enter a valid email. The password reset code is sent there.",true);return}if(ph.replace(/\D/g,"").length<10){toast("Enter a 10-digit phone number",true);return}
  if(val("p-email").trim().toLowerCase()!==me().email.toLowerCase()&&!val("p-curpw")){toast("Enter your current password to change your email.",true);return}
  const r=await api("PATCH","/api/auth/me/",{name:val("p-name"),phone:ph,email:val("p-email"),current_password:val("p-curpw")});if(!r.ok){toast(r.data.detail||"Could not save",true);return}
  setMe(r.data.user);clearDraft("p-");render();toast("Profile saved");return}
 if(f==="password"){const c=val("pw-cur"),a=val("pw-new"),b=val("pw-new2");if(!c)return show("pw-err","Enter your current password.");if(pwErr(a))return show("pw-err",pwErr(a));if(a===c)return show("pw-err","New password must be different from the current one.");if(a!==b)return show("pw-err","The two new passwords don't match.");
  const r=await api("POST","/api/auth/change-password/",{current_password:c,new_password:a});if(!r.ok)return show("pw-err",r.data.detail||"Could not change the password.");
  render();toast("Password updated");return}
});

// Start: ask the server whether a login session is already open (page refresh), then draw the screen.
(async function boot(){
 await loadPublic();
 const r=await api("GET","/api/auth/me/");
 if(r.ok)await enterApp(r.data.user,true);else render();
})();
})();
