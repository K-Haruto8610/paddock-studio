"""Optional loopback-only What-If service for a single local race."""
import argparse
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import numpy as np
import simulator as sm
from whatif_index import make_index


def reply(request, base):
    """条件は走行済みの標本から画面側で絞る。旧 API の途中固定を通常の標本で代用しない。"""
    k, condition = request["k"], request["condition"]
    if k not in (200, 1000) or (condition is not None and not isinstance(condition, dict)):
        raise ValueError("Invalid request")
    if condition is not None:
        error = {"error": "角で順位や差を強制すると同じ走りの通過記録と食い違うため、途中固定には対応していません。"}
        return 422, json.dumps(error, ensure_ascii=False).encode()
    return 200, base


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--race", required=True)
    parser.add_argument("--today")
    parser.add_argument("--going", choices=["未発表","良","稍重","重","不良"], help="going of an upcoming card")
    parser.add_argument("--window", choices=["rep","sel","pub"], default="pub")
    parser.add_argument("--v20-pace", type=Path, help="v2.0 forecast of the race: the P2 prior (required for --window pub)")
    parser.add_argument("--outputs", type=Path)
    parser.add_argument("--origin", default="http://localhost:3000")
    args = parser.parse_args()
    if not re.fullmatch(r"http://(localhost|127\.0\.0\.1):[0-9]{1,5}",args.origin):
        parser.error("Expected a local HTTP origin")
    if args.window=="pub" and not args.v20_pace:
        parser.error("--window pub requires --v20-pace (P2)")
    if args.outputs:
        root = args.outputs.resolve()
        sm.cc.ROOT = root.parent
        sm.cc.OUT4 = sm.om.OUT = root/"v4"
        sm.cc.OUT = root/"v4/c"
    sim = sm.Sim(args.window,42)
    if args.v20_pace:
        sim.late_prior = sm.late_prior_from(args.v20_pace)
    field = None
    if args.race not in set(sim.t.RACE_CODE):
        if not args.today or not args.going:
            parser.error("--today YYYYMMDD and --going required for upcoming cards")
        from c_card import fields
        field = fields(args.today,[args.race],going={args.race:args.going})[args.race]

    res = sim.simulate(args.race, K=1000, rng=np.random.default_rng(42), field=field)
    base = json.dumps(make_index(res), allow_nan=False, separators=(",", ":")).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.headers.get("Origin") != args.origin or self.path != "/"+args.race:
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 1024:
                    return self.send_error(400)
                status, body = reply(json.loads(self.rfile.read(size)), base)
            except (ValueError,IndexError,KeyError,TypeError,OverflowError):
                return self.send_error(400)
            self.send_response(status)
            self.send_header("Access-Control-Allow-Origin",args.origin)
            self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    with HTTPServer(("127.0.0.1",8789),Handler) as server:
        print("Ready",args.race,flush=True)
        server.serve_forever()


if __name__=="__main__":
    main()
