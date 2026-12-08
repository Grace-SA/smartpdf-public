"""Unix-socket pilot for individually approved public or authored sources."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import socketserver
import select
import socket
import time
import uuid
from approved_table import native_page, native_request, read_table
from scan_tiles import (
    scan_plan,
    visual_request,
    assemble,
    AmbiguousGeometry,
    geometry_request,
    located_table,
)
from provider import project_key, run_request, ledger, STATE

MODELS = ("gpt-6.2-sol", "gpt-6.2-astra")


def recognize(source, page, case, record, active, region=None):
    im, words, size = native_page(source, page, region)
    if words:
        tiles = [im]
    else:
        mask, bands, tiles = scan_plan(im)
    key = project_key()

    def send(model, idx, body):
        if not active():
            raise ValueError("Job ended")
        db = ledger(STATE)
        try:
            answer, usage = run_request(
                model, f"v3/{case}/{page}/{record.name}/{idx}", body, db, key
            )
        finally:
            db.close()
        (record / f"{idx}-{model}.json").write_text(
            json.dumps(dict(answer=answer, usage=usage), ensure_ascii=False)
        )
        return answer

    def read(pair):
        model, idx = pair
        body = (
            native_request(model, im, words)
            if words
            else visual_request(model, tiles[idx], idx == 0)
        )
        return send(model, idx, body)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = []
        for idx in range(len(tiles)):
            results.extend(pool.map(read, [(m, idx) for m in MODELS]))
    proposals = []
    for offset in range(len(MODELS)):
        responses = results[offset :: len(MODELS)]
        try:
            table = (
                read_table(responses[0], words, size)
                if words
                else assemble(responses, mask, bands, size)
            )
        except AmbiguousGeometry:
            # A single strip with two independent, identical transcriptions can
            # request new geometric observations; disagreement still fails closed.
            if len(tiles) != 1 or results[0] != results[1] or responses[0]["uncertain"]:
                raise
            with ThreadPoolExecutor(max_workers=2) as pool:
                positions = list(
                    pool.map(
                        lambda model: send(
                            model, "geometry", geometry_request(model, im, results[0])
                        ),
                        MODELS,
                    )
                )
            proposals = [
                located_table(pos, results[0], mask, size) for pos in positions
            ]
            break
        proposals.append(table)
    if proposals[0] != proposals[1]:
        raise ValueError("Independent readings disagree")
    return proposals[0]


def serve(endpoint, manifest, evidence):
    if (
        not endpoint.is_absolute()
        or not endpoint.parent.is_dir()
        or endpoint.parent.stat().st_mode & 0o077
    ):
        raise ValueError("Choose an owner-only socket directory")
    catalog = json.loads(manifest.read_text())
    evidence.mkdir(mode=0o700, exist_ok=True)

    class Handler(socketserver.StreamRequestHandler):
        def handle(self):
            reply = {"verified": False}
            try:
                self.connection.settimeout(150)
                q = json.loads(self.rfile.readline(1025))
                if (
                    set(q)
                    not in (
                        {"source", "page", "consent"},
                        {"source", "page", "consent", "region"},
                    )
                    or q["consent"] is not True
                    or type(q["page"]) is not int
                ):
                    raise ValueError("Invalid request")
                sha = q["source"]
                entry = catalog[sha]
                page = q["page"]
                if page not in entry["pages"] or entry["rights"] not in (
                    "public-domain",
                    "authored",
                    "licensed-for-api",
                ):
                    raise ValueError("Source or page lacks approval")
                source = Path(entry["path"])
                if not 0 < source.stat().st_size <= 30 * 1024 * 1024:
                    raise ValueError("Unsupported source size")
                data = source.read_bytes()
                if hashlib.sha256(data).hexdigest() != sha:
                    raise ValueError("Approved source changed")
                record = evidence / uuid.uuid4().hex
                record.mkdir(mode=0o700)
                deadline = time.monotonic() + 145

                def active():
                    if time.monotonic() >= deadline:
                        return False
                    if select.select([self.connection], [], [], 0)[0]:
                        return bool(self.connection.recv(1, socket.MSG_PEEK))
                    return True

                region = q.get("region")
                table = recognize(data, page, sha, record, active, region)
                reply = dict(
                    source=sha, page=page, region=region, verified=True, table=table
                )
            except Exception as exc:
                # No document content or provider replies in service logs.
                print("Recognition needs review:", type(exc).__name__, flush=True)
            self.wfile.write(json.dumps(reply).encode() + b"\n")

    with socketserver.UnixStreamServer(str(endpoint), Handler) as server:
        os.chmod(endpoint, 0o600)
        try:
            server.serve_forever()
        finally:
            endpoint.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    cli = argparse.ArgumentParser()
    for name in ("socket", "manifest", "evidence"):
        cli.add_argument(name, type=Path)
    args = cli.parse_args()
    serve(args.socket, args.manifest, args.evidence)
