"""Điểm vào. --self-test: kiểm tra nhanh các thành phần rồi thoát (không đụng tới phân vùng)."""
import sys


def self_test():
    from wr import apps, disks, tweaks, unattend, util
    assert (util.res("payload") / "engine.cmd").exists() and apps.catalog() and tweaks.ALL
    unattend.build("PC-1", "Admin", "x")
    d = util.load_settings()
    util.save_settings(d)
    assert util.load_settings() == d
    print("OK", len(disks.scan()), "disk")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        self_test()
    else:
        from wr.ui import main
        main()
