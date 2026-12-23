import os
import time
import threading
import urllib.request
import webbrowser

URL = "http://127.0.0.1:8782/"

def ready():
    try:
        with urllib.request.urlopen(URL, timeout=1) as response:
            return b"EvalLoop" in response.read()
    except OSError:
        return False

def open_when_ready():
    for _ in range(90):
        if ready():
            webbrowser.open(URL)
            return
        time.sleep(0.5)

if __name__ == "__main__":
    import uvicorn
    if ready():
        webbrowser.open(URL)
    else:
        threading.Thread(target=open_when_ready, daemon=True).start()
        uvicorn.run("app:app", host="127.0.0.1", port=8782)
