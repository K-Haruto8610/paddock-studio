"""Burn a compact field inset into a 1080p full-race forecast. Requires Pillow and FFmpeg."""
import argparse
import functools
import json
import math
import os
from pathlib import Path
import subprocess as sp

from PIL import Image, ImageDraw, ImageFont

W, H, PAD = 560, 248, 24
INK = '#0b1d22'
WHITE = '#f4faf9'
MINT = '#89eacc'
GOLD = '#ffd36c'


def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


def require(cond, detail):
    if not cond:
        raise ValueError(detail)


def load(work, pitch):
    plan = read(work / 'complete-plan.json')
    race, goal, fps = plan['race'], plan['goal'], plan['fps']
    require(plan['start'] == 0 and plan['speed'] == 1 and plan['plan']['mode'] == 'forecast',
            'Expected the complete pre-race forecast at 1x')
    horses = {h['number']: h['gate'] for h in race['horses']}
    require(1 < len(horses) == len(race['horses']) <= 18
            and all(g in range(1, 9) for g in horses.values()), 'Check runners')
    rows = []
    for j, f in enumerate(read(work/'web.json')[:goal+1]):
        field = f['field']
        require(abs(f['seconds']-j/fps)<1e-7 and len(field)==len(horses)
                and {h['n'] for h in field}==set(horses), f'Bad tracking data at {j}')
        head = max(h['at'] for h in field)
        require((head >= race['distance']) == (j == goal), 'First finisher must be last frame')
        group = {h['n']: (head-h['at'], h['lane']) for h in field}
        rows.append((head, group))
    require(len(rows)==goal+1, 'Missing frames')
    require(rows[0][0]==0 and all(gap==0 for gap,_ in rows[0][1].values()), 'Check gate alignment')
    route = read(work/'route.json')
    require(pitch>0 and (len(route)-1)*pitch>=race['distance'], 'Check route sampling')
    return race['distance'], fps, horses, rows, route


def inside_on_right(route, length, pitch):
    """Use the same lane basis as TrackScene. Web +z points down on the course map."""
    signs=set()
    for a,b in zip(route[:round(length/pitch)],route[1:]):
        # Route samples contain the inner rail and a point one metre outward.
        require(len(a)>=6, 'Missing outward reference in route.json')
        cross=(b[0]-a[0])*(a[5]-a[2])-(b[2]-a[2])*(a[3]-a[0])
        if abs(cross)>1e-7:
            signs.add(cross<0)
    require(len(signs)==1,'Inconsistent or missing track direction')
    return signs.pop()


def positions(rows, inner_right):
    # Keep a common scale from the back to the leader; ease the bounds at the start.
    # Only repel nearby labels. Carry the previous displacement to avoid flips.
    old, result, min_sep, drift, pair = {}, [], 100, 0, None
    for _,group in rows:
        span = max(g for g,lane in group.values())
        scale = max(13.5, span)
        lanes = [lane for gap,lane in group.values()]
        lo, hi = min(lanes), max(lanes)
        width = max(7.5,hi-lo)
        y0 = 99 + (1-span/scale)*(H-124)*.45
        dy = (H-124)/scale
        orig = {n:(W/2+18+(lane-(lo+hi)/2)*(W-78)/width,y0+g*dy)
                for n,(g,lane) in group.items()}
        pos = {n:[x+old.get(n,(0,0))[0]*.84, y+old.get(n,(0,0))[1]*.84]
               for n,(x,y) in orig.items()}
        sep = 28.35+2.75*min(1,span/4)
        pairs = [(a,b) for a,(x,y) in orig.items() for b,(u,v) in orig.items()
                 if a<b and abs(x-u)<90 and abs(y-v)<90]
        for _ in range(82):
            moved = False
            for a,b in pairs:
                p,q = pos[a],pos[b]
                dx,dy1 = p[0]-q[0],p[1]-q[1]
                r = math.hypot(dx,dy1)
                if r >= sep-.01:
                    continue
                if r<.001:
                    r,dx=.001,-.001
                # Prefer side-to-side separation when both runners are on a line.
                k = (sep-r)*.5/r
                p[0]+=k*dx
                q[0]-=k*dx
                p[1]+=k*dy1
                q[1]-=k*dy1
                moved=True
            if not moved:
                break
            for p in pos.values():
                p[0]=min(W-19,max(56,p[0]))
                p[1]=min(H-20,max(98,p[1]))
        old = {n:(x-orig[n][0],y-orig[n][1]) for n,(x,y) in pos.items()}
        drift=max(drift,max(math.hypot(*v) for v in old.values()))
        dist,p,q=min((math.dist(pos[a],pos[b]),a,b) for a in pos for b in pos if a<b)
        if dist<min_sep:
            min_sep=dist
            pair=(len(result),p,q,pos[p],pos[q])
        # Reflect only marker positions around the plot center. Keep text and the map upright.
        plotted={n:(56+W-19-x,y) for n,(x,y) in pos.items()} if inner_right else pos
        result.append((plotted,span,y0,dy))
    print('Closest markers (frame, numbers, positions)',pair)
    print('Min marker separation',round(min_sep,2),'px, max adjustment',round(drift,2),'px',flush=True)
    require(min_sep>=28,'Marker crowding, adjust the layout')
    return result

