"""Builds the offline web page used by the Android app (Capacitor).

The page re-implements the search logic of main.py in JavaScript, so the phone app
needs no server or internet. Each country's medicines go in their own data file,
loaded when that country is chosen.

    python gen_apk.py

Writes (into both folders below):
    index.html            the app page (search, country picker, profile form)
    data/<CC>.json        one compact data file per country in Python_App/data/
  ../Android_App/android_app/www/                               (Capacitor webDir)
  ../Android_App/android_app/android/app/src/main/assets/public/ (what Gradle packages;
                                                                  same as `npx cap copy`)
Then build the APK: in ../Android_App/android_app/android run  gradlew.bat --offline assembleDebug  (see Android_App/README.md).
"""
import html
import json
import os
import shutil
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)

from drug_knowledge import _KEEP_SALTS, _MINERALS, _SALTS, SYNONYMS, get_curated, normalize_generic  # noqa: E402
from main import (COUNTRIES, FDA_CFG, FORM_ROUTE_WORDS, INFO_AGE_SECTIONS, INFO_CFG, INFO_KEY_SECTIONS,  # noqa: E402
                  INFO_SECTIONS, INFO_SOURCES, INFO_TEXT, NAME_MAP, NO_SAVING_REASONS, NO_STATUS_NOTE, POPULAR_LABELS,
                  RELEASE_LABELS, ROUTE_LABELS, SAFETY_NOTE, STATUS_LABELS, UNIT_LABELS, MedicineFinder,
                  available_countries)

ANDROID = os.path.abspath(os.path.join(BASE, "..", "Android_App", "android_app"))
OUTPUT_DIRS = [
    os.path.join(ANDROID, "www"),
    os.path.join(ANDROID, "android", "app", "src", "main", "assets", "public"),
]
EXAMPLES = {"PK": ["Panadol", "Augmentin", "Brufen", "Risek"], "IN": ["Dolo 650", "Crocin", "Augmentin", "Pan 40"],
            "BD": ["Napa", "Seclo", "Ace", "Monas"], "US": ["Tylenol", "Advil", "Lipitor", "Metformin"],
            "CA": ["Tylenol", "Advil", "Lipitor", "Ciprofloxacin"]}
STATUS = ["in_stock", "out_of_stock", "listed"]


class Table:
    """String table: each distinct value stored once, rows keep its index."""

    def __init__(self):
        self.values, self.pos = [], {}

    def __call__(self, value):
        if value not in self.pos:
            self.pos[value] = len(self.values)
            self.values.append(value)
        return self.pos[value]


def export_country(cc):
    """One country's data in columns (same row order as data/<CC>.csv, so the
    phone builds exactly the same indexes as MedicineFinder)."""
    mf = MedicineFinder(cc, online=False)
    G, M, P, S, K, F = Table(), Table(), Table(), Table(), Table(), Table()
    cols = {c: [] for c in ("b", "g", "m", "p", "s", "k", "f", "pr", "st", "o")}
    maker_popular = {}
    mismatch = 0
    rel, rt, ck = {}, {}, {}   # sparse: class -> row numbers (rows not listed: "" / "" / ckey = gkey)
    units, pf = [], []         # units per pack (0 = unknown) and the rows whose price looks wrong (price_flag)
    for i, (rec, gkey) in enumerate(zip(mf.records, mf.df["gkey"])):
        if normalize_generic(rec["generic"]) != gkey:
            mismatch += 1
        if rec["release"]:
            rel.setdefault(rec["release"], []).append(i)
        if rec["route"]:
            rt.setdefault(rec["route"], []).append(i)
        if rec["ckey"] != gkey:
            ck.setdefault(rec["ckey"], []).append(i)
        cols["b"].append(rec["brand"])
        cols["g"].append(G(gkey))
        cols["m"].append(M(rec["manufacturer"]))
        cols["p"].append(P(rec["pack_size"]))
        cols["s"].append(S(rec["strength"]))
        cols["k"].append(K(rec["skey"]))
        cols["f"].append(F(rec["form"]))
        price = rec["price"]
        cols["pr"].append(0 if not price else (int(price) if price == int(price) else round(price, 2)))
        cols["st"].append(STATUS.index(rec["status"]) if rec["status"] in STATUS else 2)
        cols["o"].append(1 if rec["official"] else 0)
        u = rec["units"]
        units.append(0 if not u else (int(u) if u == int(u) else u))
        if rec["price_flag"]:
            pf.append(i)
        maker_popular[rec["manufacturer"]] = rec["popular"]
    if mismatch:
        print(f"  WARNING {cc}: {mismatch} rows whose gkey is out of date - rerun build_data.py")
    info = {}
    for gkey in G.values:
        cur = get_curated(gkey)
        if cur:
            info[gkey] = {k: v for k, v in cur.items() if k in ("uses", "side_effects")}
    if any(units):
        cols["u"] = units
    return dict(
        cols, cc=cc, pf=pf, hp=1 if mf.has_prices else 0,
        G=G.values, GD=[mf.generic_display[k] for k in G.values], M=M.values,
        MP=[1 if maker_popular[m] else 0 for m in M.values], P=P.values, S=S.values, K=K.values, F=F.values,
        rel=rel, rt=rt, ck=ck, info=info,
    ), mf


