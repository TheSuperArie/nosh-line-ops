import sys, os, subprocess; sys.path.insert(0,"server"); os.environ["YM_TOKEN"]="x"
import radio_agent as r
r.ym=lambda *a,**k:{}
r.CALL_DAYS=9
print("CALL9",r.call()); r.CALL_DAYS=2; r.CALL_SKIPPED.clear(); L=r.call(); print("CALL2",L)
A=r.SRC["avi"](); S=r.SRC["sharon"](); F=r.SRC["gly"](); print("AVI",A[:4]); print("SHARON",S[:4]); print("FAT",F[:3])
for n,it in (("call",L[:1]),("avi",A[:1]),("sharon",S[:1])):
    for iid,t,u in it:
        u=r.p103_mp3(u[5:]) if u.startswith("p103:") else u
        subprocess.run(["curl","-sSL","-o","/tmp/a.mp3",u]); d=subprocess.run("ffprobe -v error -show_entries format=duration -of csv=p=0 /tmp/a.mp3",shell=True,capture_output=True,text=True).stdout
        print("DUR",n,t,round(float(d)/60,1),"min; minimum",r.MIN_MIN[n])
