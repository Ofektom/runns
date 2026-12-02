"""Talk to a local Runns API as a WhatsApp customer, without Meta.

    make wa-simulate                      # --scenario happy
    make wa-simulate ARGS="--scenario voice"

What it does:
- runs a fake Graph API on localhost (default :8099) that prints every message Runns
  sends, answers like Meta, serves a short Ogg voice note, and posts a signed
  "delivered" status (with pricing) back for each message, as Meta would;
- posts signed customer messages to the API's webhook for the chosen scenario;
- prints the conversation and how many business messages it took.

Start the API (with its in-process worker) with, in backend/.env:
    WA_APP_SECRET=sim-secret  WA_VERIFY_TOKEN=sim  WA_ACCESS_TOKEN=sim
    WA_PHONE_NUMBER_ID=100000000000001  WA_BUSINESS_ACCOUNT_ID=sim
    WA_GRAPH_BASE_URL=http://localhost:8099
    SPEECH_PROVIDER=fake   (for --scenario voice)
"""

from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.channels.whatsapp import simulate as sim

PIN_UYO = (5.0377, 7.9128)
PIN_LAGOS = (6.45, 3.39)


def _ogg(seconds: float) -> bytes:
    def page(granule: int, payload: bytes, header_type: int, seq: int) -> bytes:
        head = b"OggS" + struct.pack("<BBqIIIB", 0, header_type, granule, 1, seq, 0, 1) + bytes([len(payload)])
        return head + payload

    opus_head = b"OpusHead" + struct.pack("<BBHIhB", 1, 1, 312, 48_000, 0, 0)
    end = round(seconds * 48_000) + 312
    return page(0, opus_head, 2, 0) + page(end, b"\x00" * 10, 4, 1)


class FakeGraph:
    def __init__(self, port: int, api: str, secret: str, customer: str) -> None:
        self.port, self.api, self.secret, self.customer = port, api, secret, customer
        self.sent: list[dict[str, Any]] = []
        self.lock = threading.Lock()
        self.run = uuid.uuid4().hex[:12]

    def serve(self) -> None:
        graph = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def _json(self, code: int, body: dict[str, Any]) -> None:
                raw = json.dumps(body).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                if body.get("status") == "read":
                    self._json(200, {"success": True})
                    return
                with graph.lock:
                    graph.sent.append(body)
                    wamid = f"wamid.FAKEGRAPH.{graph.run}.{len(graph.sent)}"  # unique like Meta's
                graph.show(body)
                self._json(200, {"messages": [{"id": wamid}]})
                threading.Timer(0.3, graph.deliver, args=(wamid,)).start()

            def do_GET(self) -> None:
                if self.path.startswith("/media/"):
                    audio = _ogg(6)
                    self.send_response(200)
                    self.send_header("Content-Type", "audio/ogg")
                    self.send_header("Content-Length", str(len(audio)))
                    self.end_headers()
                    self.wfile.write(audio)
                    return
                media_id = self.path.rstrip("/").split("/")[-1]
                self._json(200, {"url": f"http://localhost:{graph.port}/media/{media_id}", "mime_type": "audio/ogg"})

        ThreadingHTTPServer(("127.0.0.1", self.port), Handler).serve_forever()

    def show(self, body: dict[str, Any]) -> None:
        if body.get("type") == "text":
            text = body["text"]["body"]
            options: list[str] = []
        else:
            interactive = body["interactive"]
            text = interactive["body"]["text"]
            action = interactive["action"]
            if "buttons" in action:
                options = [f"[{b['reply']['id']}] {b['reply']['title']}" for b in action["buttons"]]
            else:
                options = [f"[{r['id']}] {r['title']}" for r in action["sections"][0]["rows"]]
        print("\n── Runns ─────────────────────────────")
        print(text)
        for option in options:
            print(f"   {option}")

    def deliver(self, wamid: str) -> None:
        status = sim.status(wamid, "delivered", recipient=self.customer)
        self.post(sim.envelope(statuses=[status]))

    def post(self, body: dict[str, Any]) -> None:
        raw, headers = sim.signed(body, self.secret)
        response = httpx.post(f"{self.api}/v1/webhooks/whatsapp", content=raw, headers=headers, timeout=10)
        if response.status_code != 200:
            print(f"!! webhook answered {response.status_code}: {response.text[:200]}", file=sys.stderr)

    def wait_for(self, count: int, seconds: float = 60) -> bool:
        deadline = time.time() + seconds
        while time.time() < deadline:
            with self.lock:
                if len(self.sent) >= count:
                    return True
            time.sleep(0.25)
        return False

    def last_options(self) -> list[str]:
        body = self.sent[-1]
        if body.get("type") != "interactive":
            return []
        action = body["interactive"]["action"]
        rows = action.get("buttons") or action["sections"][0]["rows"]
        return [r["reply"]["id"] if "reply" in r else r["id"] for r in rows]


def customer_says(graph: FakeGraph, message: dict[str, Any], label: str) -> None:
    print(f"\n── Customer ── {label}")
    graph.post(sim.envelope(messages=[message]))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--scenario", choices=["happy", "voice", "no-pin", "offtopic", "outside"], default="happy")
    parser.add_argument("--api", default="http://localhost:8000")
    parser.add_argument("--phone", default="2348031234567", help="customer number without +")
    parser.add_argument("--graph-port", type=int, default=8099)
    parser.add_argument("--secret", default=os.environ.get("WA_APP_SECRET", "sim-secret"))
    args = parser.parse_args()

    graph = FakeGraph(args.graph_port, args.api, args.secret, args.phone)
    threading.Thread(target=graph.serve, daemon=True).start()
    phone = args.phone

    customer_says(graph, sim.text(phone, "Hi Runns"), "Hi Runns")
    if not graph.wait_for(1):
        print(f"No reply. Is the API running with WA_GRAPH_BASE_URL=http://localhost:{args.graph_port} ?")
        return 1

    if args.scenario == "offtopic":
        customer_says(graph, sim.text(phone, "Who won the match last night?"), "off-topic")
        graph.wait_for(2, 20)
        return _summary(graph)
    if args.scenario == "outside":
        customer_says(graph, sim.location(phone, *PIN_LAGOS), "pin in Lagos")
        graph.wait_for(2, 20)
        return _summary(graph)

    if args.scenario == "voice":
        customer_says(graph, sim.voice(phone, "SIMVOICE1"), "voice note")
    else:
        customer_says(graph, sim.text(phone, "garri 2 paint\nugwu 1000\ntomatoes 2000\nstockfish head 2500"), "list")
    if args.scenario == "no-pin":
        print("\n(waiting for the pin request: conversation.pin_wait_seconds, 45 s by default)")
        graph.wait_for(2, 90)
    customer_says(graph, sim.location(phone, *PIN_UYO, name="Ibom Plaza"), "location pin")
    expected = 3 if args.scenario == "no-pin" else 2
    if not graph.wait_for(expected, 60):
        print("No quote arrived.")
        return _summary(graph)
    options = [o for o in graph.last_options() if o.startswith("opt:")]
    if options:
        customer_says(graph, sim.choice(phone, options[0], list_reply=len(graph.last_options()) > 3), options[0])
        graph.wait_for(expected + 1, 30)
    time.sleep(1.5)  # let the delivered statuses land
    return _summary(graph)


def _summary(graph: FakeGraph) -> int:
    print(f"\n══ {len(graph.sent)} business message(s) sent to the customer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