CSS = """*{margin:0;padding:0;box-sizing:border-box}
:root{--bg:#f0f4f8;--bgc:#fff;--tx:#1a202c;--tm:#718096;--td:#2d3748;--bd:#e2e8f0;--bl:#edf2f7;--ibg:#fff;--ibd:#e2e8f0;--bb:#2b6cb0;--bt:#fff;--eb:#edf2f7;--et:#4a5568;--erb:#fff5f5;--ert:#e53e3e;--thb:#f7fafc;--tht:#718096;--tbb:#edf2f7;--hl:#fffbeb;--svb:linear-gradient(135deg,#c6f6d5,#9ae6b4);--svs:#276749;--svt:#22543d;--tob:#fefcbf;--tot:#975a16;--tbbg:#c6f6d5;--tbt:#276749;--drb:#f7fafc;--drl:#2b6cb0;--drt:#4a5568;--dsb:#fffbeb;--dst:#975a16;--vbb:#edf2f7;--vbt:#4a5568;--vab:#2b6cb0;--vat:#fff;--sh:0 2px 4px rgba(0,0,0,.08);--rk:#a0aec0;--mr:#718096;--sc:#38a169}
.dark{--bg:#1a202c;--bgc:#2d3748;--tx:#e2e8f0;--tm:#a0aec0;--td:#e2e8f0;--bd:#4a5568;--bl:#4a5568;--ibg:#2d3748;--ibd:#4a5568;--bb:#4299e1;--bt:#fff;--eb:#4a5568;--et:#e2e8f0;--erb:#742a2a;--ert:#fc8181;--thb:#4a5568;--tht:#cbd5e0;--tbb:#4a5568;--hl:#5a4a1a;--svb:linear-gradient(135deg,#22543d,#276749);--svs:#9ae6b4;--svt:#c6f6d5;--tob:#744210;--tot:#fefcbf;--tbbg:#22543d;--tbt:#c6f6d5;--drb:#4a5568;--drl:#63b3ed;--drt:#e2e8f0;--dsb:#744210;--dst:#fefcbf;--vbb:#4a5568;--vbt:#e2e8f0;--vab:#4299e1;--vat:#fff;--sh:0 2px 4px rgba(0,0,0,.3);--rk:#718096;--mr:#a0aec0;--sc:#68d391}
body{font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,sans-serif;background:var(--bg);color:var(--tx);min-height:100vh;transition:background .3s,color .3s}
.hdr{background:linear-gradient(135deg,#2b6cb0,#2c5282);color:#fff;padding:20px 16px;padding-top:calc(20px + env(safe-area-inset-top));text-align:center;position:relative}
.hdr h1{font-size:20px;margin:0 70px}.hdr p{font-size:12px;opacity:.85;margin-top:4px}
.hdr .pf-chip{top:calc(12px + env(safe-area-inset-top))}
.tt{position:absolute;top:calc(12px + env(safe-area-inset-top));right:12px;background:rgba(255,255,255,.15);border:1px solid rgba(255,255,255,.25);color:#fff;padding:5px 10px;border-radius:8px;cursor:pointer;font-size:12px}
.sb{background:var(--bgc);padding:16px;margin:12px;border-radius:10px;box-shadow:var(--sh)}
.cr{display:flex;align-items:center;gap:8px;margin-bottom:10px;font-size:13px;color:var(--tm)}
.cr select.bad{border-color:var(--ert)}.st.need{color:var(--bb);font-weight:600;font-size:12px}
.cr select{flex:1;min-width:0;padding:9px 10px;font-size:15px;background:var(--ibg);color:var(--tx);border:2px solid var(--ibd);border-radius:8px}
.sb form{display:flex;gap:8px}
.sb input{flex:1;min-width:0;padding:12px 14px;font-size:16px;background:var(--ibg);border:2px solid var(--ibd);border-radius:8px;outline:none;color:var(--tx)}
.sb input:focus{border-color:var(--bb)}.sb input::placeholder{color:var(--tm)}
.sb button{padding:12px 18px;font-size:15px;background:var(--bb);color:var(--bt);border:none;border-radius:8px;font-weight:600}
.ex{display:flex;gap:6px;flex-wrap:wrap;margin-top:10px;align-items:center;font-size:12px;color:var(--tm)}
.ex button{background:var(--eb);color:var(--et);border:none;padding:5px 10px;border-radius:6px;font-size:12px}
.st{font-size:11px;color:var(--tm);text-align:center;margin-top:10px}
.err{background:var(--erb);color:var(--ert);padding:10px 16px;margin:0 12px 12px;border-radius:8px;font-size:13px}
.err a{color:var(--ert);font-weight:700;margin-right:8px;display:inline-block;margin-top:4px}
.card{background:var(--bgc);border-radius:10px;box-shadow:var(--sh);overflow:hidden;margin:0 12px 12px}
.ch{padding:14px 16px;border-bottom:1px solid var(--bd)}
.ch h2{font-size:17px;color:var(--td)}.ch .meta{font-size:12px;color:var(--tm);margin-top:4px}
.ch .yo{font-size:13px;color:var(--td);margin-top:6px}
.sv{background:var(--svb);padding:12px 16px;border-bottom:1px solid var(--bd)}
.sv strong{color:var(--svs);font-size:15px}.sv p{color:var(--svt);font-size:12px;margin-top:3px}
.tw{overflow-x:auto}
table{width:100%;border-collapse:collapse}
th{background:var(--thb);padding:9px 8px;font-size:10px;text-transform:uppercase;color:var(--tht);border-bottom:2px solid var(--bd);text-align:left}
td{padding:9px 8px;font-size:13px;border-bottom:1px solid var(--tbb);vertical-align:top}.bn{font-weight:600;color:var(--td)}
tr.hl{background:var(--hl)}
.mf{color:var(--mr);font-size:11px}.pr{font-weight:700;color:var(--td);text-align:right;white-space:nowrap}
.tag{font-size:9px;padding:2px 6px;border-radius:4px;font-weight:700;margin-left:4px;vertical-align:middle;white-space:nowrap}
.tb{background:var(--tbbg);color:var(--tbt)}.tof{background:var(--eb);color:var(--et)}.twn{background:var(--erb);color:var(--ert)}.up{font-size:11px;font-weight:400;color:var(--mr)}.thd{background:var(--thb);color:var(--tht);font-size:11px;font-weight:700}.to{background:var(--tob);color:var(--tot)}
.vb{display:flex;gap:6px;padding:10px 16px;border-top:1px solid var(--bd);flex-wrap:wrap}
.vbn{background:var(--vbb);border:none;padding:6px 14px;border-radius:6px;font-size:12px;color:var(--vbt);cursor:pointer}
.vbn.act{background:var(--vab);color:var(--vat)}
.nt{padding:8px 16px;font-size:11px;color:var(--tm)}
.dc{background:var(--bgc);border-radius:10px;box-shadow:var(--sh);overflow:hidden;margin:0 12px 12px}
.dc h3{font-size:14px;color:var(--td);padding:14px 16px;background:var(--drb);border-bottom:1px solid var(--bd)}
.ds{padding:12px 16px;border-bottom:1px solid var(--bl)}.ds:last-child{border-bottom:none}
.ds .lb{font-weight:700;color:var(--drl);font-size:11px;text-transform:uppercase;letter-spacing:.3px;margin-bottom:4px}
.ds .tx{font-size:13px;line-height:1.6;color:var(--drt);white-space:pre-line}
.src{background:var(--dsb);font-size:11px;color:var(--dst)}
.ds .sr{font-size:10px;color:var(--tm);margin-top:6px}.ds[hidden]{display:none}
.kc{background:var(--bgc);border-radius:10px;box-shadow:var(--sh);margin:0 12px 12px;padding:14px 16px;border-top:4px solid var(--sc)}.kc.ks{border-top-color:#d69e2e}
.kc h3{font-size:17px;color:var(--td);margin-bottom:8px}.kc h3 small{display:block;font-size:11px;font-weight:400;color:var(--tm);margin-top:1px}
.ph{font-weight:700;font-size:13px;color:var(--td);margin:10px 0 2px}
.pts{list-style:none;margin:0;padding:0}.pts li{position:relative;padding-left:16px;font-size:13px;line-height:1.5;color:var(--drt);margin:4px 0}
.pts li:before{content:"";position:absolute;left:2px;top:.55em;width:6px;height:6px;border-radius:50%;background:var(--sc)}.ks .pts li:before{background:#d69e2e}
.kc .sr{font-size:10px;color:var(--tm);margin-top:8px}
.em{text-align:center;padding:50px 20px;color:var(--tm)}
.em h3{font-size:18px;color:var(--td);margin-bottom:4px}
.ft{text-align:center;font-size:11px;color:var(--tm);padding:10px 16px 24px}"""

