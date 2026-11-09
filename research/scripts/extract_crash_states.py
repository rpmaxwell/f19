import json,struct,sys
from f19.memory import reader as R, addresses as A
from f19.core.settings import settings as S
EX={"sink":(0x9E90,"<h"),"aoa":(0x6616,"<h"),"stall":(0x9B82,"<H"),"frame":(0x5520,"<H"),"fs":(0x4EFC,"<H")}
def run(name,tmin):
    rr=R.ReplayReader(S.logs/"memlog"/name); o=rr.offset(); out=[]
    for i,t in enumerate(rr.times()):
        if t<tmin: continue
        rr.seek_index(i)
        try:
            st=R._peek_many(rr.emu,R._r_state(o)[0]); fl=R._peek_many(rr.emu,R._r_flight(o)[0])
            if not R._state_ok(st): continue
            d=R._d_state(st); f=R._d_flight(fl)
            ex={k:struct.unpack(fmt,R._peek(rr.emu,A.ds(off)+o,2))[0] for k,(off,fmt) in EX.items()}
        except Exception as e: continue
        out.append(dict(t=t,x=d["x"],y=d["y"],alt=d["alt"],spd=d["spd"],hdg=d["hdg"],pitch=f["pitch"],roll=f["roll"],flags=f["flags"],throttle=f["throttle"],box=f["box"],**ex))
    return out
a=run("1794166582",1794166582+0)
print(len(a)); json.dump(a,open(sys.argv[1]+"/crash_1549.json","w"))
b=run("1794159560",0); print(len(b)); json.dump(b,open(sys.argv[1]+"/crash_1358.json","w"))
for r in a[-14:]: print({k:(round(v,1) if isinstance(v,float) else v) for k,v in r.items() if k in("t","y","alt","spd","pitch","throttle","flags","stall","aoa","sink")})
