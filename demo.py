"""Local, temporary demonstration launcher. No installation or device discovery."""
import argparse
import os
import secrets
import tempfile
import threading
import webbrowser

os.environ["NAS_PROFILE"] = "demo"

from waitress import create_server
from app import create_app
from src.protection import worker
from src.storage import MIB


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="yucun-demo-") as root:
        app = create_app(root)
        app.config.update(TRUSTED_HOSTS=["127.0.0.1"], SESSION_COOKIE_SECURE=False,
                          SESSION_COOKIE_NAME="yucun_" + secrets.token_hex(8))
        server = create_server(app, host="127.0.0.1", port=0, max_request_body_size=132*MIB)
        url = f"http://127.0.0.1:{server.effective_port}/"
        with worker(root):
            thread = threading.Thread(target=server.run, daemon=True)
            thread.start()
            try:
                print("屿存 NAS  ·  临时演示", url, flush=True)
                print("请在浏览器创建测试账号。进入「版本与整理」后导入版本样例。")
                if not args.no_browser:
                    try:
                        webbrowser.open(url)
                    except (OSError, webbrowser.Error):
                        print("请手动打开上方地址。")
                input("保持此窗口开启。体验结束后在此按回车退出并清理临时数据。")
            except (KeyboardInterrupt, EOFError):
                pass
            finally:
                server.task_dispatcher.shutdown()
                server.close()
                thread.join(timeout=2)


if __name__ == "__main__":
    main()
