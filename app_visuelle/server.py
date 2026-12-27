"""
Petit serveur web local (bibliotheque standard uniquement).

    python -m app_visuelle            # ouvre le navigateur sur http://127.0.0.1:8050
    python -m app_visuelle --port 8060 --no-browser

API JSON utilisee par la page (static/index.html) :
    GET  /api/scenarios
    POST /api/reset    {scenario, seed, fill_rate, grouped, n_days}
    POST /api/step     {n, since}      -> etat + trajectoires
    POST /api/fail     {truck}
    POST /api/repair   {truck}
    POST /api/compare  {seed, n_days, fill_rate, grouped, failure}

Pages : /  (tableau de bord)   /classique  (premiere interface)
"""

import argparse
import contextlib
import io
import json
import math
import os
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app_visuelle.engine import SCENARIOS, LiveSimulation, compare_all

STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
MAX_STEPS_PER_CALL = 144          # au plus une journee par appel


def _clean(obj):
    """JSON strict : pas de NaN ni d'infini."""
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, dict):
        return {k: _clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_clean(v) for v in obj]
    return obj


class App:
    def __init__(self):
        self.lock = threading.Lock()
        self.sim = None
        self.reset({})

    def reset(self, p):
        with contextlib.redirect_stdout(io.StringIO()):
            sim = LiveSimulation(
                scenario=p.get("scenario", "cbba"),
                seed=int(p.get("seed", 1)),
                fill_rate=p.get("fill_rate", "mqtt"),
                grouped=bool(p.get("grouped", True)),
                n_days=int(p.get("n_days", 7)),
            )
        self.sim = sim
        return {"static": sim.static_info(), "state": sim.state()}

    def step(self, p):
        n = max(0, min(MAX_STEPS_PER_CALL, int(p.get("n", 1))))
        tracks = {c: [] for c in self.sim.trucks}
        with contextlib.redirect_stdout(io.StringIO()):
            for _ in range(n):
                if self.sim.finished:
                    break
                for c, pts in self.sim.step().items():
                    tracks[c].extend(pts)
        # Trajectoires en km (x est, y nord) pour l'animation.
        out = {}
        for c, pts in tracks.items():
            out[c] = [(m,) + self.sim._km_xy(lat, lon) for m, lat, lon in pts]
        return {"state": self.sim.state(int(p.get("since", 0))),
                "tracks": out}


APP = None
# Les comparaisons sont deterministes : on garde les resultats.
COMPARE_CACHE = {}
COMPARE_LOCK = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if not isinstance(body, bytes):
            body = json.dumps(_clean(body)).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = self.path.split("?")[0]
        pages = {"/": "index.html", "/index.html": "index.html",
                 # Ancienne interface, toujours disponible.
                 "/classique": "classique.html"}
        if path in pages:
            with open(os.path.join(STATIC, pages[path]), "rb") as f:
                return self._send(200, f.read(), "text/html; charset=utf-8")
        if path == "/api/scenarios":
            return self._send(200, SCENARIOS)
        if path == "/api/state":
            with APP.lock:
                return self._send(200, {"static": APP.sim.static_info(),
                                        "state": APP.sim.state()})
        return self._send(404, {"error": "introuvable"})

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        try:
            p = json.loads(self.rfile.read(length) or b"{}")
        except json.JSONDecodeError:
            return self._send(400, {"error": "JSON invalide"})
        path = self.path.split("?")[0]
        try:
            with APP.lock:
                if path == "/api/reset":
                    return self._send(200, APP.reset(p))
                if path == "/api/step":
                    return self._send(200, APP.step(p))
                if path == "/api/fail":
                    APP.sim.fail_truck(p["truck"])
                    return self._send(200, {"state": APP.sim.state(int(p.get("since", 0)))})
                if path == "/api/repair":
                    APP.sim.repair_truck(p["truck"])
                    return self._send(200, {"state": APP.sim.state(int(p.get("since", 0)))})
            if path == "/api/compare":
                key = (int(p.get("seed", 1)), int(p.get("n_days", 1)),
                       p.get("fill_rate", "mqtt"), bool(p.get("grouped", True)),
                       bool(p.get("failure", False)))
                with COMPARE_LOCK:
                    if key not in COMPARE_CACHE:
                        COMPARE_CACHE[key] = compare_all(
                            seed=key[0], n_days=key[1], fill_rate=key[2],
                            grouped=key[3], with_failure=key[4])
                    return self._send(200, COMPARE_CACHE[key])
        except (KeyError, ValueError) as exc:
            return self._send(400, {"error": str(exc)})
        return self._send(404, {"error": "introuvable"})


def main(argv=None):
    global APP
    parser = argparse.ArgumentParser(description="Application visuelle SMA")
    parser.add_argument("--port", type=int, default=8050)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    print("Chargement de la base de connaissances (ontologie)...")
    APP = App()
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    url = f"http://{args.host}:{args.port}/"
    print(f"Application visuelle prete : {url}")
    print("Ctrl+C pour arreter.")
    if not args.no_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nArret.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
