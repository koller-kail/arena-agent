#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""改完源码后重建镜像 —— 只替换应用层，工具链原样继承。

为什么需要这个：仓库里只有源码（几百 KB），25 层的工具链（clang、angr、Ghidra、
valgrind……1.2GB）不在仓库里。想改一行代码再打自己的一版，你手上不会有那 21 个
层文件。这个脚本从**已有镜像**里把工具层原样搬过来，只换掉应用层。

用法:

    # 最简：改完 app/ 里的东西，直接重建
    python build/rebuild_from_src.py --base arena-agent-1.4.4-public-linux-amd64.tar.gz

    # 指定产物名和镜像 tag
    python build/rebuild_from_src.py \
        --base arena-agent-1.4.4-public-linux-amd64.tar.gz \
        --app app --tag my-agent --out my-agent.tar.gz

    # 从零构建（没有基础镜像时）：见 docs/PUBLISH.md

前提：--base 指向一个已经能用的镜像包（从 Release 下载的那个就是）。
产物：同名 .tar.gz，`docker load` 后可运行。
"""
import argparse
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def die(msg):
    print("!! " + msg)
    raise SystemExit(1)


def main():
    ap = argparse.ArgumentParser(
        description="用现有镜像的工具层 + 你改过的应用层，重建一个镜像包")
    ap.add_argument("--base", default="",
                    help="基础镜像 tar.gz（含 25 层工具链）；不给则从环境变量 BASE_IMAGE 取")
    ap.add_argument("--app", default="app",
                    help="应用层目录，里面要有 opt/agent/main.py（默认 app）")
    ap.add_argument("--tag", default="custom", help="镜像 tag（默认 custom）")
    ap.add_argument("--out", default="", help="产物文件名（默认 arena-agent-<tag>.tar.gz）")
    a = ap.parse_args()

    base = a.base or os.environ.get("BASE_IMAGE", "")
    if not base:
        die("没给 --base。它应该是一个已经能跑的镜像包，例如：\n"
            "     python build/rebuild_from_src.py --base arena-agent-1.4.4-public-linux-amd64.tar.gz")
    if not os.path.isfile(base):
        die("找不到基础镜像: %s" % base)
    if os.path.getsize(base) < 50 * 1024 * 1024:
        die("%s 只有 %.1fMB，不像完整镜像（应该 1GB 以上）" % (base, os.path.getsize(base) / 1048576.0))

    app = a.app if os.path.isabs(a.app) else os.path.join(ROOT, a.app)
    if not os.path.isdir(app):
        die("应用层目录不存在: %s" % app)

    main_py = os.path.join(app, "opt", "agent", "main.py")
    if not os.path.isfile(main_py):
        die("应用层结构不对：%s 不存在。\n"
            "     --app 要指向包含 opt/agent/ 的那一层（仓库里就是 app/）。" % main_py)

    ver_file = os.path.join(app, "opt", "agent", "VERSION")
    ver = open(ver_file, encoding="utf-8").read().strip() if os.path.isfile(ver_file) else "?"
    print("· 应用层: %s（VERSION %s）" % (app, ver))
    print("· 基础镜像: %s（%.0f MB）" % (base, os.path.getsize(base) / 1048576.0))

    out = a.out or ("arena-agent-%s.tar.gz" % a.tag)
    env = dict(os.environ, RM_INHERIT="1",
               RMWORK=os.environ.get("RMWORK", "build/_src_rebuild"),
               RMOUT=os.environ.get("RMOUT", "build/_src_out"))
    cmd = [sys.executable, os.path.join(HERE, "rebuild_multi.py"),
           base, a.tag, out, app]
    print("· 开始重建（工具层自动继承，只替换应用层）")
    r = subprocess.run(cmd, cwd=ROOT, env=env)
    if r.returncode != 0:
        die("重建失败，返回码 %d" % r.returncode)

    dst = os.path.join(ROOT, out)
    if not os.path.isfile(dst):
        die("没找到产物 %s" % dst)
    print("\n· 完成: %s  %.2f MB" % (dst, os.path.getsize(dst) / 1048576.0))
    print("· 导入: docker load -i %s" % out)
    print("· 运行: docker run --rm \\")
    print("           -e PLATFORM_BASE_URL=http://your-controller:9000 \\")
    print("           -e PLATFORM_TOKEN=your-token \\")
    print("           -e MODEL_API_KEY=sk-... \\")
    print("           harness/arena-agent:%s" % a.tag)


if __name__ == "__main__":
    main()
