"""Chạy engine thật BÊN TRONG máy ảo VMware. Từ chối chạy trên máy thật."""
import subprocess, sys, time, traceback, winreg
sys.path.insert(0, '.')
from wr import apps, disks, engine, tweaks, util, wim
k = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r'HARDWARE\DESCRIPTION\System\BIOS')
assert 'VMware' in winreg.QueryValueEx(k, 'SystemProductName')[0], 'chi chay trong VMware'
phase, isof = sys.argv[1], sys.argv[2]
try:
    ds = disks.scan()
    for d in ds:
        print(d.number, d.model, d.bus, d.style, d.size >> 30)
        for p in d.parts: print('   ', p.number, p.type, p.letter, p.label, p.fs, p.size >> 20, p.has_windows, p.bitlocker)
    src = wim.inspect(isof)
    opts = dict(computer='TEST-' + phase, user='Admin', password='', drivers=phase == '2', wifi=True, backup_data=False,
                apps=['evkey', '7zip'], tweaks=tweaks.DEFAULT + ['uac', 'faststart'], reboot_after=True, keep_stage=False)
    if phase == '1':
        job = engine.Job(src, src.images[0], [d for d in ds if not d.external][0], None, engine.AUTO, opts)
    else:
        d, p = disks.by_letter(ds, 'C')
        job = engine.Job(src, src.images[0], d, p, engine.AUTO, opts)
    print('validate', engine.validate(job))
    last = [0]
    def ui(a, b):
        if a == 'pct':
            if time.time() - last[0] > 5: last[0] = time.time(); print('   %.0f%%' % b, flush=True)
        else: print(a, b, flush=True)
    engine.Runner(job, ui).execute()
    print('E2E-OK, rebooting'); time.sleep(8)
    engine.reboot()
except BaseException:
    traceback.print_exc()
    subprocess.run('cmd /k')