@functools.lru_cache(None)
def font(size, jp=False):
    fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
    return ImageFont.truetype(str(fonts/('meiryob.ttc' if jp else 'arialbd.ttf')),size*2)


def label(draw,x,y,txt,size,color=WHITE,jp=False,align='m'):
    draw.text((round(x*2),round(y*2)),str(txt),font=font(size,jp),fill=color,anchor=align+'m')


def dot(draw,x,y,r,fill):
    x,y,r=round(x*2),round(y*2),round(r*2)
    draw.ellipse((x-r,y-r,x+r,y+r),fill)


@functools.lru_cache(None)
def badge(n,gate,lead):
    img=Image.new('RGBA',(80,80))
    d=ImageDraw.Draw(img)
    # Broadcast colors use higher saturation for compressed small markers.
    bg=['#ffffff','#20252a','#e53740','#1e61cb','#ffde46','#08794f','#ff953a','#ff94bd'][gate-1]
    if lead:
        dot(d,20,20,18,GOLD)
        dot(d,20,20,15.5,'#11242a')
    dot(d,20,20,14.8,'#cedadb' if gate==2 else '#04191f')
    dot(d,20,20,13.7,bg)
    label(d,20,19.5,n,20 if n<10 else 18,WHITE if gate in (2,3,4,6) else '#071921')
    return img


