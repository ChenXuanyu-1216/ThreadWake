"""Desktop controls for Threadwake's Windows login service and PR review workflows."""
import json
import os
from datetime import datetime
from pathlib import Path
from queue import Empty, Queue
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk
from tkinter.scrolledtext import ScrolledText

from threadwake.github.poll import repository
from threadwake.paths import ROOT


START = "Start background service"
ENABLE = "Enable PR reviews"


def run_cli(*args):
    # pythonw starts the UI without a console. Use its matching python.exe for captured output.
    python = Path(sys.executable)
    if python.name.lower() == "pythonw.exe":
        python = python.with_name("python.exe")
    result = subprocess.run(
        [python, ROOT / "threadwake.py", "loop", *args], cwd=ROOT,
        env=dict(os.environ, PYTHONIOENCODING="utf-8"), stdin=subprocess.DEVNULL,
        capture_output=True, encoding="utf-8", errors="replace", timeout=120,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if result.returncode:
        details = "\n\n".join(filter(None, (result.stdout.strip(), result.stderr.strip())))
        raise ValueError(details or f"Exit {result.returncode}")
    return result.stdout.strip()


class Workbench:
    def __init__(self, root):
        self.root = root
        root.title("Threadwake Workbench")
        root.geometry("940x590")
        root.minsize(680, 430)
        self.results = Queue()
        self.busy = False
        self.state = {}
        self.rows = {}
        self.current = None
        self.last_item = None
        self.tab = tk.StringVar(value="Decisions")
        self.repo = tk.StringVar()
        self.health = tk.StringVar(value="Connecting to your local hub…")
        self.feedback = tk.StringVar()
        self.last_details = ""
        self.connection_error = ""
        frame = ttk.Frame(root, padding=18)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Threadwake Workbench", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(frame, textvariable=self.health, wraplength=800).pack(anchor="w", pady=(3, 12))
        repository_row = ttk.Frame(frame)
        repository_row.pack(fill="x", pady=(0, 7))
        ttk.Label(repository_row, text="Public GitHub repository (owner/repo)").pack(side="left", padx=(0, 8))
        self.repo_box = ttk.Combobox(repository_row, textvariable=self.repo, width=35)
        self.repo_box.pack(side="left", fill="x", expand=True)
        actions = ttk.Frame(frame)
        actions.pack(fill="x")
        self.buttons = {}
        for label, args in [
            (START, lambda: ("start",)),
            (ENABLE, lambda: ("github", "setup", self.selected_repo())),
            ("Poll now", lambda: ("github", "poll", self.selected_repo())),
            ("Refresh", tuple),
        ]:
            button = ttk.Button(actions, text=label, command=lambda a=args, l=label: self.submit(l, a()))
            button.pack(side="left", padx=(0, 6))
            self.buttons[label] = button
        feedback_row = ttk.Frame(frame)
        feedback_row.pack(fill="x", pady=(8, 0))
        self.details_button = ttk.Button(feedback_row, text="Show details", state="disabled",
                                         command=self.show_details)
        self.details_button.pack(side="right")
        ttk.Label(feedback_row, textvariable=self.feedback, wraplength=540).pack(side="left", fill="x", expand=True)
        body = ttk.Panedwindow(frame, orient="horizontal")
        body.pack(fill="both", expand=True, pady=(15, 6))
        left = ttk.Frame(body, width=340)
        right = ttk.Frame(body, padding=(12, 0, 0, 0))
        body.add(left, weight=2)
        body.add(right, weight=3)
        tabs = ttk.Frame(left)
        tabs.pack(fill="x", pady=(0, 5))
        for tab in ("Decisions", "Reviews", "Polls"):
            ttk.Radiobutton(tabs, text=tab, value=tab, variable=self.tab,
                            command=self.render).pack(side="left", padx=(0, 6))
        self.list = ttk.Treeview(left, columns=("id", "name"), show="headings", selectmode="browse")
        self.list.heading("id", text="ID")
        self.list.heading("name", text="Activity")
        self.list.column("id", width=48, stretch=False)
        self.list.column("name", width=210)
        scroll = ttk.Scrollbar(left, orient="vertical", command=self.list.yview)
        self.list.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.list.pack(fill="both", expand=True)
        self.list.bind("<<TreeviewSelect>>", lambda _event: self.select())
        self.details = ScrolledText(right, wrap="word", font=("Segoe UI", 11), width=36,
                                    relief="flat", padx=10, pady=10, state="disabled")
        self.details.pack(fill="both", expand=True)
        self.choices = ttk.Frame(right)
        self.choices.pack(fill="x")
        self.refresh_timer = None
        self.repo.trace_add("write", self.repository_changed)
        self.submit("Refresh", ())

    def submit(self, label, args):
        if self.busy:
            return
        if self.refresh_timer:
            self.root.after_cancel(self.refresh_timer)
            self.refresh_timer = None
        self.busy = True
        if label == "Poll now":
            self.tab.set("Polls")
            self.render()
        self.controls()
        if args:
            self.last_details = ""
            self.details_button.state(["disabled"])
            if label == START:
                self.feedback.set("Starting the hub and registering it for future Windows sign-ins…")
                self.buttons[START].configure(text="Starting…")
            else:
                self.feedback.set(label + "…")

        def work():
            output = ""
            error = ""
            try:
                if args:
                    output = run_cli(*args)
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                error = str(exc)
            try:
                state = json.loads(run_cli("status", "--json"))
                offline = ""
            except (OSError, ValueError, subprocess.SubprocessError) as exc:
                state, offline = {}, str(exc)
            self.results.put((label, output, error, state, offline))

        threading.Thread(target=work, daemon=True).start()
        self.root.after(80, self.finish)

    def finish(self):
        try:
            label, output, error, self.state, offline = self.results.get_nowait()
        except Empty:
            self.root.after(80, self.finish)
            return
        self.busy = False
        self.buttons[START].configure(text=START)
        self.connection_error = offline
        repos = sorted(line["id"].removeprefix("github-poll:") for line in self.state.get("lines", [])
                       if line["id"].startswith("github-poll:"))
        self.repo_box.configure(values=repos)
        if repos and not self.repo.get():
            self.repo.set(repos[0])
        schedule = self.schedule()
        self.update_health()
        if label != "Refresh":
            if error:
                message = f"{label} failed. Select Show details for the command error."
            elif offline:
                message = f"{label} finished. The workbench could not verify the hub connection."
            elif label == START:
                message = "Service started. " + ("PR reviews are configured for this repository." if schedule
                                                else "Choose a public repository to enable PR reviews.")
            elif label == ENABLE:
                message = "Repository configured. Poll now becomes available when the hub loads its schedule."
            elif label == "Poll now":
                message = "Poll queued. Its result appears in Polls."
            elif label == "Read full report":
                message = "Review report opened."
            else:
                message = output or "Done."
            self.feedback.set(message)
            self.last_details = "\n\n".join(part for part in (message, output, error, offline) if part)
        elif not self.last_details and offline:
            self.feedback.set("Connection check failed. Select Show details for the error.")
        self.details_button.state(["!disabled" if self.last_details or offline else "disabled"])
        if label == "Refresh" and not self.last_details and not offline:
            self.feedback.set("")
        if label == "Read full report" and output:
            self.show_text("Threadwake review report", output)
        self.render()
        self.refresh_timer = self.root.after(15000, lambda: self.submit("Refresh", ()))

    def selected_repo(self):
        try:
            return repository(self.repo.get().strip())
        except ValueError:
            return None

    def repository_changed(self, *_args):
        self.update_health()
        self.render()

    def schedule(self):
        repo = self.selected_repo()
        return next((line for line in self.state.get("lines", []) if line["id"] == f"github-poll:{repo}"), None)

    def update_health(self):
        schedule = self.schedule()
        if self.connection_error:
            health = "Cannot connect to the local hub. Use Start background service or check the details."
        elif not self.state:
            health = "Connecting to your local hub…"
        elif not schedule:
            health = "Hub online   ·   Choose a public repository to enable PR reviews."
        elif schedule.get("paused"):
            health = "Hub online   ·   Polling paused for the selected repository"
        else:
            when = datetime.fromisoformat(schedule["next"].replace("Z", "+00:00")).astimezone().strftime("%H:%M")
            health = f"Hub online   ·   Next poll at {when} local time"
        self.health.set(health)

    def controls(self):
        schedule = self.schedule()
        self.repo_box.state(["disabled" if self.busy else "!disabled"])
        for label, button in self.buttons.items():
            enabled = not self.busy
            if label == START:
                enabled = enabled and not self.state
            elif label == "Poll now":
                enabled = enabled and bool(schedule) and not schedule.get("paused")
            elif label == ENABLE:
                enabled = enabled and bool(self.state) and bool(self.selected_repo()) and not schedule
            button.state(["!disabled" if enabled else "disabled"])
        for button in self.choices.winfo_children():
            button.state(["disabled" if self.busy else "!disabled"])

    def render(self):
        tab = self.tab.get()
        selected = self.current if self.last_item == tab else None
        if tab == "Decisions":
            items = self.state.get("cards", [])
        else:
            role = "review" if tab == "Reviews" else "poll"
            rule = f"github-{role}:{self.selected_repo()}"
            items = [run for run in self.state.get("runs", []) if run["rule"] == rule]
        self.rows = {str(item["id"]): item for item in items}
        self.list.delete(*self.list.get_children())
        for key, item in self.rows.items():
            name = item.get("title") or item.get("summary") or item.get("error") or item.get("state")
            self.list.insert("", "end", iid=key, values=(key, name))
        self.last_item = tab
        if items:
            self.list.selection_set(selected if selected in self.rows else next(iter(self.rows)))
        self.select()
        self.controls()

    def select(self):
        selection = self.list.selection()
        self.current = selection[0] if selection else None
        item = self.rows.get(self.current)
        for button in self.choices.winfo_children():
            button.destroy()
        text = "Connect to the hub to view activity." if not self.state else {
            "Decisions": "No decisions waiting.",
            "Reviews": "No reviews for the selected repository in recent activity.",
            "Polls": "No polls for the selected repository in recent activity.",
        }[self.tab.get()]
        if item and self.tab.get() == "Decisions":
            text = f"{item['title']}\n\n{item.get('text', '')}"
            for index, option in enumerate(item.get("options", []), 1):
                args = ("answer", str(item["id"]))
                if item.get("kind") == "ask":
                    args += (str(index),)
                self.action(option, "Answer decision", args)
        elif item:
            text = "\n\n".join(str(value) for value in (
                f"Run {item['id']}  ·  {item['state']}", item.get("summary"), item.get("error"),
                *[e.get("link") for e in item.get("events", [])]) if value)
            if self.tab.get() == "Reviews" and item["state"] == "done":
                self.action("Read full report", "Read full report", ("github", "report", str(item["id"])))
        self.details.configure(state="normal")
        self.details.delete("1.0", "end")
        self.details.insert("1.0", text)
        self.details.configure(state="disabled")

    def action(self, text, label, args):
        button = ttk.Button(self.choices, text=text, command=lambda: self.submit(label, args))
        button.pack(fill="x", pady=(4, 0))
        if self.busy:
            button.state(["disabled"])

    def show_details(self):
        details = self.last_details
        if self.connection_error and self.connection_error not in details:
            details = "\n\n".join(filter(None, (details, self.connection_error)))
        self.show_text("Threadwake action details", details)

    def show_text(self, title, output):
        window = tk.Toplevel(self.root)
        window.title(title)
        view = ScrolledText(window, wrap="word", font=("Segoe UI", 11), padx=14, pady=14)
        view.pack(fill="both", expand=True)
        view.insert("1.0", output)
        view.configure(state="disabled")


def main():
    root = tk.Tk()
    Workbench(root)
    root.mainloop()
