"""Prepare public text only on explicit resource preparation, never while serving."""

import hashlib
import json
import os
import re
import uuid

import httpx

from terralocal.server.domain.errors import DomainError
from terralocal.server.protocol.bootstrap import TEXT_DOCUMENT_LIMIT, TEXT_DOCUMENTS, Bootstrap


def check_bootstrap_texts(settings) -> dict:
    """Inspect only the requested save directory, without creating or fetching."""
    bootstrap = Bootstrap(settings)
    texts = {}
    for name in TEXT_DOCUMENTS:
        try:
            body = bootstrap.text_document(name)
        except DomainError as exc:
            texts[name] = {"ready": False, "error": exc.code}
        except (OSError, ValueError):
            texts[name] = {"ready": False, "error": "CLIENT_RESOURCE_CONFIG_INVALID"}
        else:
            texts[name] = {"ready": True, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    return {"client_profile": settings.client_profile, "scope": "bootstrap_texts", "texts": texts,
            "ready": all(item["ready"] for item in texts.values()), "network_used": False}


def prepare_bootstrap_texts(settings, *, dry_run: bool = False) -> dict:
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
        restore = False
        if name in sources:
            try:
                body = bootstrap.text_document(name)
            except DomainError as exc:
                if exc.code != "BOOTSTRAP_TEXT_MISSING":
                    raise
                entry = sources[name]
                if (not isinstance(entry, dict) or entry.get("url") != url
                        or type(entry.get("size")) is not int
                        or not 0 < entry["size"] <= TEXT_DOCUMENT_LIMIT
                        or not isinstance(entry.get("sha256"), str)
                        or re.fullmatch("[0-9a-f]{64}", entry["sha256"]) is None):
                    raise ValueError("Invalid frozen text receipt") from None
                restore = True
            else:
                result[name] = {"status": "retained-frozen", "bytes": len(body),
                                "sha256": hashlib.sha256(body).hexdigest()}
                continue
        if target.exists() or target.is_symlink():
            raise ValueError("Preserve an unrecorded existing text file before preparing resources")
        if dry_run:
            result[name] = {"status": "would-restore-frozen" if restore else "would-download", "url": url}
            continue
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
        if restore and (len(body) != sources[name]["size"]
                        or hashlib.sha256(body).hexdigest() != sources[name]["sha256"]):
            raise ValueError("The public text no longer matches the saved fingerprint")
        if sources_path.read_bytes() != original:
            raise ValueError("Bootstrap manifest changed during resource preparation")
        identity = uuid.uuid4().hex
        if not restore:
            backup = root / f"sources.before-text-{identity}.json"
            with backup.open("xb") as stream:
                stream.write(original)
        with target.open("xb") as stream:
            stream.write(body)
        if restore:
            frozen = bootstrap.text_document(name)
            result[name] = {"status": "restored-frozen", "bytes": len(frozen),
                            "sha256": hashlib.sha256(frozen).hexdigest()}
            continue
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
