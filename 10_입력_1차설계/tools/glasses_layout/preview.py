"""메시 미리보기: meshes=[(trimesh, '#rrggbb', opacity)] → 여러 각도 PNG (헤드리스 크롬)."""
import json, os, sys, numpy as np
from playwright.sync_api import sync_playwright
D = os.path.dirname(os.path.abspath(__file__))
HTML = """<html><body style=margin:0;background:#fff><script src=../../app/static/vendor/three.min.js></script><script>
const M=%s, V=%s;
const R=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});R.setSize(900,700);document.body.appendChild(R.domElement);
const S=new THREE.Scene();S.background=new THREE.Color(0xf4f5f7);
S.add(new THREE.HemisphereLight(0xffffff,0x667788,0.75));const L=new THREE.DirectionalLight(0xffffff,0.7);L.position.set(-200,-300,300);S.add(L);
const L2=new THREE.DirectionalLight(0xffffff,0.35);L2.position.set(300,200,100);S.add(L2);
for(const m of M){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(m.v,3));g.setIndex(m.f);g.computeVertexNormals();
 S.add(new THREE.Mesh(g,new THREE.MeshStandardMaterial({color:m.c,transparent:m.o<1,opacity:m.o,roughness:0.55,metalness:0.05,side:THREE.DoubleSide})));}
const C=new THREE.PerspectiveCamera(28,900/700,1,5000);C.up.set(0,0,1);
window.shot=(i)=>{const v=V[i];C.position.set(v[0],v[1],v[2]);C.lookAt(v[3],v[4],v[5]);R.render(S,C);return R.domElement.toDataURL('image/png');};
</script></body></html>"""
def shots(meshes, views, out_prefix):
    M = [dict(v=np.round(m.vertices, 2).ravel().tolist(), f=m.faces.ravel().tolist(), c=c, o=o) for m, c, o in meshes]
    p = os.path.join(D, '_pv.html'); open(p, 'w').write(HTML % (json.dumps(M), json.dumps(views)))
    import base64
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path='/usr/bin/google-chrome', args=['--use-gl=swiftshader', '--enable-webgl', '--ignore-gpu-blocklist'])
        pg = b.new_page(viewport=dict(width=900, height=700)); pg.goto('file://' + p); pg.wait_for_timeout(500)
        outs = []
        for i in range(len(views)):
            u = pg.evaluate(f'shot({i})'); fn = f'{out_prefix}_{i}.png'; open(fn, 'wb').write(base64.b64decode(u.split(',')[1])); outs.append(fn)
        b.close()
    return outs
def sheet(files, out, cols=2):
    from PIL import Image
    ims = [Image.open(f) for f in files]; w, h = ims[0].size; rows = (len(ims) + cols - 1)//cols
    S = Image.new('RGB', (w*cols, h*rows), 'white')
    for k, im in enumerate(ims): S.paste(im, ((k % cols)*w, (k//cols)*h))
    S.save(out); return out
