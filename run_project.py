"""Medicine Alternative Finder - start here.

    python run_project.py        (or double-click this file)

Asks your name, age and country, then opens the medicine finder in your browser.
First run: creates Python_App/.venv and installs pandas + flask automatically.
"""
import ast
import json
import os
import re
import subprocess
import sys
import threading
import urllib.parse
import webbrowser

ROOT = os.path.dirname(os.path.abspath(__file__))
PY_APP = os.path.join(ROOT, "Python_App")
PROFILE_FILE = os.path.join(PY_APP, "user_profile.json")   # remembered for next time (this computer only)
IS_WIN = os.name == "nt"
VENV_PY = os.path.join(PY_APP, ".venv", "Scripts" if IS_WIN else "bin", "python.exe" if IS_WIN else "python")
NO_WINDOW = 0x08000000 if IS_WIN else 0  # CREATE_NO_WINDOW

try:
    import tkinter as tk
    from tkinter import ttk
except ImportError:
    print("Tkinter is missing. Reinstall Python from python.org with 'tcl/tk' ticked,")
    print("or run the web app directly:  cd Python_App  &&  python run.py")
    sys.exit(1)


def load_countries():
    """[(code, name)] for every country that has data, read from main.py without importing pandas."""
    with open(os.path.join(PY_APP, "main.py"), encoding="utf-8") as f:
        tree = ast.parse(f.read())
    countries = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "COUNTRIES" for t in node.targets):
            countries = ast.literal_eval(node.value)
    return [(cc, c["name"]) for cc, c in countries.items()
            if os.path.exists(os.path.join(PY_APP, "data", f"{cc}.csv"))]