HTML = r"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">
<title>AltMedRecommender</title>
<style>__CSS__</style>
</head>
<body>
<div class="hdr">
<span data-profile-slot></span>
<button class="tt" id="tt" type="button">Dark</button>
<h1>AltMedRecommender</h1>
<p>Find cheaper medicine alternatives &bull; __NCOUNTRIES__ countries &bull; works offline</p>
</div>
<div class="sb">
<div class="cr"><label for="cs">Country</label><select id="cs" aria-label="Country"></select></div>
<form id="sf"><input type="search" id="si" placeholder="First select your country" maxlength="100" autocomplete="off" enterkeyhint="search"><button type="submit">Search</button></form>
<div class="ex" id="ex"></div>
<div class="st need" id="st">Step 1: select your country &bull; Step 2: search for the medicine</div>
</div>
<div id="er" class="err" style="display:none"></div>
<div id="res"></div>
<div class="em" id="em"><h3 id="emh">First, select your country</h3><p id="emp">Medicines, brands and prices differ by country. You can change the country any time.</p></div>
<div class="ft">Data: pharmacy listings &amp; DRAP (Pakistan), 1mg (India), MedEx (Bangladesh), US FDA NDC, Health Canada DPD &bull; Works offline &bull; Drug info: app summaries, US FDA labels (openFDA), MedlinePlus, Wikipedia &bull; __SAFETY_HTML__</div>
<script>
window.ALTMED_COUNTRIES=__COUNTRY_PAIRS__;
window.ALTMED_CURRENT_COUNTRY=null;
</script>
<script>__PROFILE_JS__</script>
<script>
(function(){
"use strict";
var CTRY=__COUNTRIES__,EXAMPLES=__EXAMPLES__,NORM=__NORM__,LABELS=__LABELS__,STNAME=__STATUS__;
var DB=null,LOADING=null,CUR=null,LASTQ="",PENDING=null,TAB="Tablet/Capsule";

function esc_re(s){return s.replace(/[.*+?^${}()|[\]\\]/g,"\\$&");}
function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){return{"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[c];});}
function cmp(a,b){return a<b?-1:a>b?1:0;}

// ---- normalize_generic (drug_knowledge.py) ----
var SALTS=new Set(NORM.salts),MINS=new Set(NORM.minerals),KEEP=new Map(Object.keys(NORM.keep).map(function(k){return[k,NORM.keep[k]];}));
var SYN=NORM.synonyms.map(function(s){return[new RegExp(s[0],"g"),s[1]];});
function ingKey(p,keep){var w=p.replace(/[(),]/g," ").split(/\s+/).filter(Boolean);if(!w.length||MINS.has(w[0]))return w.join(" ");var st=[];while(w.length>1&&SALTS.has(w[w.length-1]))st.push(w.pop());var base=w.join(" ");
  if(keep&&KEEP.has(base)){var k=KEEP.get(base).filter(function(x){return st.indexOf(x)>=0;})[0];if(k)return base+" "+k;}return base;}
function norm(s,keep){var k=String(s||"").trim().toLowerCase();SYN.forEach(function(s){k=k.replace(s[0],s[1]);});k=k.replace(/\s*[\/+]\s*/g,"/").replace(/\s+/g," ");var seen=new Set(),out=[];k.split("/").forEach(function(p){p=p.trim();if(!p)return;p=ingKey(p,keep);if(!seen.has(p)){seen.add(p);out.push(p);}});return out.sort().join("/");}

// ---- name matching (main.py) ----
var BASE_CUT=/\s*(?:\d|\b(?:tablets?|tabs?|capsules?|caps?|injections?|inj|syrup|suspension|cream|gel|ointment|drops?|infusion|solution|sachets?|powder|inhaler|spray|lotion|vial|ampoules?|kit)\b).*$/;
function brandBase(name){var low=String(name).toLowerCase();return low.replace(BASE_CUT,"").replace(/^[ \-\/.,]+|[ \-\/.,]+$/g,"")||low;}
var LP=[],LC=[];   // two rows reused by lev()
function lev(a,b,lim){if(a===b)return 0;var n=b.length,m=a.length,p=LP,c=LC,x,y,mn,v,t;if(p.length<=n){p=LP=[];c=LC=[];}for(y=0;y<=n;y++)p[y]=y;for(x=1;x<=m;x++){c[0]=x;mn=x;t=a.charCodeAt(x-1);for(y=1;y<=n;y++){v=p[y-1]+(t===b.charCodeAt(y-1)?0:1);if(p[y]+1<v)v=p[y]+1;if(c[y-1]+1<v)v=c[y-1]+1;c[y]=v;if(v<mn)mn=v;}if(lim!==undefined&&mn>lim)return lim+1;v=p;p=c;c=v;}return p[n];}   // lim: stop as soon as the distance must exceed it
var MAXED={};
function maxEdits(m,cut){var k=m+":"+cut,d=MAXED[k];if(d===undefined){d=0;while(d+1<=m&&1-(d+1)/m>=cut)d++;MAXED[k]=d;}return d;}   // most edits that still reach the cutoff
function close(q,list,cut,n){var out=[],f=q.charAt(0);for(var k=0;k<list.length;k++){var s=list[k];if(!s||s.charAt(0)!==f||Math.abs(s.length-q.length)>4)continue;var m=Math.max(q.length,s.length),lim=maxEdits(m,cut);if(Math.abs(s.length-q.length)>lim)continue;var d=lev(q,s,lim);if(d>lim)continue;var sc=1-d/m;if(sc>=cut)out.push([sc,s]);}out.sort(function(a,b){return b[0]-a[0]||cmp(a[1],b[1]);});return out.slice(0,n).map(function(o){return o[1];});}
function prefixHits(list,q){var lo=0,hi=list.length,mid,out=[];while(lo<hi){mid=(lo+hi)>>1;if(list[mid]<q)lo=mid+1;else hi=mid;}while(lo<list.length&&list[lo].lastIndexOf(q,0)===0)out.push(list[lo++]);return out;}   // names starting with q (list is sorted)
function shortest(list){var b=null;for(var k=0;k<list.length;k++){var n=list[k];if(b===null||n.length<b.length||(n.length===b.length&&n<b))b=n;}return b;}

function spread(o,n){var a=new Array(n).fill(""),k;for(k in o)if(Object.prototype.hasOwnProperty.call(o,k))o[k].forEach(function(i){a[i]=k;});return a;}
function buildDB(d){
  var n=d.b.length,BRAND=new Map(),GEN=new Map(),GD=new Map(),makers=new Set(),i,REL=spread(d.rel,n),RT=spread(d.rt,n),CK=spread(d.ck,n),PF=new Set(d.pf||[]);
  for(i=0;i<n;i++){
    var gk=d.G[d.g[i]];
    var r={brand:d.b[i],gkey:gk,mfr:d.M[d.m[i]],pack:d.P[d.p[i]],str:d.S[d.s[i]],skey:d.K[d.k[i]],form:d.F[d.f[i]],price:d.pr[i]||null,st:d.st[i],off:d.o[i]===1,pop:d.MP[d.m[i]]===1,rel:REL[i],route:RT[i],ckey:CK[i]||gk};
    r.units=d.u?d.u[i]:0;r.up=r.price&&r.units?r.price/r.units:null;r.pf=PF.has(i);
    var key=r.brand.toLowerCase(),old=BRAND.get(key);
    if(!old||(old.form!==TAB&&r.form===TAB))BRAND.set(key,r);
    var list=GEN.get(gk);if(!list){list=[];GEN.set(gk,list);GD.set(gk,d.GD[d.g[i]]);}list.push(r);
    if(r.mfr)makers.add(r.mfr);
  }
  var names=Array.from(BRAND.keys()).sort(),bases=new Map();
  var rank=new Map();  // per base name: its tablet/capsule first, then the shortest full name
  names.forEach(function(nm){var b=brandBase(nm),c=bases.get(b),t=(BRAND.get(nm).form!==TAB?2:0)+(BRAND.get(nm).rel!==""?1:0);
    if(c===undefined){bases.set(b,nm);rank.set(b,t);return;}var ct=rank.get(b);
    if(t<ct||(t===ct&&(nm.length<c.length||(nm.length===c.length&&nm<c)))){bases.set(b,nm);rank.set(b,t);}});
  var c=CTRY.filter(function(x){return x[0]===d.cc;})[0];
  return{cc:d.cc,name:c[1],cur:c[2],per:c[3],hp:d.hp===1,count:n,makers:makers.size,BRAND:BRAND,GEN:GEN,GD:GD,NAMES:names,GENS:Array.from(GEN.keys()).sort(),BASES:bases,ALLBASES:Array.from(bases.keys()).sort(),INFO:d.info};
}

function match(query){
  var q=String(query||"").trim().toLowerCase().replace(/\s+/g," ");if(!q)return null;
  var qg=norm(q),k,h,s,sets=[["brand",DB.NAMES],["generic",DB.GENS]];
  if(DB.GEN.has(qg))return["generic",qg];
  if(DB.BRAND.has(q)){var pref=DB.BASES.get(q);if(pref&&pref!==q&&DB.BRAND.get(q).form!==TAB&&DB.BRAND.get(pref).form===TAB)return["brand",pref];return["brand",q];}
  if(DB.BASES.has(q))return["brand",DB.BASES.get(q)];
  if(q.length>=2){for(k=0;k<2;k++){h=prefixHits(sets[k][1],q);if(h.length)return[sets[k][0],shortest(h)];}}
  if(q.length>=3){
    var w=new RegExp("\\b"+esc_re(q));
    for(k=0;k<2;k++){h=sets[k][1].filter(function(n){return n.indexOf(q)>=0&&w.test(n);});if(h.length)return[sets[k][0],shortest(h)];}
    var ws=q.split(" ");
    if(ws.length>1){var ps=ws.map(function(x){return new RegExp("\\b"+esc_re(x));});
      var cand=DB.NAMES;Array.from(new Set(ws)).sort(function(a,b){return b.length-a.length;}).forEach(function(x){cand=cand.filter(function(n){return n.indexOf(x)>=0;});});
      h=cand.filter(function(n){return ps.every(function(p){return p.test(n);});});if(h.length)return["brand",shortest(h)];}
    s=close(q,DB.ALLBASES,0.8,1);if(s.length)return["brand",DB.BASES.get(s[0])];
    s=close(qg,DB.GENS,0.8,1);if(s.length)return["generic",s[0]];
  }
  return null;
}
function suggestions(query,n){var q=String(query||"").trim().toLowerCase();if(!q)return[];return close(q,DB.ALLBASES,0.6,n||5).map(function(b){return DB.BRAND.get(DB.BASES.get(b)).brand;});}

function pick(rows,orig,unitSort){   // as MedicineFinder._pick
  var alts=rows.filter(function(b){return b!==orig;}),on=alts.filter(function(b){return b.st!==1;}),pk,priced=function(b){return !!b.price;};
  if(DB.hp){pk=on.filter(priced);if(!pk.length)pk=alts.filter(priced);if(!pk.length)pk=on.length?on:alts;}else pk=on.length?on:alts;
  var ids=new Set(pk),hidden=alts.filter(function(b){return!ids.has(b)&&b.st===1;}).length,key;
  pk=pk.slice();if(orig&&rows.indexOf(orig)>=0)pk.push(orig);
  var lc=function(a,b){return cmp(a.brand.toLowerCase(),b.brand.toLowerCase());};
  if(!DB.hp)pk.sort(function(a,b){return(a.pop===b.pop?0:a.pop?-1:1)||lc(a,b);});
  else if(unitSort)pk.sort(function(a,b){var an=a.up===null?1:0,bn=b.up===null?1:0;if(an!==bn)return an-bn;
    var av=a.up!==null?a.up:(a.price||Infinity),bv=b.up!==null?b.up:(b.price||Infinity);if(av!==bv)return av<bv?-1:1;return lc(a,b);});
  else pk.sort(function(a,b){var av=a.price||Infinity,bv=b.price||Infinity;if(av!==bv)return av<bv?-1:1;return lc(a,b);});
  return{rows:pk,hidden:hidden};
}
function alternatives(gkey,orig,sameStrength,salt){
  var all=DB.GEN.get(gkey);if(!all)return null;
  var form=orig&&orig.form!=="Other"?orig.form:null;
  var pool=form?all.filter(function(b){return b.form===form;}):all.slice();
  if(!pool.length){pool=all.slice();form=null;}
  if(orig){   // like for like: never mix release types, routes or kept salts
    pool=pool.filter(function(b){return b.rel===orig.rel&&b.route===orig.route&&b.ckey===orig.ckey;});if(!pool.length)pool=[orig];
    salt=orig.ckey!==gkey?orig.ckey:null;
  }else if(salt){var nr=pool.filter(function(b){return b.ckey===salt;});if(nr.length)pool=nr;else salt=null;}
  var strength=null,exact=null,comp=null,compHidden=0,stFallback=false,shown,oosHidden=0,alts,exSet=new Set(),
    save=null,spu=null,pct=null,saveUnits=null,reason=null,ch=null,basis=null;
  if(orig){
    var sk=orig.skey,exAll=pool.filter(function(b){return b===orig||(sk&&b.skey===sk);}),compAll;
    exSet=new Set(exAll);compAll=pool.filter(function(b){return!exSet.has(b);});
    var strengthOnly=sameStrength!==false&&!!sk&&exAll.length>=2;
    if(strengthOnly){compHidden=compAll.length;compAll=[];strength=orig.str;}
    stFallback=sameStrength!==false&&!!sk&&exAll.length<2;
    var us=form!==null,p1=pick(exAll,orig,us),p2=pick(compAll,null,us);
    exact=p1.rows;comp=p2.rows;shown=exact.concat(comp);oosHidden=p1.hidden+p2.hidden;
    alts=pool.filter(function(b){return b!==orig;});
  }else{var p0=pick(pool,null,false);shown=p0.rows;oosHidden=p0.hidden;alts=pool;}
  var allOos=alts.length>0&&alts.every(function(b){return b.st===1;});
  var prices=shown.filter(function(b){return!!b.price;}).map(function(b){return b.price;}),op=orig&&orig.price?orig.price:null;
  if(orig){
    if(!DB.hp)reason="no_prices";
    else if(!orig.price)reason="original_no_price";
    else if(!orig.skey)reason="original_no_strength";
    else if(orig.up===null)reason="original_no_pack_size";
    else if(orig.pf)reason="original_price_suspect";
    else{
      var cand=exact.filter(function(b){return b.up!==null&&!b.pf;});
      if(!cand.some(function(b){return b!==orig;}))reason="no_exact_alternative";
      else{
        ch=cand[0];cand.forEach(function(b){if(b.up<ch.up||(b.up===ch.up&&cmp(b.brand.toLowerCase(),ch.brand.toLowerCase())<0))ch=b;});
        if(ch===orig||ch.up>=orig.up)reason="already_cheapest";
        else{spu=orig.up-ch.up;saveUnits=orig.units;save=spu*saveUnits;pct=spu/orig.up*100;basis=orig.str;}
      }
    }
  }else{ch=shown.filter(function(b){return b.price&&!b.pf;})[0]||null;}
  return{generic:DB.GD.get(gkey),gkey:gkey,brands:shown,orig:orig,op:op,form:form,rel:orig?orig.rel:null,route:orig?orig.route:null,salt:salt||null,strength:strength,
    onlyStores:oosHidden>0,total:all.length,compared:pool.length,hp:DB.hp&&prices.length>0,
    min:prices.length?Math.min.apply(null,prices):null,max:prices.length?Math.max.apply(null,prices):null,cheapest:ch,basis:basis,save:save,pct:pct,
    exact:exact,comp:comp,exSet:exSet,compHidden:compHidden,stFallback:stFallback,oosHidden:oosHidden,allOos:allOos,
    allListed:shown.length>0&&shown.every(function(b){return b.st===2;}),spu:spu,saveUnit:orig?LABELS.units[orig.form]||null:null,saveUnits:saveUnits,
    reason:orig?reason:null,notice:null};
}
function releaseNotice(q,key,o){   // a bare brand name matched only to an extended/delayed-release product
  if(key===q||!o.rel||o.form!==TAB)return null;
  var pre=q+" ",f=prefixHits(DB.NAMES,pre).filter(function(n){var r=DB.BRAND.get(n);return r.form===TAB&&r.rel===""&&r.ckey===o.ckey&&r.route===o.route;});
  if(!f.length)return null;
  f.sort(function(a,b){return a.length-b.length||cmp(a,b);});
  return{matched:o.brand,standard:f.slice(0,3).map(function(n){return DB.BRAND.get(n).brand;})};
}
function search(q){var m=match(q);if(!m)return null;
  if(m[0]==="brand"){var o=DB.BRAND.get(m[1]),qq=String(q).trim().toLowerCase().replace(/\s+/g," "),r=alternatives(o.gkey,o,m[1]===qq||/\d/.test(qq));if(r)r.notice=releaseNotice(qq,m[1],o);return r;}
  var sq=norm(q,true);return alternatives(m[1],null,true,sq!==m[1]?sq:null);}

// ---- page ----
function money(v){if(!v)return"&ndash;";return esc(DB.cur)+" "+(v>=100?Math.round(v).toLocaleString("en-US"):v.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2}));}
function money2(v){if(!v)return"&ndash;";return esc(DB.cur)+" "+v.toLocaleString("en-US",{minimumFractionDigits:2,maximumFractionDigits:2});}
// ---- drug information: curated notes (offline), else online FDA -> MedlinePlus -> Wikipedia (as main.py) ----
var INFO_SECTIONS=__INFO_SECTIONS__,INFO_AGE_SECTIONS=__INFO_AGE__,INFO_SOURCES=__INFO_SOURCES__,INFO_TEXT=__INFO_TEXT__,INFO_CFG=__INFO_CFG__,FDA_CFG=__FDA_CFG__,FORM_ROUTE_WORDS=__FORM_ROUTE__,SAFETY_NOTE=__SAFETY__,NAME_MAP=__NAME_MAP__,ICACHE="altmed_info3:",INFOMEM=new Map();
var HEAD_RE=new RegExp(FDA_CFG.head,"i"),NEXT_RE=new RegExp(FDA_CFG.head_next),UPS_RE=/^(?:uses|purposes?)$/i,XREF_RE=new RegExp(FDA_CFG.xref,"ig"),END_RE=new RegExp(FDA_CFG.end);
(function(){try{Object.keys(localStorage).forEach(function(k){if(k.indexOf("altmed_info2:")===0)localStorage.removeItem(k);});}catch(e){}})();   // v2 answers are not used any more
function infoCandidates(gkey){var parts=gkey.split("/").filter(Boolean),names=[parts.join(" and "),NAME_MAP[gkey]||""],out=[];
  if(parts.length>1)parts.forEach(function(p){names.push(NAME_MAP[p]||p);});else if(parts.length)names.push(NAME_MAP[parts[0]]||"");
  names.concat(names.map(function(n){return n.replace(/(in|al|ic)s\b/g,"$1");})).forEach(function(n){if(n&&out.indexOf(n)<0)out.push(n);});
  return out.slice(0,6);}
function getJSON(url){var ac=window.AbortController?new AbortController():null,tm=setTimeout(function(){if(ac)ac.abort();},6000);
  return fetch(url,ac?{signal:ac.signal}:{}).then(function(r){clearTimeout(tm);if(r.status===404)return[null,true];if(!r.ok)return[null,false];return r.json().then(function(j){return[j,true];});})
    .catch(function(){clearTimeout(tm);return[null,false];});}
function stripHead(l){var m=HEAD_RE.exec(l);if(!m)return l;var h=m[2],e=m[0].indexOf(h,(m[1]||"").length)+h.length;
  return(m[1]||UPS_RE.test(h)||NEXT_RE.test(l.slice(e)))?l.slice(m[0].length):l;}
function cleanFda(t){if(!t)return null;var out=[];String(t).replace(/\u200b/g,"").split("\n").forEach(function(l){
  l=stripHead(l.trim()).replace(XREF_RE,"").replace(/\s+/g," ").trim();if(l)out.push(l);});
  var r=out.join("\n"),m=INFO_CFG.section_max;if(r.length>m)r=r.slice(0,m).replace(/ [^ ]*$/,"")+"...";return r||null;}
function joinText(v){return Array.isArray(v)?v.filter(function(x){return x!=null;}).join(" "):(v==null?"":String(v));}
function asList(v){return Array.isArray(v)?v.map(String):(v?[String(v)]:[]);}
function openfda(l){return l.openfda&&typeof l.openfda==="object"&&!Array.isArray(l.openfda)?l.openfda:{};}
function excerpt(label,marker){var t=joinText(label.use_in_specific_populations),m=new RegExp(FDA_CFG.excerpts[marker],"i").exec(t);if(!m)return null;
  var rest=t.slice(m.index+m[0].length),e=END_RE.exec(rest);return t.slice(m.index,m.index+m[0].length+(e?e.index:rest.length));}
function stripOtc(label,text){var flat=text.replace(/\s+/g," ").trim(),changed=false;   // OTC warnings repeat their sub-sections
  FDA_CFG.otc_sub.forEach(function(f){var sub=joinText(label[f]).replace(/\s+/g," ").trim(),i=sub?flat.indexOf(sub):-1;
    if(i>=0){flat=flat.slice(0,i)+" "+flat.slice(i+sub.length);changed=true;}});
  return changed?flat.replace(/\s+/g," ").trim():text;}
function fieldText(label,f){if(f.charAt(0)==="@")return cleanFda(excerpt(label,f));var raw=joinText(label[f]);return cleanFda(f==="warnings"?stripOtc(label,raw):raw);}
function fdaSections(label){var out={};Object.keys(FDA_CFG.sections).forEach(function(key){var texts=[];
  FDA_CFG.sections[key].forEach(function(part){var text=null,i;for(i=0;i<part[1].length&&!text;i++)text=fieldText(label,part[1][i]);
    if(text)texts.push(part[0]?part[0]+": "+text:text);});
  if(texts.length)out[key]=texts.join("\n");});return out;}
function fdaNames(name){name=name.replace(/["\\]/g,"");   // salt variants: US generics are listed as "TRAMADOL HYDROCHLORIDE"
  if(name.indexOf(" and ")>=0||MINS.has(name.split(" ")[0]))return[name];
  return[name].concat(NORM.salts.map(function(s){return name+" "+s;}));}
function fdaMeta(label,name){var of=openfda(label),t=String(label.effective_time||""),sid=String(label.set_id||"");
  return[{name:(asList(of.generic_name)[0]||name).slice(0,100),route:asList(of.route).slice(0,3).map(function(r){return r.toLowerCase();}).join(", "),
    date:/^\d{8}$/.test(t)?t.slice(0,4)+"-"+t.slice(4,6)+"-"+t.slice(6,8):""},/^[0-9a-fA-F-]{36}$/.test(sid)?safeLink(FDA_CFG.dailymed+sid):""];}
function htmlToText(s){var t=String(s||"").replace(/<\s*(br|\/p|\/li|\/h\d)\s*\/?>/gi,"\n").replace(/<\s*li[^>]*>/gi,"- ").replace(/<[^>]+>/g,"");
  var ta=document.createElement("textarea");ta.innerHTML=t;t=ta.value;
  t=t.split("\n").map(function(l){return l.replace(/[ \t]+/g," ").trim();}).filter(Boolean).join("\n");
  return t.length>2000?t.slice(0,2000).replace(/ [^ ]*$/,"")+"...":t;}
function safeLink(u){return/^https:\/\/[\w.-]+\.(gov|org)\//.test(u||"")?u:"";}
function fda(type){return function(name){var names=fdaNames(name).map(function(n){return'"'+n.toUpperCase()+'"';}).join(" OR "),
  q='openfda.generic_name.exact:('+names+') AND openfda.product_type:"'+type+'"';
  return getJSON("https://api.fda.gov/drug/label.json?search="+encodeURIComponent(q)+"&limit=5").then(function(a){
    var labels=((a[0]||{}).results||[]).filter(function(r){return r&&typeof r==="object"&&!/homeopathic|\bHPUS\b/i.test(JSON.stringify(r));}),
      oral=function(r){return asList(openfda(r).route).some(function(x){return x.toUpperCase()==="ORAL";});},   // oral form first
      ordered=labels.filter(oral).concat(labels.filter(function(r){return!oral(r);})),i,s,m;
    for(i=0;i<ordered.length;i++){s=fdaSections(ordered[i]);if(Object.keys(s).length){m=fdaMeta(ordered[i],name);return[{sections:s,fda:m[0],link:m[1],oral:oral(ordered[i])},a[1]];}}
    return[null,a[1]];});};}
function medline(name){var p=new URLSearchParams({"mainSearchCriteria.v.cs":"2.16.840.1.113883.6.88","mainSearchCriteria.v.dn":name,"knowledgeResponseType":"application/json","informationRecipient.languageCode.c":"en"});
  return getJSON("https://connect.medlineplus.gov/service?"+p.toString()).then(function(a){
    var es=((a[0]||{}).feed||{}).entry||[];
    for(var i=0;i<es.length;i++){var e=es[i],title=(e.title||{})._value||"",link=((e.link||[]).filter(function(l){return l.href;})[0]||{}).href||"";
      if(title.toLowerCase()===name.toLowerCase()||link.indexOf("/druginfo/")>=0){var text=htmlToText((e.summary||{})._value);
        if(text)return[{about_text:text,link:safeLink(link.split("?")[0]),source:"medlineplus"},a[1]];}}
    return[null,a[1]];});}
var MEDICAL=/medicat|drug|vitamin|supplement|antibiotic|hormone|vaccine|analgesic|antihistamin|inhibitor|agonist|antagonist|steroid|pharmac|used to treat|treatment of|mineral/i;
function wiki(name){return getJSON("https://en.wikipedia.org/api/rest_v1/page/summary/"+encodeURIComponent(name.charAt(0).toUpperCase()+name.slice(1).replace(/ /g,"_"))).then(function(a){
    var d=a[0];if(!d||d.type!=="standard")return[null,a[1]];var text=d.extract||"";
    if(!text||!MEDICAL.test((d.description||"")+" "+text.slice(0,400)))return[null,a[1]];
    return[{about_text:text,link:safeLink(((d.content_urls||{}).desktop||{}).page),source:"wikipedia"},a[1]];});}
var SOURCES=[fda("HUMAN PRESCRIPTION DRUG"),fda("HUMAN OTC DRUG"),medline,wiki];  // best first
function merge(rx,otc,med,wk){   // one label supplies every FDA section; About: MedlinePlus, else Wikipedia (as DrugInfoFetcher._merge)
  var fd=(rx&&rx.oral?rx:null)||(otc&&otc.oral?otc:null)||rx||otc,sections={},sources={},links={},m={},about=med||wk;
  if(fd){Object.keys(fd.sections).forEach(function(k){sections[k]=fd.sections[k];sources[k]="fda";});m.fda=fd.fda;if(fd.link)links.fda=fd.link;}
  if(about){sections.about_text=about.about_text;sources.about_text=about.source;if(about.link)links[about.source]=about.link;}
  if(!Object.keys(sections).length)return null;
  m.sections=sections;m.sources=sources;m.links=links;return m;}
function nowSec(){return Math.floor(Date.now()/1000);}
function newEntry(name,m,retry){var now=nowSec(),e={v:INFO_CFG.version,t:now,fetched:new Date(now*1000).toISOString().slice(0,10),about:name};
  Object.keys(m).forEach(function(k){e[k]=m[k];});if(retry)e.retry=true;return e;}
function validEntry(h){return!!h&&typeof h==="object"&&!Array.isArray(h)&&h.v===INFO_CFG.version&&typeof h.t==="number"&&(!!h.none||(!!h.sections&&typeof h.sections==="object"));}
function fresh(h,now){return Math.max(0,now-h.t)/86400<((h.none||h.retry)?INFO_CFG.miss_retry_days:INFO_CFG.max_age_days);}
function readCache(gkey){try{var h=JSON.parse(localStorage.getItem(ICACHE+gkey));return validEntry(h)?h:null;}catch(e){return null;}}
function dropKey(k){try{localStorage.removeItem(k);}catch(e){}}
function pruneCache(){   // forget old-version entries, keep the newest max_entries; returns [[key,t]] newest first
  var rows=[],ks=[],i,k;try{for(i=0;i<localStorage.length;i++){k=localStorage.key(i);if(k&&k.indexOf(ICACHE)===0)ks.push(k);}}catch(e){}
  ks.forEach(function(k){var h=null;try{h=JSON.parse(localStorage.getItem(k));}catch(e){}if(validEntry(h))rows.push([k,h.t]);else dropKey(k);});
  rows.sort(function(a,b){return b[1]-a[1];});rows.slice(INFO_CFG.max_entries).forEach(function(r){dropKey(r[0]);});return rows.slice(0,INFO_CFG.max_entries);}
function storeCache(gkey,entry){var e={},val;INFO_CFG.cache_keys.forEach(function(k){if(k in entry)e[k]=entry[k];});val=JSON.stringify(e);
  try{localStorage.setItem(ICACHE+gkey,val);}catch(x){var rows=pruneCache().reverse();   // quota: drop the oldest half, try once more
    rows.slice(0,Math.ceil(rows.length/2)).forEach(function(r){dropKey(r[0]);});try{localStorage.setItem(ICACHE+gkey,val);}catch(z){}}
  pruneCache();}
function onlineInfo(gkey){   // [new cache entry or null, whether a service answered]
  var names=infoCandidates(gkey),deadline=Date.now()+15000,reached=false,fallback=null,i=0;
  function next(){
    if(i>=names.length||Date.now()>deadline)return Promise.resolve([fallback,reached]);
    var name=names[i++];
    return Promise.all(SOURCES.map(function(s){return s(name).catch(function(){return[null,false];});})).then(function(ans){
      ans.forEach(function(a){if(a[1])reached=true;});
      var m=merge(ans[0][0],ans[1][0],ans[2][0],ans[3][0]);if(!m)return next();
      var e=newEntry(name,m,!ans.every(function(a){return a[1];}));
      if(ans[0][0]||ans[1][0]||ans[2][0])return[e,reached];
      fallback=fallback||e;return next();});}   // Wikipedia alone: only if no other name finds a label or MedlinePlus
  return next();}
function lookupInfo(gkey){   // -> [cache entry or null, "ok" | "offline" | "none"] (as DrugInfoFetcher._lookup)
  var hit=readCache(gkey),now=nowSec();
  if(hit&&fresh(hit,now))return Promise.resolve(hit.none?[null,"none"]:[hit,"ok"]);
  return onlineInfo(gkey).then(function(r){
    if(r[0]){storeCache(gkey,r[0]);return[r[0],"ok"];}
    if(hit&&!hit.none)return[hit,"ok"];   // could not refresh: keep the old answer and its date
    if(r[1]){storeCache(gkey,{v:INFO_CFG.version,t:now,none:true});return[null,"none"];}
    return[null,hit?"none":"offline"];});}
function composeInfo(gkey,entry,status){   // as DrugInfoFetcher.fetch: curated uses / side effects are added here, never cached
  var info={gkey:gkey,status:status,about:null,fda:null,fetched:null,retry:false,sources:{},links:{}},allowed={},cur=DB.INFO[gkey];
  INFO_SECTIONS.concat(INFO_AGE_SECTIONS).forEach(function(p){allowed[p[1]]=true;info[p[1]]=null;});
  if(entry){var s=entry.sections&&typeof entry.sections==="object"?entry.sections:{},so=entry.sources&&typeof entry.sources==="object"?entry.sources:{};
    Object.keys(s).forEach(function(k){if(allowed[k]&&typeof s[k]==="string"&&s[k]){info[k]=s[k];info.sources[k]=so[k];}});
    if(entry.links&&typeof entry.links==="object")Object.keys(entry.links).forEach(function(k){if(typeof entry.links[k]==="string")info.links[k]=safeLink(entry.links[k]);});
    if(entry.fda&&typeof entry.fda==="object")info.fda=entry.fda;
    info.about=entry.about||null;info.fetched=entry.fetched||null;info.retry=!!entry.retry;}
  if(cur)["uses","side_effects"].forEach(function(k){if(cur[k]){info[k]=cur[k];info.sources[k]="curated";}});
  return info;}
function sourceLine(info,key){var src=info.sources[key],f=info.fda||{},line;   // as main.source_line
  if(!Object.prototype.hasOwnProperty.call(INFO_SOURCES,src))return"";
  line="Source: "+INFO_SOURCES[src];
  if(src==="fda"&&f.name){line+=" - label for "+f.name+(f.route?" ("+f.route+")":"");if(f.date)line+="; label dated "+f.date;}
  if(src!=="curated"&&info.fetched)line+="; retrieved "+info.fetched;
  return line;}
function infoView(info,generic,orig){   // as main.info_view
  var sections=[],preg=null,age=[],notes=[],links=[],srcs=info.sources||{},hasLabel=Object.keys(srcs).some(function(k){return srcs[k]==="fda";}),about=info.about,
    route=(info.fda||{}).route,words=orig&&Object.prototype.hasOwnProperty.call(FORM_ROUTE_WORDS,orig.form)?FORM_ROUTE_WORDS[orig.form]:null;
  INFO_SECTIONS.forEach(function(p){var text=info[p[1]];
    if(p[1]!=="pregnancy"){if(text)sections.push([p[0],text,sourceLine(info,p[1])]);}
    else if(text)preg=[p[0],text,sourceLine(info,p[1]),true];
    else preg=[p[0],INFO_TEXT.pregnancy_reminder,INFO_TEXT.pregnancy_reminder_label,false];});
  INFO_AGE_SECTIONS.forEach(function(p){if(info[p[1]])age.push([p[0],info[p[1]],sourceLine(info,p[1]),p[2]]);});
  if(info.status==="offline")notes.push(INFO_TEXT.offline);
  else if(!hasLabel)notes.push(sections.length?INFO_TEXT.no_label:INFO_TEXT.none);
  if(about){
    if((info.gkey||"").indexOf("/")>=0&&about.indexOf(" and ")<0)notes.push(INFO_TEXT.combo.replace("{name}",function(){return about;}));
    else if(about.toLowerCase()!==String(generic).toLowerCase())notes.push(INFO_TEXT.shown_for.replace("{name}",function(){return about;}));}
  if(hasLabel&&route&&words&&!words.some(function(w){return route.indexOf(w)>=0;}))
    notes.push(INFO_TEXT.route_mismatch.replace("{route}",function(){return route;}).replace("{form}",function(){return orig.form.toLowerCase();}));
  Object.keys(FDA_CFG.link_labels).forEach(function(k){var u=safeLink((info.links||{})[k]);if(u)links.push([FDA_CFG.link_labels[k],u]);});
  return{sections:sections,pregnancy:preg,age:age,notes:notes,links:links};}
var KEY_SECTIONS=__INFO_KEY__;   // shown first, as points (as the web page)
function cpLen(s){return s.replace(/[\uD800-\uDBFF][\uDC00-\uDFFF]/g,"_").length;}   // code points, as Python len()
function asPoints(text){   // as main.as_points: [[heading or "", [points]]]
  var g=[["",[],false]];
  String(text||"").split("\n").forEach(function(raw){
    var b=/^\s*[-*\u2022]/.test(raw),l=raw.replace(/^\s*[-*\u2022]\s*/,"").trim(),cur=g[g.length-1];
    if(!l)return;
    if(l.slice(-1)===":"&&cpLen(l)<=80){g.push([l.slice(0,-1),[],false]);return;}
    if(!b&&cur[0]&&cur[2]){cur=["",[],false];g.push(cur);}
    (cpLen(l)>200?l.replace(/([.!?])\s+(?=[A-Z(])/g,"$1\n").split("\n"):[l]).forEach(function(s){if(s.trim())cur[1].push(s);});
    if(b)cur[2]=true;});
  return g.filter(function(x){return x[0]||x[1].length;}).map(function(x){return[x[0],x[1]];});}
function keyHtml(res,info){
  var ks=infoView(info,res.generic,res.orig).sections.filter(function(p){return KEY_SECTIONS.indexOf(p[0])>=0;});
  return'<div id="dkey">'+ks.map(function(p){
    var h='<div class="kc'+(p[0]==="Uses"?"":" ks")+'"><h3>'+esc(p[0])+'<small>'+esc(res.generic)+'</small></h3>';
    asPoints(p[1]).forEach(function(g){if(g[0])h+='<p class="ph">'+esc(g[0])+'</p>';
      if(g[1].length)h+='<ul class="pts">'+g[1].map(function(s){return'<li>'+esc(s)+'</li>';}).join("")+'</ul>';});
    return h+'<div class="sr">'+esc(p[2])+'</div></div>';}).join("")+'</div>';}
function infoHtml(res,info,pending){
  var v=infoView(info,res.generic,res.orig),h='<div class="dc" id="dinfo"><h3>More about '+esc(res.generic)+'</h3>';
  function sec(p,attr){return'<div class="ds"'+(attr||"")+'><div class="lb">'+esc(p[0])+'</div><div class="tx">'+esc(p[1])+'</div><div class="sr">'+esc(p[2])+'</div></div>';}
  v.sections.forEach(function(p){if(KEY_SECTIONS.indexOf(p[0])<0)h+=sec(p);});
  if(v.pregnancy)h+=sec(v.pregnancy);
  v.age.forEach(function(p){h+=sec(p,' data-age-info="'+esc(p[3])+'" hidden');});
  (pending?[INFO_TEXT.loading]:v.notes).forEach(function(n){h+='<div class="ds src">'+esc(n)+'</div>';});
  return h+'<div class="ds src">'+v.links.map(function(l){return'<a href="'+esc(l[1])+'" style="color:inherit">'+esc(l[0])+'</a> &bull; ';}).join("")+esc(SAFETY_NOTE)+'</div></div>';}
function curInfo(res){   // [info, pending]: curated text at once, label text when the lookup is done
  var d=INFOMEM.get(res.gkey);
  return d?[d,false]:[composeInfo(res.gkey,null,"pending"),true];
}
function fillInfo(res){
  if(INFOMEM.has(res.gkey))return;
  lookupInfo(res.gkey).then(function(r){
    var info=composeInfo(res.gkey,r[0],r[1]);
    if(r[1]!=="offline")INFOMEM.set(res.gkey,info);
    var el=document.getElementById("dinfo"),ek=document.getElementById("dkey");if(!el||!CUR||CUR.gkey!==res.gkey)return;
    el.outerHTML=infoHtml(res,info,false);if(ek)ek.outerHTML=keyHtml(res,info);if(window.AltMedProfile)AltMedProfile.decorate(document.getElementById("res"));
  });
}
function render(res,view){
  var bs=res.brands,hp=res.hp,pl=LABELS.popular[DB.cc]||LABELS.popular["*"],ul=res.saveUnit||"unit";
  var tg=bs.map(function(b){return{b:b,t:res.orig?(res.exSet.has(b)?"exact":"comparable"):null};}),pop=tg.filter(function(x){return x.b.pop;}),rows;
  if(view==="popular"&&pop.length)rows=pop.slice(0,5);else if(view==="all")rows=tg;else{view="cheapest";rows=tg.slice(0,10);}
  var ci=curInfo(res),h=keyHtml(res,ci[0])+'<div class="card"><div class="ch"><h2>'+esc(res.generic)+'</h2>';
  if(res.orig){var o=res.orig;h+='<div class="yo">You searched: <b>'+esc(o.brand)+'</b> ('+esc([o.str,o.pack,o.form].filter(Boolean).join(", "))+') &ndash; '+(res.op?money(res.op):"price not listed")+(o.st===1?" &bull; currently out of stock":"")+'</div>';}
  var what=[res.strength,res.form,LABELS.release[res.rel],LABELS.route[res.route],res.salt].filter(Boolean).join(" ");
  h+='<div class="meta">'+bs.length+' alternatives'+(what?' ('+esc(what)+')':'')+(res.oosHidden?' &bull; '+res.oosHidden+' out-of-stock hidden &bull; '+res.total+' brands in total':'')
    +(res.allOos?' &bull; All alternatives are marked out of stock by the pharmacy - shown anyway':'')
    +(res.compHidden>0?' &bull; '+res.compHidden+' other strengths hidden - search the name without the strength to see them':'')+(hp?' &bull; '+money(res.min)+' - '+money(res.max):'')+'</div></div>';
  if(res.notice){h+='<div class="nt">"'+esc(res.notice.matched)+'" is an '+esc(LABELS.release[res.rel]||"extended/delayed release")+' product, and no plain "'+esc(LASTQ)+'" tablet was found. Standard-release products of this name: '
    +res.notice.standard.map(function(n){return'<a href="#" data-q="'+esc(n)+'" style="color:inherit;font-weight:700;margin-right:8px">'+esc(n)+'</a>';}).join("")+'</div>';}
  if(res.save)h+='<div class="sv"><strong>Save '+money2(res.spu)+' per '+esc(ul)+' ('+res.pct.toFixed(1)+'% less)</strong>'+(res.saveUnits>1?'<p>= '+money2(res.save)+' for your pack of '+res.saveUnits+' '+esc(ul)+'s</p>':'')
    +'<p>Cheapest exact match'+(res.basis?' ('+esc(res.basis)+')':'')+': <b>'+esc(res.cheapest.brand)+'</b>'+(res.cheapest.pack?' ('+esc(res.cheapest.pack)+')':'')+' at '+money(res.cheapest.price)+' ('+money2(res.cheapest.up)+' / '+esc(LABELS.units[res.cheapest.form]||"unit")+')</p></div>';
  else if(res.orig&&res.reason&&LABELS.reasons[res.reason])h+='<div class="nt">'+esc(LABELS.reasons[res.reason])+'</div>';
  h+='<div class="tw"><table><thead><tr><th>#</th><th>Brand</th><th>Strength / Pack</th>'+(hp?'<th style="text-align:right">Price</th>':'')+'</tr></thead><tbody>';
  var last=null;
  rows.forEach(function(x,k){var b=x.b,mine=res.orig&&b===res.orig;
    if(x.t&&x.t!==last){last=x.t;h+='<tr><td class="thd" colspan="'+(hp?4:3)+'">'+(x.t==="exact"?'Exact match - same ingredients, strength, form, release and route':'Comparable - check with a pharmacist: same ingredients, form, release and route, but a different or unlisted strength')+'</td></tr>';}
    h+='<tr'+(mine?' class="hl"':'')+'><td style="color:var(--rk);font-weight:600">'+(k+1)+'</td><td><span class="bn">'+esc(b.brand)+'</span>'+(mine?'<span class="tag to">Yours</span>':'')+(b===res.cheapest&&res.save?'<span class="tag tb">Best</span>':'')+(b.off?'<span class="tag tof">Official price</span>':'')
      +(b.pf?'<span class="tag twn" title="This unit price is more than 10 times away from the median of the same product (same ingredients, strength, form) in this data, so it may be a data error. It is never chosen as the cheapest.">Price may be wrong</span>':'')
      +(!res.allListed&&LABELS.status[STNAME[b.st]]?'<span class="tag tof">'+esc(LABELS.status[STNAME[b.st]])+'</span>':'')+'<div class="mf">'+esc(b.mfr||"-")+'</div></td><td class="mf">'+esc([b.str,b.pack].filter(Boolean).join(" • ")||"-")+'<br>'+esc([b.form,b.rel,b.route].filter(Boolean).join(' · '))+'</td>';
    if(hp){h+='<td class="pr">'+money(b.price);
      if(b.price&&LABELS.units[b.form]&&(b.up===null||b.units!==1))h+='<div class="up">'+(b.up!==null?money2(b.up)+' / '+esc(LABELS.units[b.form]):'pack size not read')+'</div>';
      if(x.t==="exact"&&res.orig&&res.orig.up!==null&&!res.orig.pf&&b.up!==null&&!b.pf&&b.up<res.orig.up)h+='<span style="display:block;color:var(--sc);font-size:11px;font-weight:400">Save '+money2(res.orig.up-b.up)+' / unit</span>';
      h+='</td>';}
    h+='</tr>';});
  h+='</tbody></table></div><div class="vb"><button class="vbn'+(view==="cheapest"?" act":"")+'" data-v="cheapest">'+(hp?"Top 10 cheapest":"First 10")+'</button>';
  if(pop.length)h+='<button class="vbn'+(view==="popular"?" act":"")+'" data-v="popular" title="'+esc(pl[1])+'">'+esc(pl[0])+'</button>';
  h+='<button class="vbn'+(view==="all"?" act":"")+'" data-v="all">All '+bs.length+'</button></div>';
  h+='<div class="nt">'+(hp?'Prices are per '+esc(DB.per)+'. Unit price = pack price &divide; tablets/capsules or ml read from the pack size; rows whose pack size could not be read are listed after, by pack price.'+(res.allListed?' '+esc(LABELS.nostatus):''):'Prices are not available for '+esc(DB.name)+' in this dataset &ndash; brands are listed by name, major manufacturers first.')+'</div><div data-age-note></div></div>';
  h+=infoHtml(res,ci[0],ci[1]);
  var co=document.getElementById("res");co.innerHTML=h;if(window.AltMedProfile)AltMedProfile.decorate(co);
  fillInfo(res);
}
function run(q){
  var er=document.getElementById("er"),res=document.getElementById("res");
  q=String(q||"").trim();if(!q)return;
  document.getElementById("si").value=q;LASTQ=q;
  if(!window.ALTMED_CURRENT_COUNTRY){var cs=document.getElementById("cs");cs.classList.add("bad");cs.focus();
    er.textContent="Please select your country first, then search for the medicine.";er.style.display="block";return;}
  if(!DB||LOADING){PENDING=q;return;}
  er.style.display="none";document.getElementById("em").style.display="none";res.innerHTML="";
  CUR=search(q);
  if(!CUR){var s=suggestions(q,5);
    er.innerHTML='No medicine found matching "'+esc(q)+'" in '+esc(DB.name)+(s.length?'<br>Did you mean: '+s.map(function(n){return'<a href="#" data-q="'+esc(n)+'">'+esc(n)+'</a>';}).join(""):"");
    er.style.display="block";return;}
  render(CUR,"cheapest");window.scrollTo(0,0);
}

function setCountry(cc){
  if(!CTRY.some(function(c){return c[0]===cc;}))return Promise.resolve();
  var cs=document.getElementById("cs");cs.value=cc;cs.classList.remove("bad");
  window.ALTMED_CURRENT_COUNTRY=cc;
  document.getElementById("si").placeholder="Brand or generic name...";document.getElementById("st").classList.remove("need");
  document.getElementById("er").style.display="none";
  var nm=CTRY.filter(function(c){return c[0]===cc;})[0][1];
  document.getElementById("emh").textContent="Search for any medicine in "+nm;
  document.getElementById("emp").textContent="Enter a brand or generic name to find alternatives with the same active ingredients. You can change the country any time.";
  var ex=document.getElementById("ex");ex.innerHTML="<span>Try:</span>"+(EXAMPLES[cc]||["Paracetamol","Ibuprofen"]).map(function(e){return'<button type="button" data-q="'+esc(e)+'">'+esc(e)+'</button>';}).join("");
  if(DB&&DB.cc===cc&&!LOADING)return Promise.resolve();
  var st=document.getElementById("st"),name=CTRY.filter(function(c){return c[0]===cc;})[0][1];
  LOADING=cc;st.textContent="Loading medicines for "+name+"...";
  return fetch("data/"+cc+".json").then(function(r){if(!r.ok)throw new Error("HTTP "+r.status);return r.json();}).then(function(d){
    if(LOADING!==cc)return;
    DB=null;DB=buildDB(d);LOADING=null;
    st.textContent=DB.name+": "+DB.count.toLocaleString("en-US")+" medicines • "+DB.makers.toLocaleString("en-US")+" manufacturers • "+DB.GENS.length.toLocaleString("en-US")+" active ingredients";
    var q=PENDING||LASTQ;PENDING=null;
    if(q)run(q);
  }).catch(function(e){if(LOADING===cc){LOADING=null;st.textContent="Could not load the medicine list ("+e.message+").";}});
}

document.getElementById("cs").innerHTML='<option value="" disabled selected>Select your country</option>'+CTRY.map(function(c){return'<option value="'+c[0]+'">'+esc(c[1])+'</option>';}).join("");
document.getElementById("cs").addEventListener("change",function(){var cc=this.value;if(window.AltMedProfile)AltMedProfile.setCountry(cc);setCountry(cc);});
document.addEventListener("altmed-profile",function(e){var cc=e.detail&&e.detail.country;if(cc&&cc!==window.ALTMED_CURRENT_COUNTRY)setCountry(cc);});
document.getElementById("sf").addEventListener("submit",function(e){e.preventDefault();var si=document.getElementById("si");run(si.value);si.blur();});
document.addEventListener("click",function(e){var t=e.target.closest("[data-q],[data-v]");if(!t)return;e.preventDefault();if(t.hasAttribute("data-q"))run(t.getAttribute("data-q"));else if(CUR)render(CUR,t.getAttribute("data-v"));});
function setTheme(dk){document.documentElement.classList.toggle("dark",dk);document.getElementById("tt").textContent=dk?"Light":"Dark";}
document.getElementById("tt").addEventListener("click",function(){var dk=!document.documentElement.classList.contains("dark");setTheme(dk);try{localStorage.setItem("t",dk?"d":"l");}catch(x){}});
var sv=null;try{sv=localStorage.getItem("t");}catch(x){}
setTheme(sv==="d"||(!sv&&window.matchMedia&&window.matchMedia("(prefers-color-scheme: dark)").matches));

var prof=window.AltMedProfile&&AltMedProfile.get();   // the country the user chose before (none on first use)
var start=prof&&prof.country&&CTRY.some(function(c){return c[0]===prof.country;})?prof.country:null;
var ready=start?setCountry(start):Promise.resolve();
window.AltMed={search:search,match:match,suggestions:suggestions,norm:norm,setCountry:setCountry,ready:function(){return ready;},db:function(){return DB;},asPoints:asPoints,keyHtml:keyHtml,infoHtml:infoHtml};
})();
</script>
</body>
</html>"""


def js(v):
    return json.dumps(v, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")


def page_html(countries):
    """The app page (index.html) for these countries."""
    with open(os.path.join(BASE, "static", "profile.js"), encoding="utf-8") as f:
        profile_js = f.read().replace("</", "<\\/")
    meta = [[cc, COUNTRIES[cc]["name"], COUNTRIES[cc]["currency"], COUNTRIES[cc].get("per", "pack")]
            for cc in countries]
    norm = {"salts": sorted(_SALTS), "minerals": sorted(_MINERALS), "synonyms": SYNONYMS,
            "keep": {k: list(v) for k, v in _KEEP_SALTS.items()}}
    labels = {"release": RELEASE_LABELS, "route": ROUTE_LABELS, "status": STATUS_LABELS, "units": UNIT_LABELS,
              "popular": {k: list(v) for k, v in POPULAR_LABELS.items()}, "reasons": NO_SAVING_REASONS,
              "nostatus": NO_STATUS_NOTE}
    return (HTML.replace("__CSS__", CSS).replace("__PROFILE_JS__", profile_js)
            .replace("__COUNTRY_PAIRS__", js([[c[0], c[1]] for c in meta]))
            .replace("__COUNTRIES__", js(meta)).replace("__EXAMPLES__", js(EXAMPLES)).replace("__NORM__", js(norm)).replace("__LABELS__", js(labels)).replace("__STATUS__", js(STATUS))
            .replace("__NCOUNTRIES__", str(len(countries))).replace("__INFO_SECTIONS__", js(INFO_SECTIONS))
            .replace("__INFO_SOURCES__", js(INFO_SOURCES)).replace("__NAME_MAP__", js(NAME_MAP))
            .replace("__INFO_AGE__", js(INFO_AGE_SECTIONS)).replace("__INFO_KEY__", js(INFO_KEY_SECTIONS)).replace("__INFO_TEXT__", js(INFO_TEXT))
            .replace("__INFO_CFG__", js(INFO_CFG)).replace("__FDA_CFG__", js(FDA_CFG))
            .replace("__FORM_ROUTE__", js(FORM_ROUTE_WORDS)).replace("__SAFETY_HTML__", html.escape(SAFETY_NOTE))
            .replace("__SAFETY__", js(SAFETY_NOTE)))


def build():
    countries = available_countries()
    if not countries:
        sys.exit("No data/<CC>.csv files - run build_data.py first.")
    html = page_html(countries)
    for out_dir in OUTPUT_DIRS:
        data_dir = os.path.join(out_dir, "data")
        if os.path.isdir(data_dir):
            shutil.rmtree(data_dir)   # drop countries that no longer exist
        os.makedirs(data_dir)
        with open(os.path.join(out_dir, "index.html"), "w", encoding="utf-8", newline="\n") as f:
            f.write(html)
    print(f"index.html: {len(html.encode('utf-8')):,} bytes")

    total = 0
    for cc in countries:
        data, mf = export_country(cc)
        payload = js(data)
        for out_dir in OUTPUT_DIRS:
            with open(os.path.join(out_dir, "data", f"{cc}.json"), "w", encoding="utf-8", newline="\n") as f:
                f.write(payload)
        total += len(mf.records)
        print(f"  {cc} {COUNTRIES[cc]['name']:<14} {len(mf.records):>8,} medicines  {len(data['G']):>7,} generics  "
              f"{len(payload.encode('utf-8')) / 1e6:6.1f} MB")
    print(f"Total: {total:,} medicines in {len(countries)} countries -> {', '.join(OUTPUT_DIRS)}")


if __name__ == "__main__":
    build()
