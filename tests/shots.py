"""Chụp từng trang giao diện vào thư mục cho trước."""
import sys, os, ctypes; sys.path.insert(0,'.')
from PIL import ImageGrab
from wr import ui, engine, wim
out=sys.argv[1]; iso=sys.argv[2] if len(sys.argv)>2 else None
a=ui.App(); a.attributes('-topmost',True)
def shot(n):
    a.update(); h=ctypes.windll.user32.GetParent(a.winfo_id())
    import time
    for _ in range(5):
        try: im=ImageGrab.grab(window=h); break
        except OSError: time.sleep(.5); a.update()
    im.save(f'{out}/{n}.png')
def wait(ms):
    v=ui.ctk.BooleanVar(); a.after(ms,lambda:v.set(True)); a.wait_variable(v)
err=[]; a.error=lambda m: err.append(m)
a.report_callback_exception=lambda *e: err.append(repr(e))
wait(1500); shot('1home')
if iso: a.source=wim.inspect(iso)
a.install(); wait(900); shot('2install')
a._review(); wait(1500); shot('3confirm')
a.home(); a.options(); wait(700); shot('4tweaks')
t=[w for w in a.body.winfo_children() if isinstance(w,ui.ctk.CTkTabview)][0]; t.set('  Phần mềm tự cài  '); wait(500); shot('5apps')
a.home(); a.downloads(); wait(6000); shot('6dl')
a.home(); a.rescue_page(); wait(1200); shot('7rescue')
a._progress('Đang chuẩn bị cài Windows','Không tắt máy'); a.on_engine('step','Chép bộ cài'); a.on_engine('pct',42); a.say('  thử dòng nhật ký'); wait(300); shot('8progress')
print('errors:',err); a.destroy()
