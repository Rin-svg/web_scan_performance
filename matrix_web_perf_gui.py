#!/usr/bin/env python3
"""
Matrix Web Performance Analyzer
================================
Interface graphique (CustomTkinter) façon terminal Matrix pour diagnostiquer
les causes de lenteur d'un site web : réseau (DNS/TCP/TLS), serveur (TTFB),
et frontend (ressources bloquantes, poids, cache...).

Installation :
    pip install customtkinter requests beautifulsoup4

Lancement :
    python3 matrix_web_perf_gui.py
"""

import queue
import random
import socket
import ssl
import threading
import time
from dataclasses import dataclass
from typing import Callable, List, Optional
from urllib.parse import urljoin, urlparse

import customtkinter as ctk
import requests
import tkinter as tk
from bs4 import BeautifulSoup

# ---------------------------------------------------------------------------
# PALETTE "MATRIX"
# ---------------------------------------------------------------------------
BG_BLACK = "#000000"
BG_PANEL = "#040A04"
GREEN_BRIGHT = "#00FF41"
GREEN_MID = "#00CC33"
GREEN_DIM = "#0A5C1F"
GREEN_DARK = "#062B0A"
RED_CRIT = "#FF3131"
AMBER_WARN = "#FFB000"
CYAN_INFO = "#39D0FF"
FONT_FAMILY = "Consolas"

USER_AGENT = "Mozilla/5.0 (compatible; WebPerfAnalyzer/1.0; +diagnostic-tool)"


# ---------------------------------------------------------------------------
# MOTEUR D'ANALYSE
# ---------------------------------------------------------------------------
@dataclass
class TimingResult:
    dns_ms: float = 0.0
    tcp_ms: float = 0.0
    tls_ms: float = 0.0
    ttfb_ms: float = 0.0
    download_ms: float = 0.0
    total_ms: float = 0.0


@dataclass
class Issue:
    severity: str  # "critical" | "warning" | "info"
    category: str
    message: str
    detail: str = ""


