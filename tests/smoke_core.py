import sys; sys.path.insert(0,'.')
from wr import disks, wim
for d in disks.scan():
    print(d.number, d.model, d.bus, d.style, d.size>>30, 'ext' if d.external else '')
    for p in d.parts: print('   ', p.number, p.type, p.letter, p.label, p.fs, p.size>>20, p.free>>20, p.has_windows, p.volume[:20])
for f in sys.argv[1:]:
    try:
        s=wim.inspect(f); print(f[-40:], s.inner, s.size)
        for i in s.all_images: print('   ', i.label, i.edition, i.kind, i.size>>20)
    except Exception as e: print(f[-40:], type(e).__name__, e)
