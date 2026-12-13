"""Potensic SRT -> standalone, editable Fusion compositions. No Resolve API needed."""
from __future__ import annotations
import bisect, csv, hashlib, json, math, os, re, struct, sys, threading, time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from PIL import Image, ImageDraw, ImageFont, ImageTk

HOME = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).parent
CYAN=(.13,.91,.85,1); WHITE=(.93,.97,1,1); MUTED=(.5,.66,.7,1)

@dataclass
class Sample:
    t: float; end: float; h: float; d: float; ds: float; hs: float; lon: float; lat: float
    @property
    def valid(self):
        return -180 <= self.lon <= 180 and -85 <= self.lat <= 85 and (abs(self.lon)>1e-8 or abs(self.lat)>1e-8)

def parse_srt(path):
    raw=Path(path).read_bytes()
    try: text=raw.decode('utf-8-sig')
    except UnicodeDecodeError: text=raw.decode('cp1252')
    def seconds(v):
        h,m,s,ms=map(int,re.split('[:,.]',v));return h*3600+m*60+s+ms/1000
    samples=[]; skipped=0
    for block in re.split(r'\r?\n\s*\r?\n',text.strip()):
        stamp=re.search(r'(\d{2}:\d{2}:\d{2}[,.]\d{3})\s*-->\s*(\d{2}:\d{2}:\d{2}[,.]\d{3})',block)
        if not stamp: continue
        vals={k:float(v) for k,v in re.findall(r'\b(H|D|HS|DS):\s*([-+]?\d+(?:\.\d+)?)',block)}
        gps=re.search(r'GPS:\s*\(\s*([-+\d.]+)\s*,\s*([-+\d.]+)\s*\)',block)
        if not {'H','D','HS','DS'} <= vals.keys(): skipped+=1;continue
        start,end=map(seconds,stamp.groups())
        if end<=start: raise ValueError('Hay un intervalo SRT con duración inválida.')
        lon,lat=map(float,gps.groups()) if gps else (0.,0.)
        s=Sample(start,end,vals['H'],vals['D'],vals['DS'],vals['HS'],lon,lat)
        if not all(math.isfinite(x) for x in vars(s).values()): raise ValueError('El SRT contiene valores no finitos.')
        samples.append(s)
    if not samples: raise ValueError('No se encontró telemetría Potensic (H, D, HS y DS).')
    samples.sort(key=lambda s:s.t)
    if len({s.t for s in samples})!=len(samples): raise ValueError('El SRT tiene tiempos duplicados.')
    return samples,skipped