class WebPerformanceAnalyzer:
    def __init__(self, url: str, timeout: int = 15, log_fn: Optional[Callable[[str], None]] = None):
        self.url = url if url.startswith("http") else f"https://{url}"
        self.parsed = urlparse(self.url)
        self.timeout = timeout
        self.issues: List[Issue] = []
        self.timing = TimingResult()
        self.response: Optional[requests.Response] = None
        self.soup: Optional[BeautifulSoup] = None
        self.sampled_bytes = 0
        self.sampled_count = 0
        self.log_fn = log_fn or (lambda msg: None)

    def log(self, msg: str):
        self.log_fn(msg)

    def add_issue(self, severity: str, category: str, message: str, detail: str = ""):
        self.issues.append(Issue(severity, category, message, detail))

    def measure_connection_timing(self):
        hostname = self.parsed.hostname
        if not hostname:
            self.add_issue("critical", "URL", "URL invalide ou non résolue.")
            return
        port = self.parsed.port or (443 if self.parsed.scheme == "https" else 80)

        self.log(f"[*] Résolution DNS de {hostname}...")
        t0 = time.perf_counter()
        try:
            ip = socket.gethostbyname(hostname)
        except socket.gaierror as e:
            self.add_issue("critical", "DNS", f"Résolution DNS échouée : {e}")
            self.log(f"[!] DNS échoué : {e}")
            return
        t1 = time.perf_counter()
        self.timing.dns_ms = (t1 - t0) * 1000
        self.log(f"[+] DNS résolu ({ip}) en {self.timing.dns_ms:.1f} ms")

        self.log("[*] Connexion TCP...")
        try:
            sock = socket.create_connection((ip, port), timeout=self.timeout)
        except OSError as e:
            self.add_issue("critical", "Connexion", f"Connexion TCP échouée : {e}")
            self.log(f"[!] TCP échoué : {e}")
            return
        t2 = time.perf_counter()
        self.timing.tcp_ms = (t2 - t1) * 1000
        self.log(f"[+] TCP connecté en {self.timing.tcp_ms:.1f} ms")

        if self.parsed.scheme == "https":
            self.log("[*] Poignée de main TLS...")
            try:
                context = ssl.create_default_context()
                ssock = context.wrap_socket(sock, server_hostname=hostname)
                ssock.close()
            except (ssl.SSLError, OSError) as e:
                self.add_issue("warning", "TLS", f"Poignée de main TLS échouée : {e}")
                self.log(f"[!] TLS échoué : {e}")
                sock.close()
                return
            t3 = time.perf_counter()
            self.timing.tls_ms = (t3 - t2) * 1000
            self.log(f"[+] TLS établi en {self.timing.tls_ms:.1f} ms")
        else:
            sock.close()

        if self.timing.dns_ms > 100:
            self.add_issue("warning", "DNS", f"Résolution DNS lente ({self.timing.dns_ms:.0f} ms)",
                            "DNS plus rapide, ou mise en cache/prefetch côté client.")
        if self.timing.tcp_ms > 150:
            self.add_issue("warning", "Réseau", f"Connexion TCP lente ({self.timing.tcp_ms:.0f} ms)",
                            "Serveur géographiquement éloigné — envisager un CDN.")
        if self.timing.tls_ms > 200:
            self.add_issue("warning", "TLS", f"Poignée de main TLS lente ({self.timing.tls_ms:.0f} ms)",
                            "Vérifier session resumption / OCSP stapling / certificat trop lourd.")

    def fetch_page(self):
        headers = {"User-Agent": USER_AGENT}
        self.log("[*] Envoi de la requête HTTP GET...")
        t0 = time.perf_counter()
        try:
            resp = requests.get(self.url, headers=headers, timeout=self.timeout,
                                 stream=True, allow_redirects=True)
        except requests.RequestException as e:
            self.add_issue("critical", "Requête", f"Échec de la requête HTTP : {e}")
            self.log(f"[!] Requête échouée : {e}")
            return
        ttfb_t = time.perf_counter()
        content = resp.content
        t1 = time.perf_counter()

        self.timing.ttfb_ms = (ttfb_t - t0) * 1000
        self.timing.download_ms = (t1 - ttfb_t) * 1000
        self.timing.total_ms = (t1 - t0) * 1000
        self.response = resp
        self.log(f"[+] TTFB : {self.timing.ttfb_ms:.1f} ms")
        self.log(f"[+] Téléchargement : {len(content)/1024:.0f} Ko en {self.timing.download_ms:.1f} ms")

        if len(resp.history) > 2:
            self.add_issue("warning", "Redirections", f"{len(resp.history)} redirections avant la page finale",
                            "Chaque redirection = un aller-retour réseau complet en plus.")

        if self.timing.ttfb_ms > 600:
            self.add_issue("critical", "Serveur", f"TTFB élevé ({self.timing.ttfb_ms:.0f} ms)",
                            "Le backend met du temps à répondre : requêtes DB lentes, absence de cache serveur, ressources insuffisantes.")
        elif self.timing.ttfb_ms > 300:
            self.add_issue("warning", "Serveur", f"TTFB moyen ({self.timing.ttfb_ms:.0f} ms)")

        if not resp.headers.get("Content-Encoding"):
            self.add_issue("warning", "Compression", "Pas de compression (gzip/br) sur la réponse",
                            "Activer la compression peut réduire la taille de 60-80%.")

        if not resp.headers.get("Cache-Control"):
            self.add_issue("info", "Cache", "Aucun en-tête Cache-Control détecté",
                            "Sans cache, chaque visite retélécharge tout depuis zéro.")

        size_kb = len(content) / 1024
        if size_kb > 2000:
            self.add_issue("warning", "Poids", f"HTML volumineux ({size_kb:.0f} Ko)",
                            "Réduire/minifier le HTML, ou générer moins de markup côté serveur.")

        if self.timing.total_ms > 3000:
            self.add_issue("critical", "Global", f"Chargement total lent ({self.timing.total_ms/1000:.1f} s)")

        self.soup = BeautifulSoup(content, "html.parser")

    def analyze_html(self):
        if not self.soup:
            return
        self.log("[*] Analyse du HTML (rendu, images, scripts tiers)...")
        soup = self.soup

        head = soup.find("head")
        if head:
            blocking_css = head.find_all("link", rel="stylesheet")
            blocking_js = [s for s in head.find_all("script")
                           if s.get("src") and not s.get("async") and not s.get("defer")]
            if len(blocking_css) > 5:
                self.add_issue("warning", "Rendu", f"{len(blocking_css)} feuilles CSS bloquantes dans <head>",
                                "Regrouper/minifier le CSS, différer les styles non critiques.")
            if blocking_js:
                self.add_issue("critical", "Rendu", f"{len(blocking_js)} script(s) JS bloquants dans <head>",
                                "Ajouter async/defer, ou déplacer les <script> en fin de <body>.")

        images = soup.find_all("img")
        if images:
            no_dim = [i for i in images if not (i.get("width") and i.get("height"))]
            no_lazy = [i for i in images if i.get("loading") != "lazy"]
            if len(no_dim) / len(images) > 0.5:
                self.add_issue("warning", "Images", f"{len(no_dim)}/{len(images)} images sans dimensions définies",
                                "Provoque des décalages de mise en page (layout shift) pendant le chargement.")
            if len(images) > 10 and len(no_lazy) > 5:
                self.add_issue("info", "Images", f"{len(no_lazy)} images sans lazy loading",
                                'Ajouter loading="lazy" sur les images hors écran.')

        scripts_with_src = soup.find_all("script", src=True)
        third_party = set()
        for s in scripts_with_src:
            domain = urlparse(urljoin(self.url, s["src"])).netloc
            if domain and domain != self.parsed.netloc:
                third_party.add(domain)
        if len(third_party) > 5:
            self.add_issue("warning", "Tiers", f"{len(third_party)} domaines tiers chargent des scripts",
                            "Chaque domaine ajoute DNS + connexion. Vérifier trackers/pubs non essentiels.")

        total_scripts = len(soup.find_all("script"))
        if total_scripts > 30:
            self.add_issue("warning", "JavaScript", f"{total_scripts} balises <script> au total",
                            "Regrouper/minifier le JS, envisager du code-splitting.")

    def sample_resource_weights(self, max_resources: int = 15):
        if not self.soup:
            return
        resources = []
        for tag, attr in [("script", "src"), ("link", "href"), ("img", "src")]:
            for el in self.soup.find_all(tag):
                val = el.get(attr)
                if val:
                    full = urljoin(self.url, val)
                    if full.startswith("http"):
                        resources.append(full)
        resources = list(dict.fromkeys(resources))[:max_resources]
        self.log(f"[*] Échantillonnage du poids de {len(resources)} ressources...")

        total_bytes = 0
        counted = 0
        slow = []
        for r in resources:
            try:
                t0 = time.perf_counter()
                resp = requests.head(r, timeout=5, allow_redirects=True,
                                      headers={"User-Agent": USER_AGENT})
                t1 = time.perf_counter()
                size = int(resp.headers.get("Content-Length", 0))
                total_bytes += size
                counted += 1
                if (t1 - t0) * 1000 > 500:
                    slow.append((r, (t1 - t0) * 1000))
            except requests.RequestException:
                continue

        self.sampled_bytes = total_bytes
        self.sampled_count = counted

        for r, ms in slow[:5]:
            name = r.split("/")[-1] or r
            self.add_issue("warning", "Ressources", f"Ressource lente : {name} ({ms:.0f} ms)")

        if total_bytes > 3_000_000:
            self.add_issue("critical", "Poids",
                            f"Échantillon de {counted} ressources ≈ {total_bytes/1_000_000:.1f} Mo",
                            "Compresser/redimensionner les images, minifier JS/CSS.")

    def run(self):
        self.measure_connection_timing()
        self.fetch_page()
        if self.response is not None:
            self.analyze_html()
            self.sample_resource_weights()
        self.log(f"[+] Analyse terminée. Score : {self.score()}/100")
        return self

    def score(self) -> int:
        s = 100
        for issue in self.issues:
            s -= {"critical": 15, "warning": 7, "info": 2}[issue.severity]
        return max(0, s)


