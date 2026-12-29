"""Desktop launcher: starts the web app on a free port and opens it in the browser.

    python run.py                         # opens the start page
    python run.py "/?country=CA"          # opens this page instead (used by run_project.py)
"""
import socket
import sys
import threading
import time
import urllib.request
import webbrowser


def find_free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_for_server(port, timeout=30):
    start = time.time()
    while time.time() - start < timeout:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=2)
            return True
        except Exception:
            time.sleep(0.3)
    return False


def open_browser(port, path="/"):
    if wait_for_server(port):
        webbrowser.open(f"http://127.0.0.1:{port}{path}")


def main():
    port = find_free_port()
    from app import app  # loads the dataset (takes a second)

    print(f"AltMedRecommender running at http://127.0.0.1:{port}  (close this window to stop)")
    path = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].startswith("/") else "/"
    threading.Thread(target=open_browser, args=[port, path], daemon=True).start()
    app.run(host="127.0.0.1", port=port, debug=False)


if __name__ == "__main__":
    main()
