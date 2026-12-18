import sys; sys.path.insert(0,'.')
from wr import iso, wim
i=iso.Iso(sys.argv[1]); print(len(i.files))
for k,v in i.files.items():
    if len(i.files)<60 or k.startswith(('boot/','efi/')) or k.endswith(('.wim','.esd')) : print(k,v[1],len(v[0]))
    if k.endswith('.wim'):
        for x in wim.parse(i.open(k)): print('   ',x)