def mp4_info(path):
    """Read ISO BMFF video timing without loading the movie or launching software."""
    with open(path,'rb') as f:
        def atoms(start,end):
            pos=start
            while pos+8<=end:
                f.seek(pos); size,kind=struct.unpack('>I4s',f.read(8));header=8
                if size==1: size=struct.unpack('>Q',f.read(8))[0];header=16
                if size==0:size=end-pos
                if size<header or pos+size>end:break
                yield kind,pos+header,pos+size
                pos+=size
        def children(a,b):return {k:(x,y) for k,x,y in atoms(a,b)}
        size=os.fstat(f.fileno()).st_size
        top=children(0,size)
        if b'moov' not in top:raise ValueError('El MP4 no contiene moov.')
        for kind,a,b in atoms(*top[b'moov']):
            if kind!=b'trak':continue
            tr=children(a,b)
            if b'mdia' not in tr:continue
            md=children(*tr[b'mdia']);ha,hb=md.get(b'hdlr',(0,0));f.seek(ha+8)
            if f.read(4)!=b'vide':continue
            ma,mb=md[b'mdhd'];f.seek(ma);version=f.read(1)[0]
            f.seek(ma+(20 if version==1 else 12));scale=struct.unpack('>I',f.read(4))[0]
            duration=struct.unpack('>Q' if version==1 else '>I',f.read(8 if version==1 else 4))[0]
            st=children(*children(*md[b'minf'])[b'stbl'])
            sa,sb=st[b'stts'];f.seek(sa+4);count=struct.unpack('>I',f.read(4))[0]
            frames=ticks=0;deltas={}
            for _ in range(count):
                n,delta=struct.unpack('>II',f.read(8));frames+=n;ticks+=n*delta;deltas[delta]=deltas.get(delta,0)+n
            ta,tb=tr[b'tkhd'];f.seek(tb-8);w,h=struct.unpack('>II',f.read(8))
            nominal=scale/max(deltas,key=deltas.get)
            standards=(24,25,30,50,60,120,240,24000/1001,30000/1001,60000/1001)
            fps=min(standards,key=lambda v:abs(v-nominal))
            if abs(fps-nominal)/nominal>.002:fps=nominal
            if not 1<=fps<=240:raise ValueError('FPS fuera de rango.')
            # Potensic timestamps drift slightly from nominal 30 fps. Cover the
            # complete presentation; the importer uses Resolve's frame count.
            return dict(frames=math.ceil(ticks/scale*fps),fps=fps,width=w//65536,height=h//65536,duration=ticks/scale,sample_count=frames)
    raise ValueError('No se encontró una pista de video compatible.')

def video_for(srt):
    for ext in ('.MP4','.mp4','.MOV','.mov'):
        p=Path(srt).with_suffix(ext)
        if p.exists():return p
    return None

def q(s):return json.dumps(str(s),ensure_ascii=False)
def num(x):return format(float(x),'.12g')
def inp(value):return 'Input { Value = '+value+', }'
def ref(name,port='Output'):return 'Input { SourceOp = '+q(name)+', Source = '+q(port)+', }'
def point(x,y):return '{'+num(x)+','+num(y)+'}'
def expr(s):return 'Input { Expression = '+q(s)+', }'

class Graph:
    def __init__(self,frames,fps,width,height):
        self.frames=frames;self.fps=fps;self.w=width;self.h=height;self.nodes=[];self.layer=None;self.serial=0
    def add(self,name,kind,inputs=None,extra=''):
        ins=','.join(k+' = '+v for k,v in (inputs or {}).items())
        body=('Inputs = {'+ins+'},' if inputs is not None else '')+extra
        self.nodes.append(name+' = '+kind+' {'+body+' ViewInfo = OperatorInfo { Pos = {'+str((len(self.nodes)%8)*160)+','+str((len(self.nodes)//8)*110)+'} }, }')
        return name
    def background(self,name,color,mask=None):
        ins={'UseFrameFormatSettings':inp('0'),'Width':inp(str(self.w)),'Height':inp(str(self.h)), 'GlobalOut':inp(str(self.frames-1))}
        for key,v in zip(('TopLeftRed','TopLeftGreen','TopLeftBlue','TopLeftAlpha'),color):ins[key]=inp(num(v))
        if mask:ins['EffectMask']=ref(mask,'Mask')
        return self.add(name,'Background',ins)
    def push(self,name):
        if self.layer is None:self.layer=name
        else:
            self.serial+=1
            self.layer=self.add('MergeLayer'+str(self.serial),'Merge',{'Background':ref(self.layer),'Foreground':ref(name),'PerformDepthMerge':inp('0')})
        return self.layer
    def rect(self,name,x,y,w,h,color):
        m=self.add(name+'Shape','RectangleMask',{'Center':inp(point(x,y)),'Width':inp(num(w)),'Height':inp(num(h)),'CornerRadius':inp('.04'),'MaskWidth':inp(str(self.w)),'MaskHeight':inp(str(self.h))})
        return self.background(name,color,m)
    def text(self,name,value,x,y,size,color=WHITE,bold=False,expression=None):
        ins={'UseFrameFormatSettings':inp('0'),'Width':inp(str(self.w)),'Height':inp(str(self.h)),'GlobalOut':inp(str(self.frames-1)), 'Center':inp(point(x,y)), 'StyledText':expr(expression) if expression else inp(q(value)), 'Font':inp(q('Bahnschrift')), 'Style':inp(q('Bold' if bold else 'Regular')),'Size':inp(num(size)), 'VerticalJustificationNew':inp('3'),'HorizontalJustificationNew':inp('3')}
        for key,v in zip(('Red1','Green1','Blue1','Alpha1'),color):ins[key]=inp(num(v))
        return self.add(name,'TextPlus',ins)
    def poly(self,name,pts,color,width=.0007,closed=False):
        if len(pts)<2:return None
        pts=','.join('{Linear=true,X='+num(x-.5)+',Y='+num(y-.5)+'}' for x,y in pts)
        m=self.add(name+'Path','PolylineMask',{'UseFrameFormatSettings':inp('0'),'MaskWidth':inp(str(self.w)),'MaskHeight':inp(str(self.h)), 'Solid':inp('0'),'BorderWidth':inp(num(width)), 'Polyline':inp('Polyline {Closed='+str(closed).lower()+',Points={'+pts+'}}')})
        return self.background(name,color,m)
    def telemetry(self,rows):
        fields=('h','d','ds','hs','lon','lat','valid')
        valid=[s for s in rows if s.valid];last=valid[0] if valid else rows[0]
        positions=[]
        for s in rows:
            if s.valid:last=s
            positions.append(last)
        links={}
        for j,field in enumerate(fields,1):
            name='TelemetryNumberIn'+str(j);keys=[]
            for i,s in enumerate(rows):
                frame=s.t*self.fps
                if field=='valid':
                    value=int(s.valid)
                    if i and value!=int(rows[i-1].valid):
                        keys.append((max(rows[i-1].t*self.fps,frame-.001),int(rows[i-1].valid)))
                else:value=getattr(positions[i] if field in ('lon','lat') else s,field)
                keys.append((frame,value))
            if keys[0][0]>0:keys.insert(0,(0,keys[0][1]))
            k=','.join('['+num(t)+']={'+num(v)+',Flags={Linear=true}}' for t,v in keys)
            self.add(name,'BezierSpline',None,'KeyFrames={'+k+'},')
            links['NumberIn'+str(j)]=ref(name,'Value')
        self.add('Telemetry','Custom',links)
    def save(self,path):
        self.add('MediaOut1','Saver',{'Index':inp(q('0')),'Input':ref(self.layer)})
        settings='Composition { CurrentTime=0, RenderRange={0,'+str(self.frames-1)+'}, GlobalRange={0,'+str(self.frames-1)+'}, HiQ=true, Tools={\n'+',\n'.join(self.nodes)+'\n}, Prefs={Comp={FrameFormat={Width='+str(self.w)+',Height='+str(self.h)+',Rate='+num(self.fps)+'},Unsorted={GlobalEnd='+str(self.frames-1)+'}}} }'
        Path(path).write_text(settings,encoding='utf-8')

class Projection:
    def __init__(self,rows,w,h):
        pts=[s for s in rows if s.valid]
        self.lon=(min(s.lon for s in pts)+max(s.lon for s in pts))/2 if pts else 0
        self.lat=(min(s.lat for s in pts)+max(s.lat for s in pts))/2 if pts else 0
        self.cos=max(.08,math.cos(math.radians(self.lat)))
        xr=(max(s.lon for s in pts)-min(s.lon for s in pts))*111320*self.cos if pts else 0
        yr=(max(s.lat for s in pts)-min(s.lat for s in pts))*111320 if pts else 0
        self.span=max(350,xr*1.4,yr*1.4*(.24*w)/(.31*h))
        self.sy=self.span*(.31*h)/(.24*w)
    def xy(self,lon,lat):return (.84+(lon-self.lon)*self.cos*111320/self.span*.24,.255+(lat-self.lat)*111320/self.sy*.31)
    def bbox(self):return (self.lat-self.sy/2/111320,self.lon-self.span/2/(111320*self.cos),self.lat+self.sy/2/111320,self.lon+self.span/2/(111320*self.cos))
    def expression(self):return 'Point(0.84+(Telemetry.NumberIn5-('+num(self.lon)+'))*'+num(self.cos*111320/self.span*.24)+',0.255+(Telemetry.NumberIn6-('+num(self.lat)+'))*'+num(111320/self.sy*.31)+')'

def cartography(proj,online=False):
    bbox=proj.bbox(); cache=HOME/'cache'; cache.mkdir(exist_ok=True)
    for f in cache.glob('*.json'):
        try:
            entry=json.loads(f.read_text(encoding='utf-8'));b=entry['bbox']
            if b[0]<=bbox[0] and b[1]<=bbox[1] and b[2]>=bbox[2] and b[3]>=bbox[3]:return entry['data'], 'Cartografía local en caché'
        except (ValueError,KeyError,OSError):pass
    if not online:return None,'Recorrido local: sin cartografía para esta zona'
    bounds=','.join(num(v) for v in bbox)
    query=f'[out:json][timeout:25];(way[highway]({bounds});way[building]({bounds});way[waterway]({bounds});way[natural=water]({bounds}););out geom;'
    req=Request('https://overpass-api.de/api/interpreter',data=urlencode({'data':query}).encode(),headers={'User-Agent':'PotensicResolveGenerator/1.0'})
    with urlopen(req,timeout=40) as response:data=json.load(response)
    if data.get('remark'):raise ValueError(data['remark'])
    key=hashlib.sha256(bounds.encode()).hexdigest()[:16]
    (cache/(key+'.json')).write_text(json.dumps({'bbox':bbox,'data':data}),encoding='utf-8')
    return data,'Cartografía OpenStreetMap descargada'

def build_hud(path,rows,info,units):
    g=Graph(info['frames'],info['fps'],info['width'],info['height']);g.telemetry(rows)
    g.push(g.background('Transparent',(0,0,0,0)))
    g.push(g.rect('GlassPanel',.292,.12,.49,.145,(.012,.027,.038,.86)))
    g.push(g.rect('Accent',.049,.12,.002,.108,CYAN))
    g.push(g.text('Brand','POTENSIC  /  ATOM 2   -   FLIGHT TELEMETRY',.292,.169,.0095,MUTED))
    for j,(x,label,ex,unit) in enumerate(zip((.125,.287,.45),('ALTURA','DISTANCIA','VELOCIDAD'),('Text(string.format("%.1f",Telemetry.NumberIn1))','Text(string.format("%.0f",Telemetry.NumberIn2))','Text(string.format("%.1f",Telemetry.NumberIn3'+('*3.6' if units=='km/h' else '')+'))'),('m','m',units)),1):
        g.push(g.text('Label'+str(j),label,x,.141,.010,MUTED))
        g.push(g.text('Value'+str(j),'0',x,.105,.031,WHITE,True,ex))
        g.push(g.text('Unit'+str(j),unit,x,.07,.0095,CYAN))
    g.push(g.rect('SpeedBar',.292,.05,.46,.0025,CYAN));g.save(path)

def build_map(path,rows,info,proj,osm):
    g=Graph(info['frames'],info['fps'],info['width'],info['height']);g.telemetry(rows)
    transparent=g.background('Transparent',(0,0,0,0));g.layer=transparent
    # Subtle grid is useful even when no public map data is available.
    for i in range(1,6):
        x=.72+i*.04;g.push(g.poly('GridV'+str(i),[(x,.10),(x,.41)],(.10,.20,.24,.7),.0002))
    for i in range(1,6):
        y=.10+i*.052;g.push(g.poly('GridH'+str(i),[(.72,y),(.96,y)],(.10,.20,.24,.7),.0002))
    if osm:
        for i,way in enumerate(osm.get('elements',[])):
            pts=[proj.xy(p['lon'],p['lat']) for p in way.get('geometry',[])];tags=way.get('tags',{})
            if len(pts)<2:continue
            color=(.30,.43,.46,.9) if 'highway' in tags else ((.08,.33,.45,.8) if 'waterway' in tags or tags.get('natural')=='water' else (.20,.31,.34,.8))
            g.push(g.poly('OSM'+str(i),pts,color,.0009 if 'highway' in tags else .00045,pts[0]==pts[-1]))
    segments=[];seg=[]
    for s in rows:
        if s.valid:seg.append(proj.xy(s.lon,s.lat))
        elif seg:segments.append(seg);seg=[]
    if seg:segments.append(seg)
    for i,seg in enumerate(segments):
        if len(seg)>1:g.push(g.poly('FlightPath'+str(i),seg,(.14,.65,.63,.75)))
    circ=g.add('DronePosition','EllipseMask',{'Center':expr(proj.expression()),'Width':inp('.0045'),'Height':inp(num(.0045*info['width']/info['height'])),'MaskWidth':inp(str(info['width'])),'MaskHeight':inp(str(info['height']))})
    g.push(g.background('DronePoint',CYAN,circ))
    art=g.layer
    zoom=g.add('MapZoom','Transform',{'Input':ref(art),'Pivot':inp(point(.84,.255)),'Size':inp('1')})
    panel=g.rect('MapGlass',.84,.255,.246,.372,(.01,.025,.035,.94))
    mask=g.add('MapBoundary','RectangleMask',{'Center':inp(point(.84,.255)),'Width':inp('.235'),'Height':inp('.31'),'MaskWidth':inp(str(info['width'])),'MaskHeight':inp(str(info['height']))})
    g.layer=g.add('ClipMap','Merge',{'Background':ref(panel),'Foreground':ref(zoom),'EffectMask':ref(mask,'Mask'),'Blend':expr('iif(Telemetry.NumberIn7>0.5,1,0)')})
    g.push(g.text('MapTitle','FLIGHT MAP' if osm else 'GPS ROUTE',.797,.425,.0095,WHITE,True))
    g.push(g.text('North','N  +',.932,.425,.0095,CYAN))
    g.push(g.text('Attribution','(c) OpenStreetMap contributors' if osm else 'RECORRIDO GPS / SIN CARTOGRAFIA',.84,.083,.0065,MUTED))
    scale=max(10,10**math.floor(math.log10(proj.span/7)))
    if proj.span/scale>20:scale*=5
    g.push(g.rect('ScaleLine',.775,.115,scale/proj.span*.24,.001,CYAN))
    g.push(g.text('ScaleLabel','',.775,.129,.0075,MUTED,expression='Text(string.format("%.0f m",'+num(scale)+'/MapZoom.Size))'))
    g.push(g.text('GPSStatus','',.875,.112,.0075,CYAN,expression='iif(Telemetry.NumberIn7<0.5,Text("GPS SIN SENAL"),Text("GPS TRACKING"))'))
    g.save(path)

def preview(path,rows,info,proj,osm,units,t=0):
    w,h=1280,720;im=Image.new('RGB',(w,h),(27,39,50));d=ImageDraw.Draw(im)
    # Preview uses the same layout and projection, over a neutral background.
    def font(px,bold=False):
        p=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'/('bahnschrift.ttf')
        try:return ImageFont.truetype(str(p),max(8,int(px)))
        except OSError:return ImageFont.load_default()
    def xy(x,y):return (x*w,(1-y)*h)
    def txt(s,x,y,size,color=(235,247,255),bold=False):d.text(xy(x,y),str(s),font=font(size*w,bold),fill=color,anchor='mm')
    def box(x,y,ww,hh,fill):d.rounded_rectangle(((x-ww/2)*w,(1-y-hh/2)*h,(x+ww/2)*w,(1-y+hh/2)*h),radius=5,fill=fill)
    ix=max(0,bisect.bisect_right([s.t for s in rows],t)-1);s=rows[ix]
    if ix+1<len(rows) and t>=s.t:
        nxt=rows[ix+1];a=min(1,max(0,(t-s.t)/(nxt.t-s.t)))
        def mix(k):return getattr(s,k)+(getattr(nxt,k)-getattr(s,k))*a
        s=Sample(t,s.end,mix('h'),mix('d'),mix('ds'),mix('hs'),mix('lon') if s.valid and nxt.valid else s.lon,mix('lat') if s.valid and nxt.valid else s.lat)
    cyan=(33,232,217);muted=(128,168,179)
    txt('VISTA PREVIA / FONDO DE REFERENCIA',.5,.94,.014,muted)
    box(.292,.12,.49,.145,(8,17,23));box(.049,.12,.002,.108,cyan)
    txt('POTENSIC / ATOM 2 - FLIGHT TELEMETRY',.292,.169,.0095,muted)
    for x,label,value,unit in zip((.125,.287,.45),('ALTURA','DISTANCIA','VELOCIDAD'),(f'{s.h:.1f}',f'{s.d:.0f}',f'{s.ds*(3.6 if units=="km/h" else 1):.1f}'),('m','m',units)):
        txt(label,x,.141,.01,muted);txt(value,x,.105,.031);txt(unit,x,.07,.0095,cyan)
    box(.292,.05,.46,.0025,cyan);box(.84,.255,.246,.372,(3,8,12))
    # Clip geographic art to the same rectangle as Fusion.
    art=Image.new('RGB',(w,h),(3,8,12));a=ImageDraw.Draw(art)
    if s.valid:
        for i in range(1,6):
            a.line([xy(.72+i*.04,.10),xy(.72+i*.04,.41)],fill=(24,45,50))
            a.line([xy(.72,.10+i*.052),xy(.96,.10+i*.052)],fill=(24,45,50))
        if osm:
            for way in osm.get('elements',[]):
                pts=[xy(*proj.xy(p['lon'],p['lat'])) for p in way.get('geometry',[])]
                if len(pts)>1:a.line(pts,fill=(77,110,117),width=2)
        seg=[]
        for v in rows:
            if v.valid:seg.append(xy(*proj.xy(v.lon,v.lat)))
            else:
                if len(seg)>1:a.line(seg,fill=(35,165,161),width=2)
                seg=[]
        if len(seg)>1:a.line(seg,fill=(35,165,161),width=2)
        x,y=xy(*proj.xy(s.lon,s.lat));a.ellipse((x-4,y-4,x+4,y+4),fill=cyan)
        bounds=(round(.7225*w),round((1-.41)*h),round(.9575*w),round((1-.10)*h));im.paste(art.crop(bounds),bounds[:2])
    txt('FLIGHT MAP' if osm else 'GPS ROUTE',.80,.425,.0095);txt('N +',.932,.425,.0095,cyan)
    txt('GPS TRACKING' if s.valid else 'GPS SIN SENAL',.84,.115,.008,cyan)
    txt('(c) OpenStreetMap contributors' if osm else 'RECORRIDO GPS',.84,.083,.0065,muted)
    txt(f'{t:.1f} s  /  {info["fps"]:.3f} fps',.5,.025,.011,muted)
    if path:im.save(path)
    return im

def lua_import(manifest):
    # Import is separate from offline generation; user chooses when to execute it.
    entries=[]
    for e in manifest:
        entries.append('{video='+q(e['video'] or '')+',hud='+q(e['hud'])+',map='+q(e['map'])+',frames='+str(e['frames'])+',fps='+num(e['fps'])+'}')
    return '''local r=resolve; assert(r,"Ejecutar desde la consola Lua de Resolve")
local p=assert(r:GetProjectManager():GetCurrentProject(),"Abrir un proyecto")
local mp=p:GetMediaPool()
local entries={'''+','.join(entries)+'''}
local fps=entries[1].fps
for _,e in ipairs(entries) do assert(math.abs(e.fps-fps)<0.001,"Importar por separado videos de distintos FPS") end
local imported={}
for _,e in ipairs(entries) do
  assert(e.video~="","Falta el MP4: seleccionar el video al generar o importar las composiciones manualmente")
  local a=mp:ImportMedia({e.video});assert(a and a[1],"No se pudo importar "..e.video);imported[#imported+1]=a[1]
end
local tl=assert(mp:CreateEmptyTimeline("Dron - Telemetria "..os.date("%Y%m%d %H%M%S")))
p:SetCurrentTimeline(tl)
tl:SetSetting("useCustomSettings","1")
assert(tl:SetSetting("timelineFrameRate",tostring(fps)),"No se pudo configurar FPS")
tl:SetSetting("timelineResolutionWidth","3840");tl:SetSetting("timelineResolutionHeight","2160")
while tl:GetTrackCount("video")<3 do tl:AddTrack("video") end
tl:SetTrackName("video",1,"VIDEO - Originales");tl:SetTrackName("video",2,"HUD - Telemetria");tl:SetTrackName("video",3,"MAPA - GPS")
local at=tl:GetStartFrame()
for j,e in ipairs(entries) do
 local sourceFrames=tonumber(imported[j]:GetClipProperty("Frames"));assert(sourceFrames,"No se pudo leer la duración del MP4")
 for track=1,3 do
  local a=assert(mp:AppendToTimeline({{mediaPoolItem=imported[j],startFrame=0,endFrame=sourceFrames,mediaType=1,trackIndex=track,recordFrame=at}}))
  local item=assert(a[1]);if track>1 then assert(item:ImportFusionComp(track==2 and e.hud or e.map)) end
  assert(item:GetDuration()==sourceFrames,"Duracion inesperada: "..e.video)
 end
 at=at+sourceFrames
end
r:GetProjectManager():SaveProject()
print("Pistas importadas: "..tl:GetName())
'''

def generate(paths,output,online=False,units='km/h',fps_override=None,log=lambda s:None):
    output=Path(output);output.mkdir(parents=True,exist_ok=True)
    manifest=[]; previews=[]
    for filename in paths:
        srt=Path(filename);log('Leyendo '+srt.name)
        rows,skipped=parse_srt(srt);video=video_for(srt)
        if video:info=mp4_info(video)
        else:
            rate=fps_override or 30;info=dict(frames=math.ceil(rows[-1].end*rate),fps=rate,width=3840,height=2160,duration=rows[-1].end)
            log('Sin MP4 homónimo: duración inferida del SRT; importación manual.')
        if fps_override:
            if video and abs(info['fps']-fps_override)>.002:
                raise ValueError(f'El MP4 tiene {info["fps"]:.3f} fps. Elegí Automático para evitar desincronización.')
            info['fps']=fps_override;info['frames']=round(info['duration']*fps_override)
        proj=Projection(rows,info['width'],info['height'])
        osm=None;status='GPS sin coordenadas válidas'
        if any(s.valid for s in rows):
            try:osm,status=cartography(proj,online)
            except Exception as ex:status='No se pudo descargar el mapa; se genera el recorrido local. '+str(ex)
        log(status)
        # Each run has its own folder, so previous outputs are preserved.
        folder=output/srt.stem;folder.mkdir(exist_ok=True)
        hud=folder/(srt.stem+'_HUD.comp');mapfile=folder/(srt.stem+'_MAPA.comp')
        build_hud(hud,rows,info,units);build_map(mapfile,rows,info,proj,osm)
        t=next((s.t for s in rows if s.valid),0)+min(10,max(0,info['duration']/4))
        im=preview(folder/'Vista_previa.png',rows,info,proj,osm,units,t)
        with (folder/'Telemetria.csv').open('w',encoding='utf-8-sig',newline='') as f:
            writer=csv.writer(f);writer.writerow(['segundos','altura_m','distancia_m','velocidad_horizontal_m_s','velocidad_vertical_m_s','longitud','latitud','gps_valido'])
            for s in rows:writer.writerow([s.t,s.h,s.d,s.ds,s.hs,s.lon,s.lat,s.valid])
        entry=dict(srt=str(srt.resolve()),video=str(video.resolve()) if video else None,hud=str(hud.resolve()),map=str(mapfile.resolve()),**info,samples=len(rows),skipped=skipped,map_status=status)
        manifest.append(entry);previews.append((rows,info,proj,osm,units))
        log(f'{srt.stem}: {info["frames"]} fotogramas, {info["fps"]:.3f} fps, {len(rows)} lecturas. Listo.')
    (output/'Importar_en_Resolve.lua').write_text(lua_import(manifest),encoding='utf-8')
    (output/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    (output/'COMO_IMPORTAR.txt').write_text(IMPORT_GUIDE,encoding='utf-8-sig')
    return manifest,previews

IMPORT_GUIDE='''PISTAS DE DRON PARA DAVINCI RESOLVE 20 GRATUITO

Estos archivos se generaron sin abrir ni controlar Resolve. No son videos renderizados.
Los .comp contienen gráficos Fusion editables con fondo transparente.

IMPORTACION AUTOMATICA (cuando quieras abrir Resolve):
1. Abrir un proyecto de Resolve.
2. Workspace > Console. Seleccionar Lua.
3. Escribir dofile([[RUTA COMPLETA A Importar_en_Resolve.lua]]) y Enter.
   Ejemplo: dofile([[C:/Users/usuario/Desktop/Dron/Pistas/Importar_en_Resolve.lua]])
El importador crea una línea de tiempo nueva con V1 video, V2 HUD y V3 mapa.
No modifica tus líneas de tiempo existentes. Necesita el MP4 homónimo del SRT.
Para una selección con FPS distintos, generar/importar cada grupo por separado.

IMPORTACION MANUAL DE CADA .COMP:
1. Añadir el video a una línea de tiempo con los FPS correctos.
2. Crear dos Fusion Composition (Effects > Toolbox > Effects) encima del video.
3. Darles la duración indicada en manifest.json (fotogramas).
4. Seleccionar la composición HUD, abrir Fusion, File > Import Fusion Composition
   e importar el archivo _HUD.comp. Repetir con _MAPA.comp en la otra pista.
5. Alinear el comienzo de ambas composiciones con el comienzo original del video.

EDICION:
En Fusion, MapZoom > Size controla el zoom. La escala se adapta automáticamente.
HUD y mapa son independientes. Se pueden mover/escalar desde el Inspector.
Mover o recortar juntas las tres pistas para mantener la sincronización.
La vista previa usa un fondo neutro, no modifica el MP4.

DATOS:
Altura = H; distancia = D; velocidad horizontal = DS; vertical = HS.
No se convierte altura a elevación sobre el nivel del mar.
Las lecturas numéricas y la ubicación se interpolan entre muestras.
Las coordenadas cero o inválidas se ocultan con GPS SIN SENAL.
El recorrido completo del clip se dibuja de fondo; el punto indica la posición actual.
La duración y FPS se leen del MP4 homónimo cuando está presente.
Sin MP4, se estiman desde el fin del SRT y los FPS elegidos.

MAPAS Y PRIVACIDAD:
Sin conexión se puede dibujar el recorrido y usar mapas ya guardados en cache.
La descarga opcional envía el rectángulo de la zona a overpass-api.de.
La aplicación no envía los videos ni los archivos SRT.
Datos © OpenStreetMap contributors, licencia ODbL.
https://www.openstreetmap.org/copyright
La cobertura de calles y edificios depende de OpenStreetMap.
'''

class App(tk.Tk):
    def __init__(self):
        super().__init__();self.title('ATOM 2 · Generador de pistas para Resolve');self.geometry('1050x790');self.minsize(850,680)
        self.configure(bg='#101b25');self.paths=[];self.results=[];self.preview_data=[];self.busy=False
        style=ttk.Style(self);style.theme_use('clam');style.configure('TFrame',background='#101b25');style.configure('TLabel',background='#101b25',foreground='#e7f1f5');style.configure('TCheckbutton',background='#101b25',foreground='#e7f1f5');style.configure('TButton',padding=8);style.configure('Accent.TButton',background='#24cdbd',foreground='#071b22')
        body=ttk.Frame(self,padding=22);body.pack(fill='both',expand=True)
        ttk.Label(body,text='ATOM 2  /  TELEMETRÍA + MAPA',font=('Segoe UI',20,'bold')).pack(anchor='w')
        ttk.Label(body,text='Generá composiciones Fusion editables. Resolve puede permanecer cerrado.').pack(anchor='w',pady=(3,15))
        row=ttk.Frame(body);row.pack(fill='x');ttk.Button(row,text='Seleccionar SRT…',command=self.select).pack(side='left');self.count=ttk.Label(row,text='Ningún archivo seleccionado');self.count.pack(side='left',padx=12)
        self.files=tk.Listbox(body,height=3,bg='#182a36',fg='#dcebed',relief='flat',selectbackground='#246b71');self.files.pack(fill='x',pady=8)
        settings=ttk.Frame(body);settings.pack(fill='x',pady=5)
        ttk.Label(settings,text='Velocidad:').pack(side='left');self.units=tk.StringVar(value='km/h');ttk.Combobox(settings,textvariable=self.units,values=['km/h','m/s'],state='readonly',width=7).pack(side='left',padx=(6,20))
        ttk.Label(settings,text='FPS:').pack(side='left');self.fps=tk.StringVar(value='Automático (MP4)');ttk.Combobox(settings,textvariable=self.fps,values=['Automático (MP4)','23.976','24','25','29.97','30','50','59.94','60'],state='readonly',width=19).pack(side='left',padx=6)
        self.online=tk.BooleanVar(value=False)
        ttk.Checkbutton(body,text='Descargar mapa de OpenStreetMap: enviar la zona de vuelo a overpass-api.de',variable=self.online).pack(anchor='w',pady=(5,2))
        ttk.Label(body,text='Sin marcar: recorrido local + cartografía en caché. Nunca se envían videos ni SRT.',foreground='#9aafb9').pack(anchor='w')
        buttons=ttk.Frame(body);buttons.pack(fill='x',pady=12)
        self.go=ttk.Button(buttons,text='Generar pistas…',style='Accent.TButton',command=self.run);self.go.pack(side='left')
        self.openbutton=ttk.Button(buttons,text='Abrir carpeta de salida',command=self.open_output,state='disabled');self.openbutton.pack(side='left',padx=10)
        ttk.Button(buttons,text='Cómo importar',command=lambda:messagebox.showinfo('Importar en Resolve',IMPORT_GUIDE)).pack(side='right')
        self.preview_choice=ttk.Combobox(body,state='readonly');self.preview_choice.pack(fill='x',pady=(0,5));self.preview_choice.bind('<<ComboboxSelected>>',self.change_preview)
        self.canvas=tk.Label(body,bg='#1b2732',text='La vista previa aparecerá aquí',fg='#92aab4');self.canvas.pack(fill='both',expand=True)
        self.slider=ttk.Scale(body,from_=0,to=1,command=self.scrub);self.slider.pack(fill='x',pady=5)
        self.logbox=tk.Text(body,height=5,bg='#0a131c',fg='#a7d7cf',relief='flat',font=('Consolas',9));self.logbox.pack(fill='x')
        self.protocol('WM_DELETE_WINDOW',self.close)
    def select(self):
        if self.busy:return
        paths=filedialog.askopenfilenames(title='Seleccionar archivos SRT del dron',initialdir=str(HOME.parent),filetypes=[('Subtítulos del dron','*.srt *.SRT'),('Todos','*.*')])
        if paths:
            self.paths=list(paths);self.files.delete(0,'end')
            for p in paths:self.files.insert('end',str(p))
            self.count.configure(text=f'{len(paths)} archivo(s)')
    def log(self,s):self.after(0,lambda:self._log(s))
    def _log(self,s):self.logbox.insert('end',s+'\n');self.logbox.see('end')
    def run(self):
        if self.busy:return
        if not self.paths:messagebox.showinfo('Seleccionar SRT','Seleccioná uno o varios SRT primero.');return
        parent=filedialog.askdirectory(title='Elegir dónde guardar las pistas',initialdir=str(Path(self.paths[0]).parent))
        if not parent:return
        self.out=Path(parent)/('Pistas_Resolve_'+time.strftime('%Y%m%d_%H%M%S'))
        while self.out.exists():self.out=Path(str(self.out)+'_nuevo')
        self.busy=True;self.go.configure(state='disabled');self.logbox.delete('1.0','end')
        paths=self.paths[:];online=self.online.get();units=self.units.get();fps=None if self.fps.get().startswith('Auto') else float(self.fps.get())
        def worker():
            try:
                result=generate(paths,self.out,online,units,fps,self.log);self.after(0,lambda:self.done(result))
            except Exception as ex:
                msg=str(ex);self.log('ERROR: '+msg);self.after(0,lambda:self.failed(msg))
        threading.Thread(target=worker,daemon=True).start()
    def done(self,result):
        self.busy=False;self.go.configure(state='normal');self.openbutton.configure(state='normal');self.results,self.preview_data=result
        self.preview_choice.configure(values=[Path(e['srt']).name for e in self.results]);self.preview_choice.current(0)
        self.slider.configure(to=self.preview_data[0][1]['duration']);self.slider.set(0);self.scrub('0')
        self._log('Generación terminada. Abrí la carpeta de salida y leé COMO_IMPORTAR.txt.')
        self._log('Vista previa: '+Path(self.results[0]['srt']).name)
    def failed(self,msg):
        self.busy=False;self.go.configure(state='normal');messagebox.showerror('No se pudo completar',msg+'\nLos archivos anteriores no se modificaron.')
    def scrub(self,value):
        if not self.preview_data:return
        rows,info,proj,osm,units=self.preview_data[max(0,self.preview_choice.current())]
        im=preview(None,rows,info,proj,osm,units,float(value));im.thumbnail((max(700,self.canvas.winfo_width()),max(220,self.canvas.winfo_height())))
        self.photo=ImageTk.PhotoImage(im);self.canvas.configure(image=self.photo,text='')
    def change_preview(self,event=None):
        if self.preview_data:
            self.slider.configure(to=self.preview_data[self.preview_choice.current()][1]['duration']);self.slider.set(0);self.scrub('0')
    def open_output(self):
        if hasattr(self,'out'):os.startfile(str(self.out))
    def close(self):
        if self.busy:messagebox.showinfo('Generando','Esperá a que termine la generación.');return
        self.destroy()

if __name__=='__main__':
    if '--generate' in sys.argv:
        i=sys.argv.index('--generate');paths=sys.argv[i+1:];out=HOME/'prueba_generada'
        generate(paths,out,log=print)
    else:App().mainloop()