class Inset:
    def __init__(self,work,pitch):
        self.length,self.fps,self.horses,self.rows,route=load(work,pitch)
        self.inner_right=inside_on_right(route,self.length,pitch)
        self.layouts=positions(self.rows,self.inner_right)
        print('Inside rail:', 'right' if self.inner_right else 'left',flush=True)
        self.base=Image.new('RGBA',(2*W,2*H))
        d=ImageDraw.Draw(self.base)
        d.rounded_rectangle((0,0,2*W-1,2*H-1),24,fill=(6,26,31,198),outline=(200,233,220,138),width=2)
        d.rounded_rectangle((2,2,2*W-3,116),22,fill=(8,35,40,240))
        d.rectangle((2,81,2*W-3,116),fill=(8,35,40,240))
        d.line((2,116,2*W-3,116),fill=(158,239,208,150),width=2)
        label(d,18,30,'残り',20,WHITE,True,'l')
        label(d,158,31,'m',21,MINT)
        label(d,W-184,30,'馬群全長',17,WHITE,True,'l')
        label(d,W-26,31,'m',21,MINT)
        left,right=('外','内') if self.inner_right else ('内','外')
        label(d,17,69,left,15,'#d8ebe8',True,'l')
        label(d,W-16,69,right,15,'#d8ebe8',True,'r')
        d.line((90,137,90,H*2-32),width=2,fill=(184,231,221,145))
        # Course centerline sampled at 3m intervals. The marker uses the same station as the leader.
        samples=[(r[0],r[2]) for r in route[:1+round(self.length/pitch)]]
        xmin,xmax=min(x for x,z in samples),max(x for x,z in samples)
        zmin,zmax=min(z for x,z in samples),max(z for x,z in samples)
        self.track=[(round(2*(206+144*(x-xmin)/(xmax-xmin or 1))),
                     round(2*(16+26*(z-zmin)/(zmax-zmin or 1)))) for x,z in samples]
        self.pitch=pitch
        self.stride=max(1,round(3/pitch))
        d.line(self.track[::self.stride]+[self.track[-1]],width=8,fill='#507074',joint='curve')
        for (x,y),name in [(self.track[0],'S'),(self.track[-1],'G')]:
            label(d,x/2-14,y/2,name,14,'#e9efec')
            dot(d,x/2,y/2,3,WHITE)

    def render(self,j):
        head,group=self.rows[j]
        pos,span,y0,dy=self.layouts[j]
        img=self.base.copy()
        d=ImageDraw.Draw(img)
        label(d,144,29,max(0,math.ceil(self.length-head)),32,MINT,False,'r')
        label(d,W-42,29,f'{span:.1f}',30,MINT,False,'r')
        idx=min(len(self.track)-1,round(head/self.pitch))
        trail=self.track[:idx+1:self.stride]+[self.track[idx]]
        d.line(trail,width=8,fill=MINT,joint='curve')
        x,y=trail[-1]
        dot(d,x/2,y/2,7,INK)
        dot(d,x/2,y/2,5.5,GOLD)
        for m in range(0,math.floor((H-15-y0)/dy)+1,5 if dy>=9 else 10):
            y=round(2*(y0+m*dy))
            d.line((92,y,W*2-32,y),fill=(135,192,187,132),width=2)
            label(d,39,y/2,str(m)+'m',14,'#e2f0ef',False,'r')
        lead=min(group,key=lambda n:group[n][0]) if j else None
        for n,(x,y) in pos.items():
            mark=badge(n,self.horses[n],n==lead)
            img.paste(mark,(round(x*2)-40,round(y*2)-40),mark)
        return img.resize((W,H),Image.Resampling.LANCZOS)

def encode(args):
    guide = Inset(args.work,args.pitch)
    count,fps=len(guide.rows),guide.fps
    source=args.video.resolve()
    dest=source.with_name(source.stem+'-wipe-right.mp4')
    partial=dest.with_suffix('.partial.mp4')
    require(source.is_file() and not partial.exists(), 'Check source file and unfinished render')
    x=f'main_w-overlay_w-{PAD}'
    graph=(f"[1:v]scale=out_color_matrix=bt709:flags=bicubic,format=yuva420p[hud];"
           f"[0:v][hud]overlay=x='{x}':y=main_h-overlay_h-{PAD}:shortest=1:format=yuv420[out]")
    cmd=[args.ffmpeg,'-nostdin','-hide_banner','-loglevel','error','-xerror','-n',
         '-i',str(source),'-f','rawvideo','-pix_fmt','rgba','-s',f'{W}x{H}','-framerate',str(fps),'-i','pipe:0',
         '-filter_complex',graph,'-map','[out]','-map','0:a?','-c:a','copy',
         '-c:v','libx264','-preset','veryfast','-crf','13','-threads','12',
         '-colorspace','bt709','-color_primaries','bt709','-color_trc','bt709','-pix_fmt','yuv420p',
         '-movflags','+faststart',str(partial)]
    with sp.Popen(cmd,stdin=sp.PIPE) as proc:
        for j in range(count):
            proc.stdin.write(guide.render(j).tobytes())
            if j%600==0:
                print(j,'/',count,flush=True)
        proc.stdin.close()
        require(proc.wait()==0,'Encoding failed')
    packets=sp.check_output([args.ffmpeg,'-v','error','-xerror','-i',str(partial),'-map','0:v',
                             '-c:v','copy','-f','framemd5','-'])
    require(sum(not line.startswith(b'#') for line in packets.splitlines())==count,'Frame count mismatch')
    partial.replace(dest)
    print(dest,count,'frames',flush=True)


if __name__ == '__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('work',type=Path)
    p.add_argument('video',type=Path)
    p.add_argument('--ffmpeg',default='ffmpeg')
    p.add_argument('--pitch',type=float,default=.25)
    encode(p.parse_args())
