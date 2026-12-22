#!/usr/bin/env python3
"""Renders OUT_DIR/poster.html to PDF with print boxes, checks the layout, rasterises.

    python3 tools/poster/render.py OUT_DIR [--final]
"""
import json
import re
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops

OUT = Path(sys.argv[1])
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"

CHECK = """<script>document.fonts.ready.then(()=>{const e=[];const q=s=>[...document.querySelectorAll(s)];
for(const n of q('#left,#mid,#right')){const b=n.getBoundingClientRect();let m=0,used=0;for(const k of n.children){const r=k.getBoundingClientRect();m=Math.max(m,r.bottom);used+=r.height}
e.push([n.id,'over',Math.round(m-b.bottom),'free',Math.round(b.height-used),[...n.children].map(k=>Math.round(k.getBoundingClientRect().height))])}
let min=99;const small={};for(const n of q('body *')){if(n.closest('script')||n.closest('math')&&n.localName!='math')continue;if(n.localName!='math'&&![...n.childNodes].some(c=>c.nodeType==3&&c.data.trim()))continue;
const f=parseFloat(getComputedStyle(n).fontSize);if(f<12)small[f]=(small[f]||0)+1;min=Math.min(min,f);
const z=n.getBoundingClientRect();if(z.left<72||z.top<72||z.right>3408||z.bottom>2256)e.push(['less than 5/8in inside the cut',n.textContent.slice(0,40),Math.round(z.bottom)]);
const p=n.closest('.box');if(p){const a=n.getBoundingClientRect(),b=p.getBoundingClientRect();if(a.right>b.right+3||a.left<b.left-3)e.push(['wide',n.textContent.slice(0,50),Math.round(a.right-b.right),Math.round(a.left-b.left)])}}
const tx=q('svg text').filter(t=>t.textContent.trim());const bb=tx.map(t=>{const r=t.getBoundingClientRect();return [r.left,r.top+r.height*.24,r.right,r.bottom-r.height*.24]});
for(let i=0;i<tx.length;i++)for(let j=i+1;j<tx.length;j++){const a=bb[i],b=bb[j];if(tx[i].ownerSVGElement===tx[j].ownerSVGElement&&Math.min(a[2],b[2])-Math.max(a[0],b[0])>1.5&&Math.min(a[3],b[3])-Math.max(a[1],b[1])>1)e.push(['overlap',tx[i].textContent,tx[j].textContent])}
for(const n of q('.step>div,.pair,.snd>div')){if(n.scrollWidth>n.clientWidth+1)e.push(['clip',n.textContent.slice(0,60),n.scrollWidth-n.clientWidth])}
for(const n of q('.box svg,.box math,.box table')){const a=n.getBoundingClientRect(),b=n.closest('.box').getBoundingClientRect();if(a.right>b.right+2||a.left<b.left-2)e.push(['sticks out',n.textContent.slice(0,40),Math.round(a.right-b.right)]);const st=n.closest('.step');if(st&&n.localName=='math'){const g=st.lastElementChild.getBoundingClientRect();if(a.right>g.left-4&&n.closest('.eq,.here'))e.push(['runs into drawing',n.textContent.slice(0,40),Math.round(a.right-g.left)])}}
e.push(['min font px',min,small]);const d=document.createElement('pre');d.id='report';d.textContent=JSON.stringify(e);document.body.appendChild(d)})</script>"""


def chrome(*a):
    with tempfile.TemporaryDirectory() as t:
        return subprocess.run([CHROME, "--headless=new", "--disable-gpu", f"--user-data-dir={t}", "--no-first-run",
                               "--virtual-time-budget=8000", *a], capture_output=True, text=True, timeout=240).stdout


src = OUT / "poster.html"
chk = OUT / "check.html"
chk.write_text(src.read_text().replace("</body>", CHECK + "</body>"))
raw = OUT / "raw.pdf"
with ThreadPoolExecutor() as two:  # the layout check and the PDF do not need each other
    dom = two.submit(chrome, "--window-size=3480,2328", "--dump-dom", chk.as_uri())
    two.submit(chrome, "--no-pdf-header-footer", f"--print-to-pdf={raw}", src.as_uri()).result()
    dom = dom.result()
m = re.search(r'<pre id="report">(.*?)</pre>', dom, re.S)
for r in json.loads(m.group(1).replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")) if m else [["NO REPORT"]]:
    print(r)
chk.unlink()

doc = pymupdf.open(raw)
assert len(doc) == 1, f"{len(doc)} pages"
pg = doc[0]
W, H = pg.rect.width, pg.rect.height
print("page pt", W, H, "expected", 36.25 * 72, 24.25 * 72)
pg.set_bleedbox(pg.rect)
pg.set_trimbox(pymupdf.Rect(9, 9, W - 9, H - 9))
doc.set_metadata({"title": "How the NES works", "author": "Mikola Lysenko", "subject": "The console as mathematics: processor, picture, sound, bus and cartridges"})
pdf = OUT / "how-the-nes-works-36x24-bleed.pdf"
doc.save(pdf, garbage=4, deflate=True)
raw.unlink()
pix = pg.get_pixmap(dpi=96)
edge = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
paper, seen = edge.getpixel((2, 2)), []
for name, box in dict(left=(0, 0, 60, 2328), right=(3420, 0, 3480, 2328), top=(0, 0, 3480, 60), bottom=(0, 2268, 3480, 2328)).items():
    diff = ImageChops.difference(edge.crop(box), Image.new("RGB", (box[2] - box[0], box[3] - box[1]), paper)).getbbox()
    seen.append(f"{name}: " + ("empty" if diff is None else f"x {box[0] + diff[0]} to {box[0] + diff[2]}, y {box[1] + diff[1]} to {box[1] + diff[3]}"))
print("outside the border line (12 px of bleed, then 1/2 in; only the stripes may be there):", "; ".join(seen))
assert [x.split(": ")[1] for x in seen[:3]] == ["empty"] * 3 and seen[3].endswith("y 2268 to 2328"), "something stands in the margin, or the stripes stop short of the edge"
print("fonts", sorted({(f[2], f[3]) for f in pg.get_fonts()}))
pg.get_pixmap(dpi=72).save(OUT / "preview.png")
if "--final" in sys.argv:
    # Shops print RGB: exact pixel sizes, tagged sRGB. The PDF is for a print house.
    import io
    from PIL import ImageCms
    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()

    def raster(name, size, dpi=300):
        pix = pg.get_pixmap(dpi=dpi)
        im = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        assert im.size == size, im.size
        im.save(OUT / f"{name}.png", dpi=(dpi, dpi), icc_profile=icc, optimize=True)
        return im

    raster("how-the-nes-works-36x24-bleed-300dpi", (10875, 7275))
    pg.set_cropbox(pymupdf.Rect(9, 9, W - 9, H - 9))
    im = raster("how-the-nes-works-36x24-300dpi", (10800, 7200))
    im.save(OUT / "how-the-nes-works-36x24-300dpi.jpg", quality=95, subsampling=0, dpi=(300, 300), icc_profile=icc)
    raster("web", (4320, 2880), 120)