# ---------------------------------------------------------------------------
# ANIMATION "MATRIX RAIN"
# ---------------------------------------------------------------------------
class MatrixRain(tk.Canvas):
    CHARS = "01ABCDEFGHIJKLMNOPQRSTUVWXYZ!@#$%&*+-<>/\\?"

    def __init__(self, master, **kwargs):
        super().__init__(master, bg=BG_BLACK, highlightthickness=0, **kwargs)
        self.font_size = 15
        self.trail_len = 14
        self.columns = []
        self.height = 1
        self._running = False
        self.bind("<Configure>", self._on_resize)

    def _on_resize(self, event):
        self._setup_columns(event.width, event.height)

    def _setup_columns(self, width, height):
        n_cols = max(1, width // self.font_size)
        self.columns = [
            {"x": i * self.font_size, "y": random.randint(-100, 0)}
            for i in range(n_cols)
        ]
        self.height = height

    def start(self):
        self._running = True
        self.update_idletasks()
        w, h = self.winfo_width(), self.winfo_height()
        if w > 1 and h > 1 and not self.columns:
            self._setup_columns(w, h)
        self._tick()

    def stop(self):
        self._running = False

    def _tick(self):
        if not self._running:
            return
        self.delete("all")
        for col in self.columns:
            x, y = col["x"], col["y"]
            for i in range(self.trail_len):
                cy = y - i * self.font_size
                if cy < -self.font_size or cy > self.height:
                    continue
                ch = random.choice(self.CHARS)
                if i == 0:
                    color = GREEN_BRIGHT
                else:
                    shade = max(20, 220 - i * 16)
                    color = f"#00{shade:02x}00"
                self.create_text(x, cy, text=ch, fill=color,
                                  font=(FONT_FAMILY, self.font_size), anchor="n")
            col["y"] += self.font_size
            if col["y"] - self.trail_len * self.font_size > self.height:
                col["y"] = random.randint(-100, -10)
        self.after(50, self._tick)


# ---------------------------------------------------------------------------
# APPLICATION
# ---------------------------------------------------------------------------
class MatrixApp(ctk.CTk):
    def __init__(self):
        super().__init__()
        self.title("root@matrix:~$ web_perf_analyzer.py")
        self.geometry("1000x740")
        self.minsize(760, 560)
        self.configure(fg_color=BG_BLACK)

        self.msg_queue: "queue.Queue" = queue.Queue()
        self.analyzing = False

        self._build_boot_screen()

    # ----- ÉCRAN DE DÉMARRAGE -----
    def _build_boot_screen(self):
        self.boot_frame = ctk.CTkFrame(self, fg_color=BG_BLACK, corner_radius=0)
        self.boot_frame.pack(fill="both", expand=True)

        self.rain = MatrixRain(self.boot_frame)
        self.rain.pack(fill="both", expand=True)

        self.boot_text_frame = ctk.CTkFrame(self.boot_frame, fg_color=BG_BLACK, height=160, corner_radius=0)
        self.boot_text_frame.pack(fill="x", side="bottom")
        self.boot_text_frame.pack_propagate(False)

        self.boot_label = ctk.CTkLabel(
            self.boot_text_frame, text="", justify="left", anchor="w",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14),
            text_color=GREEN_BRIGHT, fg_color=BG_BLACK
        )
        self.boot_label.pack(fill="both", expand=True, padx=20, pady=10)

        self.after(250, self.rain.start)
        self.boot_lines = [
            "> INITIALISATION DU SYSTEME...",
            "> CHARGEMENT DES MODULES RESEAU... OK",
            "> CHARGEMENT DU MOTEUR D'ANALYSE HTTP... OK",
            "> CHARGEMENT DU PARSEUR HTML... OK",
            "> WEB PERFORMANCE ANALYZER v1.0",
            "> PRET.",
        ]
        self.after(400, lambda: self._play_boot_sequence(0))

    def _play_boot_sequence(self, i):
        if i < len(self.boot_lines):
            self.boot_label.configure(text="\n".join(self.boot_lines[: i + 1]))
            self.after(380, lambda: self._play_boot_sequence(i + 1))
        else:
            self.after(600, self._enter_main_screen)

    def _enter_main_screen(self):
        self.rain.stop()
        self.boot_frame.destroy()
        self._build_main_screen()

    # ----- ÉCRAN PRINCIPAL -----
    def _build_main_screen(self):
        main = ctk.CTkFrame(self, fg_color=BG_BLACK, corner_radius=0)
        main.pack(fill="both", expand=True, padx=16, pady=16)
        main.grid_columnconfigure(0, weight=1)
        main.grid_rowconfigure(3, weight=1)
        self.main_frame = main

        header = ctk.CTkLabel(
            main,
            text="╔════════════════════════════════════════════╗\n"
                 "║   WEB PERFORMANCE ANALYZER — MATRIX MODE    ║\n"
                 "╚════════════════════════════════════════════╝",
            font=ctk.CTkFont(family=FONT_FAMILY, size=14, weight="bold"),
            text_color=GREEN_BRIGHT, fg_color=BG_BLACK, justify="left",
        )
        header.grid(row=0, column=0, sticky="w", pady=(0, 10))

        # -- Ligne URL --
        input_frame = ctk.CTkFrame(main, fg_color=BG_BLACK, corner_radius=0)
        input_frame.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        input_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(input_frame, text="CIBLE_URL >",
                     font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
                     text_color=GREEN_MID, fg_color=BG_BLACK).grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.url_entry = ctk.CTkEntry(
            input_frame, placeholder_text="exemple.com", font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            fg_color=BG_PANEL, text_color=GREEN_BRIGHT, border_color=GREEN_DIM, border_width=1,
        )
        self.url_entry.grid(row=0, column=1, sticky="ew", padx=(0, 8))
        self.url_entry.bind("<Return>", lambda e: self._on_analyze())

        self.analyze_btn = ctk.CTkButton(
            input_frame, text="[ ANALYSER ]", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            fg_color=BG_PANEL, hover_color=GREEN_DARK, text_color=GREEN_BRIGHT,
            border_color=GREEN_BRIGHT, border_width=1, corner_radius=4,
            command=self._on_analyze,
        )
        self.analyze_btn.grid(row=0, column=2)

        # -- Ligne comparaison --
        compare_frame = ctk.CTkFrame(main, fg_color=BG_BLACK, corner_radius=0)
        compare_frame.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        compare_frame.grid_columnconfigure(1, weight=1)

        self.compare_var = ctk.BooleanVar(value=False)
        self.compare_switch = ctk.CTkSwitch(
            compare_frame, text="MODE COMPARAISON", command=self._toggle_compare,
            variable=self.compare_var, font=ctk.CTkFont(family=FONT_FAMILY, size=12),
            text_color=GREEN_MID, fg_color=BG_PANEL, progress_color=GREEN_DIM,
            button_color=GREEN_BRIGHT, button_hover_color=GREEN_BRIGHT,
        )
        self.compare_switch.grid(row=0, column=0, sticky="w")

        self.compare_entry = ctk.CTkEntry(
            compare_frame, placeholder_text="site-a-comparer.com", font=ctk.CTkFont(family=FONT_FAMILY, size=13),
            fg_color=BG_PANEL, text_color=GREEN_BRIGHT, border_color=GREEN_DIM, border_width=1,
            state="disabled",
        )
        self.compare_entry.grid(row=0, column=1, sticky="ew", padx=(10, 0))

        # -- Console --
        self.console = ctk.CTkTextbox(
            main, fg_color=BG_PANEL, text_color=GREEN_BRIGHT,
            font=ctk.CTkFont(family=FONT_FAMILY, size=12), border_color=GREEN_DIM, border_width=1,
            corner_radius=4, wrap="word",
        )
        self.console.grid(row=3, column=0, sticky="nsew", pady=(0, 8))
        self.console.configure(state="disabled")

        self.console.tag_config("critical", foreground=RED_CRIT)
        self.console.tag_config("warning", foreground=AMBER_WARN)
        self.console.tag_config("info", foreground=CYAN_INFO)
        self.console.tag_config("dim", foreground=GREEN_DIM)
        self.console.tag_config("bright", foreground=GREEN_BRIGHT)
        self.console.tag_config("header", foreground=GREEN_BRIGHT)

        self._console_write("root@matrix:~$ en attente d'une cible...\n", "dim")

        # -- Pied de page : score + statut --
        footer = ctk.CTkFrame(main, fg_color=BG_BLACK, corner_radius=0)
        footer.grid(row=4, column=0, sticky="ew")
        footer.grid_columnconfigure(1, weight=1)

        self.score_label = ctk.CTkLabel(
            footer, text="SCORE: --/100", font=ctk.CTkFont(family=FONT_FAMILY, size=16, weight="bold"),
            text_color=GREEN_BRIGHT, fg_color=BG_BLACK,
        )
        self.score_label.grid(row=0, column=0, sticky="w")

        self.score_bar = ctk.CTkProgressBar(footer, fg_color=BG_PANEL, progress_color=GREEN_BRIGHT, height=10)
        self.score_bar.grid(row=0, column=1, sticky="ew", padx=15)
        self.score_bar.set(0)

        self.status_label = ctk.CTkLabel(
            footer, text="● PRET", font=ctk.CTkFont(family=FONT_FAMILY, size=13, weight="bold"),
            text_color=GREEN_MID, fg_color=BG_BLACK,
        )
        self.status_label.grid(row=0, column=2, sticky="e")

        self.after(100, self._process_queue)

    # ----- LOGIQUE -----
    def _toggle_compare(self):
        self.compare_entry.configure(state="normal" if self.compare_var.get() else "disabled")

    def _console_write(self, text: str, tag: Optional[str] = None):
        self.console.configure(state="normal")
        start = self.console.index("end-1c")
        self.console.insert("end", text)
        if tag:
            end = self.console.index("end-1c")
            self.console.tag_add(tag, start, end)
        self.console.see("end")
        self.console.configure(state="disabled")

    def _on_analyze(self):
        if self.analyzing:
            return
        url = self.url_entry.get().strip()
        if not url:
            self._console_write("[!] Merci d'entrer une URL.\n", "warning")
            return
        compare_url = self.compare_entry.get().strip() if self.compare_var.get() else None

        self.analyzing = True
        self.analyze_btn.configure(state="disabled", text="[ ANALYSE... ]")
        self.status_label.configure(text_color=AMBER_WARN)
        self._blink_status(True)

        self.console.configure(state="normal")
        self.console.delete("1.0", "end")
        self.console.configure(state="disabled")
        self.score_bar.set(0)
        self.score_label.configure(text="SCORE: --/100", text_color=GREEN_BRIGHT)

        threading.Thread(target=self._run_analysis, args=(url, compare_url), daemon=True).start()

    def _blink_status(self, on: bool):
        if not self.analyzing:
            self.status_label.configure(text="● PRET", text_color=GREEN_MID)
            return
        self.status_label.configure(
            text="● ANALYSE EN COURS" if on else "  ANALYSE EN COURS",
            text_color=AMBER_WARN,
        )
        self.after(500, lambda: self._blink_status(not on))

    def _run_analysis(self, url: str, compare_url: Optional[str]):
        def log(msg: str):
            self.msg_queue.put(("log", msg))

        log(f"[*] Cible : {url}")
        analyzer1 = WebPerformanceAnalyzer(url, log_fn=log)
        analyzer1.run()
        self.msg_queue.put(("report", analyzer1))

        analyzer2 = None
        if compare_url:
            log(f"\n[*] Cible de comparaison : {compare_url}")
            analyzer2 = WebPerformanceAnalyzer(compare_url, log_fn=log)
            analyzer2.run()
            self.msg_queue.put(("report", analyzer2))

        self.msg_queue.put(("done", (analyzer1, analyzer2)))

    def _process_queue(self):
        try:
            while True:
                kind, payload = self.msg_queue.get_nowait()
                if kind == "log":
                    self._console_write(payload + "\n", "dim")
                elif kind == "report":
                    self._render_report(payload)
                elif kind == "done":
                    self._on_analysis_done(*payload)
        except queue.Empty:
            pass
        self.after(80, self._process_queue)

    def _render_report(self, analyzer: WebPerformanceAnalyzer):
        t = analyzer.timing
        self._console_write(f"\n{'=' * 56}\n", "bright")
        self._console_write(f"RAPPORT — {analyzer.url}\n", "header")
        self._console_write(f"{'=' * 56}\n", "bright")
        self._console_write(
            f"  DNS: {t.dns_ms:.1f} ms   TCP: {t.tcp_ms:.1f} ms   TLS: {t.tls_ms:.1f} ms\n"
            f"  TTFB: {t.ttfb_ms:.1f} ms   Téléchargement: {t.download_ms:.1f} ms   "
            f"TOTAL: {t.total_ms:.1f} ms\n",
            "bright",
        )
        if analyzer.sampled_count:
            self._console_write(
                f"  Poids échantillon : {analyzer.sampled_bytes / 1024:.0f} Ko "
                f"({analyzer.sampled_count} ressources)\n", "bright"
            )
        self._console_write(f"  SCORE : {analyzer.score()}/100\n\n", "bright")

        if not analyzer.issues:
            self._console_write("  Aucun problème majeur détecté.\n", "bright")
        for issue in analyzer.issues:
            prefix = {"critical": "[CRITIQUE]", "warning": "[ATTENTION]", "info": "[INFO]"}[issue.severity]
            self._console_write(f"  {prefix} ({issue.category}) {issue.message}\n", issue.severity)
            if issue.detail:
                self._console_write(f"      -> {issue.detail}\n", "dim")

    def _on_analysis_done(self, analyzer1: WebPerformanceAnalyzer, analyzer2: Optional[WebPerformanceAnalyzer]):
        self.analyzing = False
        self.analyze_btn.configure(state="normal", text="[ ANALYSER ]")

        if analyzer2:
            diff = analyzer1.timing.total_ms - analyzer2.timing.total_ms
            faster = analyzer2.url if diff > 0 else analyzer1.url
            self._console_write(f"\n>>> {faster} est plus rapide de {abs(diff):.0f} ms au total.\n\n", "bright")

        score = analyzer1.score()
        self.score_label.configure(text=f"SCORE: {score}/100")
        color = GREEN_BRIGHT if score >= 80 else (AMBER_WARN if score >= 50 else RED_CRIT)
        self.score_label.configure(text_color=color)
        self.score_bar.configure(progress_color=color)
        self.score_bar.set(score / 100)
        self.status_label.configure(text="● TERMINE", text_color=GREEN_BRIGHT)


if __name__ == "__main__":
    ctk.set_appearance_mode("dark")
    ctk.set_default_color_theme("green")
    app = MatrixApp()
    app.mainloop()
