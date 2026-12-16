#!/usr/bin/env python3
"""Opt-in TLS listener for paired, read-only Store clients.

This service is deliberately separate from server.py. It does not start from
the normal systemd unit and contains no rover-control endpoint.
"""
import argparse
import json
import ssl
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from companion_tls import ensure_identity
from onboarding import Onboarding
from pairing import PairingStore
from profiles import get_profile, public_profile
from station_platform import classify_station


def state_payload(data):
    flow = Onboarding(data / "onboarding.json").read()
    profile = public_profile(get_profile(flow["profile_id"])) if flow["profile_id"] else None
    return {"api_version": "paired.v1", "onboarding": {**flow, "profile": profile}, "platform": classify_station(), "read_only": True}


def handler(data, store, tls):
    class PairedHandler(BaseHTTPRequestHandler):
        def reply(self, value, code=200):
            payload = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(code); self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store"); self.send_header("Content-Length", str(len(payload)))
            self.send_header("X-Content-Type-Options", "nosniff"); self.end_headers(); self.wfile.write(payload)

        def body(self):
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 <= length <= 4096: raise ValueError("Request is invalid")
            return self.rfile.read(length)

        def authorize(self, body):
            timestamp = self.headers.get("X-Rover-Timestamp")
            try: timestamp = int(timestamp)
            except (TypeError, ValueError): raise ValueError("Paired request is invalid")
            return store.authorize(self.headers.get("X-Rover-Device"), timestamp, self.headers.get("X-Rover-Nonce"), self.command, self.path, body, self.headers.get("X-Rover-Signature"))

        def do_GET(self):
            if self.path != "/api/v1/paired/readiness": self.reply({"error": "Not found"}, 404); return
            try:
                self.authorize(b"")
                self.reply({"station": {"fingerprint": tls["fingerprint"], "transport": "tls"}, **state_payload(data)})
            except ValueError:
                self.reply({"error": "Paired request refused"}, 401)

        def do_POST(self):
            if self.path != "/api/v1/paired/enroll": self.reply({"error": "Not found"}, 404); return
            try:
                body = self.body(); request = json.loads(body)
                if set(request) != {"pairing_id", "code", "client_name", "client_public_key"}: raise ValueError("Pairing request is invalid")
                self.reply({"device": store.complete(request["pairing_id"], request["code"], request["client_name"], request["client_public_key"]), "station": {"fingerprint": tls["fingerprint"], "transport": "tls"}})
            except (ValueError, json.JSONDecodeError): self.reply({"error": "Pairing refused"}, 400)

        def log_message(self, *_): pass
    return PairedHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--enable", action="store_true", help="required: start the separately paired TLS listener")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=9476)
    parser.add_argument("--state-dir", default=str(Path.home() / ".local/state/rover-ops"))
    parser.add_argument("--print-fingerprint", action="store_true")
    args = parser.parse_args(); data = Path(args.state_dir).expanduser()
    tls = ensure_identity(data, args.host)
    if args.print_fingerprint:
        print(tls["fingerprint"])
        if not args.enable: return
    if not args.enable: parser.error("Refusing to listen without --enable")
    if not 1 <= args.port <= 65535: parser.error("Invalid port")
    server = ThreadingHTTPServer((args.host, args.port), handler(data, PairingStore(data / "pairings.json"), tls))
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER); context.minimum_version = ssl.TLSVersion.TLSv1_3
    context.load_cert_chain(tls["cert"], tls["key"]); server.socket = context.wrap_socket(server.socket, server_side=True)
    print("Paired readiness listener active at https://%s:%s" % (args.host, args.port), flush=True)
    try: server.serve_forever()
    except KeyboardInterrupt: pass
    finally: server.server_close()


if __name__ == "__main__": main()
