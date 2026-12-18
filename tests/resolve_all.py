"""Kiểm tra mạng: mọi phần mềm trong catalog đều tra được link còn sống."""
import sys; sys.path.insert(0,'.')
from wr import apps, net
for a in apps.catalog():
    for it in a['items']:
        try:
            r=apps.resolve(it); n,s=net.remote_name(r['url'])
            print('OK ',a['id'],r['version'],r['kind'],repr(r['args']),r['exe'],n,net.human(s), 'sha' if r['sha256'] else 'NOSHA')
        except Exception as e: print('ERR',a['id'],it,repr(e)[:200])
for p in net.MCT:
    c=net.microsoft_catalog(p); print(p,len(c)); [print('  ',e.label,e.lang) for e in c[:3]]
    print('  ',net.remote_name(c[0].url))
