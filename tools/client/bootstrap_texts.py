"""Prepare public text only on explicit resource preparation, never while serving."""

import hashlib
import json
import os
import uuid

import httpx

from terralocal.server.protocol.bootstrap import TEXT_DOCUMENT_LIMIT, TEXT_DOCUMENTS, Bootstrap


def prepare_bootstrap_texts(settings) -> dict:
    bootstrap = Bootstrap(settings)
    bootstrap.profile()
    root = bootstrap.root
    sources_path = root / "sources.json"
    original = sources_path.read_bytes()
    if len(original) > 256 * 1024:
        raise ValueError("Oversized bootstrap manifest")
    sources = json.loads(original)
    if not isinstance(sources, dict):
        raise ValueError("Invalid bootstrap manifest")
    result = {}
    for name, (filename, url) in TEXT_DOCUMENTS.items():
        target = root / filename
        if name in sources:
            body = bootstrap.text_document(name)
            result[name] = {"status": "retained-frozen", "bytes": len(body),
                            "sha256": hashlib.sha256(body).hexdigest()}
            continue
        if target.exists() or target.is_symlink():
            raise ValueError("Preserve an unrecorded existing text file before preparing resources")
        with httpx.Client(trust_env=False, verify=True, follow_redirects=False, timeout=30) as client:
            with client.stream("GET", url) as response:
                response.raise_for_status()
                if response.status_code != 200 or response.headers.get("content-type", "").split(";")[0] != "text/plain":
                    raise ValueError("The public text response does not match its contract")
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > TEXT_DOCUMENT_LIMIT:
                        raise ValueError("Oversized public bootstrap text")
        if not body:
            raise ValueError("Empty public bootstrap text")
        body.decode("utf-8-sig")
        if sources_path.read_bytes() != original:
            raise ValueError("Bootstrap manifest changed during resource preparation")
        identity = uuid.uuid4().hex
        backup = root / f"sources.before-text-{identity}.json"
        with backup.open("xb") as stream:
            stream.write(original)
        with target.open("xb") as stream:
            stream.write(body)
        sources[name] = {"url": url, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        temporary = root / f"sources.text-{identity}.pending"
        updated = (json.dumps(sources, ensure_ascii=False, indent=2) + "\n").encode()
        with temporary.open("xb") as stream:
            stream.write(updated)
        os.replace(temporary, sources_path)
        original = updated
        frozen = bootstrap.text_document(name)
        result[name] = {"status": "prepared", "bytes": len(frozen),
                        "sha256": hashlib.sha256(frozen).hexdigest()}
    return result
