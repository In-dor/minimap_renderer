import gzip
import json
import os

from lxml import etree


class DefFileStore:
    """Resolves BigWorld XML/DEF files from either a deduplicated
    manifest.json + defs_store/ pool or a legacy plain scripts/ tree."""

    def __init__(self, base_dir: str):
        self.base_dir = base_dir
        self._manifest: dict[str, str] | None = None
        self._store_dir: str | None = None
        self._xml_cache: dict[tuple[str, bool], etree._Element] = {}

        manifest_path = os.path.join(base_dir, "manifest.json")
        if os.path.exists(manifest_path):
            with open(manifest_path, encoding="utf-8") as f:
                data = json.load(f)
            self._manifest = data["files"]
            store_rel = data.get("store", "../../defs_store")
            self._store_dir = os.path.normpath(os.path.join(base_dir, store_rel))

    def exists(self, rel_path: str) -> bool:
        norm = rel_path.replace("\\", "/")
        if self._manifest is not None:
            return norm in self._manifest
        return os.path.exists(os.path.join(self.base_dir, norm))

    def read_bytes(self, rel_path: str) -> bytes:
        norm = rel_path.replace("\\", "/")
        if self._manifest is not None:
            blob_name = self._manifest.get(norm)
            if blob_name is None:
                raise FileNotFoundError(
                    f"Definition file {norm!r} not found in manifest for {self.base_dir}"
                )
            blob_path = os.path.join(self._store_dir, blob_name)
            if blob_name.endswith(".gz"):
                with gzip.open(blob_path, "rb") as gf:
                    return gf.read()
            with open(blob_path, "rb") as bf:
                return bf.read()
        full_path = os.path.join(self.base_dir, norm)
        with open(full_path, "rb") as f:
            return f.read()

    def parse_xml(
        self, rel_path: str, recover: bool = False, encoding: str | None = None
    ) -> etree._Element:
        norm = rel_path.replace("\\", "/")
        key = (norm, recover)
        cached = self._xml_cache.get(key)
        if cached is not None:
            return cached
        raw = self.read_bytes(norm)
        if encoding is not None:
            parser = etree.XMLParser(
                encoding=encoding, remove_comments=True, recover=recover
            )
        else:
            parser = etree.XMLParser(remove_comments=True, recover=recover)
        root = etree.fromstring(raw, parser=parser)
        self._xml_cache[key] = root
        return root
