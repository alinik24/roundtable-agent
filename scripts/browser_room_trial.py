"""Run a local browser-only two-peer media trial on a licensed MP4."""
import asyncio, json, sys, pathlib, base64, io, time
from playwright.async_api import async_playwright
from PIL import Image
from meeting_stack.visual import read_text
from meeting_stack.freefall.gate import ChangeGate

async def run(path):
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=True,args=['--disable-audio-output'])
        page = await browser.new_page()
        await page.set_content('<video id="source" playsinline muted></video><video id="agent" playsinline muted></video>')
        await page.locator("body").evaluate("""async (_,[data,wav])=>{
          source.src='data:video/mp4;base64,'+data;
          await source.play(); source.pause();source.currentTime=0;
          const a=window.presenter=new RTCPeerConnection({iceServers:[]}), b=window.assistant=new RTCPeerConnection({iceServers:[]});
          const ctx=window.ac=new AudioContext();await ctx.resume();
          const sender=ctx.createMediaElementSource(source),out=ctx.createMediaStreamDestination();
          sender.connect(out); source.muted=false;out.stream.getTracks().forEach(t=>a.addTrack(t,out.stream));
          const canvas=document.createElement('canvas');canvas.width=source.videoWidth;canvas.height=source.videoHeight;
          const c=canvas.getContext('2d'); setInterval(()=>c.drawImage(source,0,0),100);
          const visual=canvas.captureStream(10); a.addTrack(visual.getVideoTracks()[0],visual);
          const mute=ctx.createGain();mute.gain.value=0;mute.connect(ctx.destination);
          for(const pc of [a,b])pc.ontrack=e=>{
            if(e.track.kind==='video'){agent.srcObject=e.streams[0];agent.play();return}
            const audio=document.createElement("audio");audio.volume=1;audio.srcObject=new MediaStream([e.track]);document.body.append(audio);audio.play();
            const rx=new AudioContext();rx.resume();const received=rx.createMediaStreamSource(audio.srcObject);
            const silencer=rx.createGain(); silencer.gain.value=0;received.connect(silencer);silencer.connect(rx.destination);
            if(pc===b){
              const archive=rx.createMediaStreamDestination();received.connect(archive);
              window.rec=new MediaRecorder(archive.stream);window.parts=[];
              rec.ondataavailable=ev=>parts.push(ev.data);rec.start();
            }
          };
          const back=ctx.createMediaStreamDestination();window.tone=ctx.createBufferSource();tone.buffer=await ctx.decodeAudioData(Uint8Array.from(atob(wav),c=>c.charCodeAt(0)).buffer);tone.connect(back);
          b.addTrack(back.stream.getTracks()[0],back.stream);
          async function send(x,y,desc){await x.setLocalDescription(desc);while(x.iceGatheringState!=='complete')await new Promise(r=>setTimeout(r,25));await y.setRemoteDescription(x.localDescription)}
          await send(a,b,await a.createOffer());await send(b,a,await b.createAnswer());
          while(a.connectionState!=='connected')await new Promise(r=>setTimeout(r,50));
          await source.play();
          window.frame=()=>{if(!agent.videoWidth)return null;const el=document.createElement('canvas');el.width=agent.videoWidth;el.height=agent.videoHeight;el.getContext('2d').drawImage(agent,0,0);return el.toDataURL('image/jpeg').split(',')[1]};
        }""",[base64.b64encode(item.read_bytes()).decode() for item in (path,pathlib.Path(sys.argv[2]))])
        gate=ChangeGate(heartbeat_s=12)
        sampled=kept=words=0
        while not await page.evaluate('source.ended'):
            raw=await page.evaluate('frame()')
            if raw:
                sampled+=1
                img=Image.open(io.BytesIO(base64.b64decode(raw)))
                if gate.check(img,time.monotonic())[0]:
                    kept+=1
                    words+=len((await read_text(img)).split())
            await asyncio.sleep(2)
        encoded=await page.evaluate('''async()=>{await new Promise(r=>{rec.onstop=r;rec.stop()});const f=new FileReader();return new Promise(r=>{f.onload=()=>r(f.result.split(',')[1]);f.readAsDataURL(new Blob(parts))})}''')
        if len(sys.argv)>3:
            with open(sys.argv[3],'xb') as f: f.write(base64.b64decode(encoded))
        await page.evaluate('()=>new Promise(r=>{tone.onended=r;tone.start()})')
        await asyncio.sleep(1)
        result=await page.evaluate("""async()=>{let out={};for(const [id,p] of Object.entries({presenter,assistant})){
          for(const s of (await p.getStats()).values())if(s.type==='media-source' && s.kind==='audio')out[id+'_out']=s.totalAudioEnergy;else if(s.type==='inbound-rtp')out[id+'_'+s.kind]={packets:s.packetsReceived,loss:s.packetsLost,energy:s.totalAudioEnergy,decoded:s.framesDecoded};p.close()}return out}""")
        print(json.dumps(dict(result,samples=sampled,kept=kept,ocr_words=words)))
        assert result['assistant_video']['decoded']>0 and result['assistant_audio']['energy']>0 and result['presenter_audio']['energy']>0 and kept
        await browser.close()

asyncio.run(asyncio.wait_for(run(pathlib.Path(sys.argv[1])),90))