def load_profile():
    try:
        with open(PROFILE_FILE, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


class App:
    BLUE, DARK, LIGHT, GREEN, RED, MUTED = "#2b6cb0", "#1a365d", "#f0f4f8", "#2f855a", "#c53030", "#718096"
    PICK = "Select your country"

    def __init__(self, root):
        self.root = root
        self.proc = None
        self.url = None
        self.started = False
        self.countries = load_countries()
        saved = load_profile()

        root.title("Medicine Alternative Finder")
        root.geometry("440x610")
        root.resizable(False, False)
        root.configure(bg=self.LIGHT)
        icon = os.path.join(PY_APP, "app_icon.ico")
        if IS_WIN and os.path.exists(icon):
            try:
                root.iconbitmap(icon)
            except tk.TclError:
                pass

        hdr = tk.Frame(root, bg=self.BLUE, padx=24, pady=18)
        hdr.pack(fill="x")
        tk.Label(hdr, text="Medicine Alternative Finder", font=("Segoe UI", 16, "bold"),
                 fg="white", bg=self.BLUE).pack(anchor="w")
        tk.Label(hdr, text="Find cheaper alternatives for your medicines", font=("Segoe UI", 10),
                 fg="#dbe7f5", bg=self.BLUE).pack(anchor="w")

        body = tk.Frame(root, bg=self.LIGHT, padx=24, pady=16)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Welcome! Tell us about you", font=("Segoe UI", 12, "bold"),
                 fg=self.DARK, bg=self.LIGHT).pack(anchor="w", pady=(0, 6))

        self.name = self._field(body, "Your name", saved.get("name", ""))
        self.age = self._field(body, "Your age", str(saved.get("age", "")))
        tk.Label(body, text="Your country", font=("Segoe UI", 10, "bold"), fg=self.DARK,
                 bg=self.LIGHT).pack(anchor="w", pady=(10, 2))
        names = [n for _, n in self.countries]
        self.country = ttk.Combobox(body, values=names, state="readonly", font=("Segoe UI", 11))
        self.country.set(dict(self.countries).get(saved.get("country"), self.PICK))
        self.country.pack(fill="x", ipady=4)
        tk.Label(body, text="You can change the country any time in the app.", font=("Segoe UI", 9),
                 fg=self.MUTED, bg=self.LIGHT).pack(anchor="w")

        self.error = tk.Label(body, text="", font=("Segoe UI", 9), fg=self.RED, bg=self.LIGHT,
                              anchor="w", justify="left", wraplength=380)
        self.error.pack(fill="x", pady=(8, 0))
        self.start_btn = tk.Button(body, text="Start", command=self.start, font=("Segoe UI", 12, "bold"),
                                   bg=self.BLUE, fg="white", activebackground=self.DARK, activeforeground="white",
                                   relief="flat", bd=0, pady=8, cursor="hand2")
        self.start_btn.pack(fill="x", pady=(6, 0))
        self.status = tk.Label(body, text="", font=("Segoe UI", 10), fg=self.DARK, bg=self.LIGHT,
                               wraplength=380, justify="left", anchor="w")
        self.status.pack(fill="x", pady=(10, 0))
        self.open_btn = tk.Button(body, text="Open the finder again", command=self.open_again,
                                  font=("Segoe UI", 10, "underline"), fg=self.BLUE, bg=self.LIGHT, bd=0,
                                  relief="flat", activebackground=self.LIGHT, cursor="hand2")

        tk.Label(root, text="Saved only on this computer. Check with a pharmacist or doctor before switching. "
                            "Never stop or change a prescribed medicine on your own.",
                 font=("Segoe UI", 8), fg=self.MUTED, bg=self.LIGHT, wraplength=400).pack(pady=8)
        root.bind("<Return>", lambda e: self.start())
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        (self.name if not self.name.get() else self.start_btn).focus_set()

    def _field(self, parent, label, value):
        tk.Label(parent, text=label, font=("Segoe UI", 10, "bold"), fg=self.DARK,
                 bg=self.LIGHT).pack(anchor="w", pady=(10, 2))
        entry = tk.Entry(parent, font=("Segoe UI", 11), relief="solid", bd=1)
        entry.insert(0, value)
        entry.pack(fill="x", ipady=5)
        return entry

    def ui(self, fn):
        """Run fn on the window's thread (safe from worker threads)."""
        self.root.after(0, fn)

    # --- start -----------------------------------------------------------------
    def start(self):
        if self.started:
            return
        name = re.sub(r"\s+", " ", self.name.get().strip())
        age = self.age.get().strip()
        code = {n: cc for cc, n in self.countries}.get(self.country.get())
        problems = []
        if not 2 <= len(name) <= 50 or not all(ch.isalpha() or ch in " .'-" for ch in name):
            problems.append("Please enter your name (2-50 letters).")
        if not age.isdigit() or not 1 <= int(age) <= 120:
            problems.append("Please enter an age between 1 and 120.")
        if not code:
            problems.append("Please select your country.")
        self.error.configure(text="\n".join(problems))
        if problems:
            return

        profile = dict(load_profile(), name=name, age=int(age), country=code)
        try:
            with open(PROFILE_FILE, "w", encoding="utf-8") as f:
                json.dump(profile, f, ensure_ascii=False)
        except OSError:
            pass
        self.started = True
        for w in (self.name, self.age, self.start_btn):
            w.configure(state="disabled")
        self.country.configure(state="disabled")
        self.status.configure(text=f"Hi {name.split()[0]}! Getting ready...", fg=self.DARK)
        page = "/?" + urllib.parse.urlencode({"country": code, "name": name, "age": int(age)})
        threading.Thread(target=self._run, args=(page, name.split()[0]), daemon=True).start()

    def _run(self, page, first):
        try:
            if not self._setup():
                return
            self.ui(lambda: self.status.configure(text="Opening the finder in your browser..."))
            self.proc = subprocess.Popen([VENV_PY, "-u", "run.py", page], cwd=PY_APP, stdout=subprocess.PIPE,
                                         stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, text=True,
                                         encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
            for line in self.proc.stdout:
                m = re.search(r"http://127\.0\.0\.1:\d+", line)
                if m and not self.url:
                    self.url = m.group(0)
                    self.ui(lambda: self._running(first))
            if self.proc is not None:
                self.ui(lambda: self._failed("The finder stopped unexpectedly. Close this window and try again."))
        except Exception as e:  # show the problem instead of crashing the window
            msg = f"Could not start: {e}"
            self.ui(lambda: self._failed(msg))

    def _setup(self):
        """Create the Python environment and install pandas + flask on the first run."""
        if os.path.exists(VENV_PY):
            ok = subprocess.run([VENV_PY, "-c", "import pandas, flask"], capture_output=True,
                                creationflags=NO_WINDOW).returncode == 0
            if ok:
                return True
        self.ui(lambda: self.status.configure(text="First run: installing what the app needs "
                                                   "(one time, needs internet, about a minute)..."))
        steps = ([] if os.path.exists(VENV_PY) else [[sys.executable, "-m", "venv", ".venv"]]) + [
            [VENV_PY, "-m", "pip", "install", "--disable-pip-version-check", "-q", "-r", "requirements.txt"]]
        for cmd in steps:
            r = subprocess.run(cmd, cwd=PY_APP, capture_output=True, text=True, creationflags=NO_WINDOW)
            if r.returncode != 0:
                msg = (r.stderr or r.stdout).strip().splitlines()[-1:] or ["unknown error"]
                self.ui(lambda: self._failed("Setup failed: " + msg[0]))
                return False
        return True

    def _running(self, first):
        self.status.configure(text=f"Hi {first}! The finder is open in your browser.\n"
                                   "Keep this window open while you use it; close it to stop.", fg=self.GREEN)
        self.open_btn.pack(anchor="w", pady=(6, 0))

    def _failed(self, text):
        self.proc = None
        self.status.configure(text=text, fg=self.RED)

    def open_again(self):
        if self.url:
            webbrowser.open(self.url + "/")

    def on_close(self):
        proc, self.proc = self.proc, None
        if proc and proc.poll() is None:
            proc.terminate()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
