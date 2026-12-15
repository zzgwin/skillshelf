#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""serve_local.py — 交互式浏览器查看通道的临时本地服务器（pdf-generator 技能）

背景：智能体侧浏览器工具（内置浏览器 / browser-cli 驱动的 Chrome/Edge）在工具层
拦截 file:// 协议（报错：Access to "file:" protocol is blocked）。需要浏览器打开
本地 HTML（DOM 几何测量、给用户演示中间产物）时，必须经 http://127.0.0.1 访问。

本脚本把该通道标准化：
  - 只服务目标单个 HTML 文件，不暴露所在目录与任何其他文件
  - 绑定 127.0.0.1，端口默认自动挑选空闲端口
  - 中文/空格文件名自动 URL 编码，输出可直接使用的完整 URL
  - 每次请求重新读取文件（改完刷新即见，适配"生成→查看→修改"反复流程）
  - 纯标准库，Windows / macOS / Linux 通用
  - --ttl 秒后自动退出（默认 1800），防孤儿进程

用法：
  python scripts/serve_local.py "<html文件>" [--port 0] [--ttl 1800]

输出（stdout）：
  SERVE_READY url=http://127.0.0.1:<port>/<编码文件名> pid=<pid>   （启动就绪）
  SERVE_EXIT reason=ttl|stop|interrupt                             （退出）

关闭：kill 输出中的 pid（调用方负责"用完即关"）；或等待 --ttl 到期自动退出。
"""

import argparse
import os
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _make_handler(file_path, file_name):
    """构造只服务单一文件的请求处理器。"""
    expected_paths = {"/", "/" + file_name}

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _target_ok(self):
            path = urllib.parse.urlsplit(self.path).path
            return urllib.parse.unquote(path) in expected_paths

        def _serve(self, with_body):
            if not self._target_ok():
                self.send_error(404, "Not Found")
                return
            try:
                with open(file_path, "rb") as f:
                    data = f.read()
            except OSError:
                self.send_error(500, "File unreadable")
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if with_body:
                self.wfile.write(data)

        def do_GET(self):
            self._serve(with_body=True)

        def do_HEAD(self):
            self._serve(with_body=False)

        def log_message(self, *args):
            pass  # 保持输出干净，只留 SERVE_READY / SERVE_EXIT 机器可读行

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="临时本地服务器：经 http://127.0.0.1 提供单个 HTML 文件（浏览器 file:// 被拦截时的标准通道）"
    )
    parser.add_argument("html", help="要提供访问的 HTML 文件路径")
    parser.add_argument("--port", type=int, default=0, help="监听端口，默认 0 = 自动挑选空闲端口")
    parser.add_argument("--ttl", type=int, default=1800, help="自动退出秒数，默认 1800；0 = 不自动退出")
    args = parser.parse_args(argv)

    if not 0 <= args.port <= 65535:
        print("[ERROR] --port 须在 0~65535（0=自动）", file=sys.stderr)
        return 2
    if args.ttl < 0:
        print("[ERROR] --ttl 不能为负", file=sys.stderr)
        return 2

    html_path = os.path.abspath(args.html)
    if not os.path.isfile(html_path):
        print("[ERROR] 文件不存在：%s" % html_path, file=sys.stderr)
        return 2

    file_name = os.path.basename(html_path)
    encoded_name = urllib.parse.quote(file_name, safe="")

    try:
        httpd = ThreadingHTTPServer(("127.0.0.1", args.port), _make_handler(html_path, file_name))
    except OSError as exc:
        print("[ERROR] 无法绑定 127.0.0.1:%s（端口被占用或权限不足）：%s" % (args.port, exc), file=sys.stderr)
        return 3

    port = httpd.server_address[1]
    url = "http://127.0.0.1:%d/%s" % (port, encoded_name)
    print("SERVE_READY url=%s pid=%d" % (url, os.getpid()), flush=True)

    expired = {"flag": False}
    timer = None
    if args.ttl > 0:
        def _expire():
            expired["flag"] = True
            httpd.shutdown()

        timer = threading.Timer(args.ttl, _expire)
        timer.daemon = True
        timer.start()

    reason = "stop"
    try:
        httpd.serve_forever(poll_interval=0.5)
        if expired["flag"]:
            reason = "ttl"
    except KeyboardInterrupt:
        reason = "interrupt"
    finally:
        if timer is not None:
            timer.cancel()
        httpd.server_close()
        print("SERVE_EXIT reason=%s" % reason, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())