"""
Pure-Python OpenStreetMap PBF parser.

Parses OSM PBF files (Protocolbuffer Binary Format) using only the installed
``protobuf`` package. No osmium, osmosis, or osm2pgsql required.

The OSM PBF format is defined by the osmformat.proto schema. This module
defines the subset of messages we need and parses a PBF file into nodes,
ways, and relations with their tags.

DenseNodes handling: DenseNodes are used for large numbers of nodes that
typically do NOT have tags (e.g., road vertices). Nodes WITH tags (which is
what we need for business POIs) are stored as regular Node messages. We
therefore skip DenseNodes tag parsing (not reliably possible without per-node
tag counts) and focus on regular nodes, ways, and relations.

References:
  - https://wiki.openstreetmap.org/wiki/PBF_Format
  - https://github.com/osmabstractions/osmformat-protobuf
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional, Tuple

from google.protobuf import descriptor_pb2, descriptor_pool, message_factory

logger = logging.getLogger("business_finder.osm_processor")

# ---------------------------------------------------------------------------
# OSM PBF protobuf schema (subset needed for business extraction)
# ---------------------------------------------------------------------------

_POOL = descriptor_pool.DescriptorPool()


def _build_schema() -> None:
    """Register OSM PBF protobuf message types in a descriptor pool."""

    fdp = descriptor_pb2.FileDescriptorProto()
    fdp.name = "osmformat.proto"
    fdp.package = "osmformat"
    fdp.syntax = "proto2"

    def add_msg(name: str, fields: List[tuple]) -> descriptor_pb2.DescriptorProto:
        msg = fdp.message_type.add()
        msg.name = name
        for idx, (fname, ftype, label, rule) in enumerate(fields, start=1):
            f = msg.field.add()
            f.name = fname
            f.number = idx
            f.type = ftype
            f.label = label
            if rule == "packed":
                f.options.packed = True
            # Explicit type_name for message-type fields
            if ftype == 11:
                if name == "Blob" and fname == "indexdata":
                    f.type_name = ".osmformat.IndexData"
                elif name == "PrimitiveBlock" and fname == "stringtable":
                    f.type_name = ".osmformat.StringTable"
                elif name == "Node" and fname == "info":
                    f.type_name = ".osmformat.Info"
                elif name == "Way" and fname == "info":
                    f.type_name = ".osmformat.Info"
                elif name == "Relation" and fname == "info":
                    f.type_name = ".osmformat.Info"
                elif name == "PrimitiveGroup" and fname == "nodes":
                    f.type_name = ".osmformat.Node"
                elif name == "PrimitiveGroup" and fname == "dense":
                    f.type_name = ".osmformat.DenseNodes"
                elif name == "PrimitiveGroup" and fname == "ways":
                    f.type_name = ".osmformat.Way"
                elif name == "PrimitiveGroup" and fname == "relations":
                    f.type_name = ".osmformat.Relation"
                elif name == "PrimitiveBlock" and fname == "primitivegroup":
                    f.type_name = ".osmformat.PrimitiveGroup"
        return msg

    # BlobHeader: type=1(string), indexdata=2(bytes), datasize=3(int32)
    # Per OSM PBF file format spec (wiki.openstreetmap.org/wiki/PBF_Format):
    # File is: [4-byte BE length][BlobHeader bytes][datasize bytes of data]
    add_msg("BlobHeader", [
        ("type", 9, 1, None),
        ("indexdata", 12, 1, None),
        ("datasize", 3, 1, None),
    ])
    # IndexData: offsets=1(packed int64)
    add_msg("IndexData", [
        ("offsets", 3, 3, "packed"),
    ])
    # Blob: header=1(bytes - raw BlobHeader), data=2(bytes),
    #   indexdata_offset=3(int32), indexdata=4(message IndexData)
    add_msg("Blob", [
        ("header", 12, 1, None),
        ("data", 12, 1, None),
        ("indexdata_offset", 2, 1, None),
        ("indexdata", 11, 1, None),
    ])
    # StringTable: s=1(repeated string)
    add_msg("StringTable", [
        ("s", 9, 3, None),
    ])
    # Info: version=1(int32), timestamp=2(int32), changeset=3(int64),
    #   uid=4(int64), sid=5(int64), visible=6(bool)
    add_msg("Info", [
        ("version", 2, 1, None),
        ("timestamp", 2, 1, None),
        ("changeset", 3, 1, None),
        ("uid", 4, 1, None),
        ("sid", 5, 1, None),
        ("visible", 8, 1, None),
    ])
    # Node: id=1(int64), lat=7(int64), lon=8(int64),
    #   keys=9(packed uint64), vals=10(packed uint64), info=11(message)
    add_msg("Node", [
        ("id", 3, 2, None),
        ("lat", 3, 1, None),
        ("lon", 3, 1, None),
        ("keys", 4, 3, "packed"),
        ("vals", 4, 3, "packed"),
        ("info", 11, 1, None),
    ])
    # DenseNodes: id=1(packed int64), lat=8(int64), lon=9(int64),
    #   denseinfo=10(packed int64), vals=11(packed uint64)
    add_msg("DenseNodes", [
        ("id", 3, 3, "packed"),
        ("lat", 3, 1, None),
        ("lon", 3, 1, None),
        ("denseinfo", 3, 3, "packed"),
        ("vals", 4, 3, "packed"),
    ])
    # Way: id=1(int64), refs=2(packed uint64), keys=3(packed uint64),
    #   vals=4(packed uint64), info=5(message)
    add_msg("Way", [
        ("id", 3, 2, None),
        ("refs", 3, 3, "packed"),
        ("keys", 4, 3, "packed"),
        ("vals", 4, 3, "packed"),
        ("info", 11, 1, None),
    ])
    # Relation: id=1(int64), refs=2(packed uint64), roles_sids=3(packed uint64),
    #   keys=4(packed uint64), vals=5(packed uint64), info=6(message)
    add_msg("Relation", [
        ("id", 3, 2, None),
        ("refs", 3, 3, "packed"),
        ("roles_sids", 4, 3, "packed"),
        ("keys", 4, 3, "packed"),
        ("vals", 4, 3, "packed"),
        ("info", 11, 1, None),
    ])
    # PrimitiveGroup: nodes=1(repeated Node), dense=2(message DenseNodes),
    #   ways=3(repeated Way), relations=4(repeated Relation)
    add_msg("PrimitiveGroup", [
        ("nodes", 11, 3, None),
        ("dense", 12, 1, None),
        ("ways", 11, 3, None),
        ("relations", 11, 3, None),
    ])
    # PrimitiveBlock: stringtable=1(message StringTable),
    #   granularity=2(int64), lat_offset=3(int64), lon_offset=4(int64),
    #   primitivegroup=5(repeated PrimitiveGroup)
    add_msg("PrimitiveBlock", [
        ("stringtable", 11, 1, None),
        ("granularity", 3, 1, None),
        ("lat_offset", 3, 1, None),
        ("lon_offset", 3, 1, None),
        ("primitivegroup", 11, 3, None),
    ])
    # HeaderBlock: required_features=1(repeated string),
    #   optional_features=2(repeated string), writingprogram=3(string),
    #   source=4(string), osmosis_replication_timestamp=5(int64),
    #   osmosis_replication_sequence_number=6(int64),
    #   osmosis_replication_url=7(string)
    add_msg("HeaderBlock", [
        ("required_features", 9, 3, None),
        ("optional_features", 9, 3, None),
        ("writingprogram", 9, 1, None),
        ("source", 9, 1, None),
        ("osmosis_replication_timestamp", 3, 1, None),
        ("osmosis_replication_sequence_number", 3, 1, None),
        ("osmosis_replication_url", 9, 1, None),
    ])
    _POOL.Add(fdp)


_build_schema()

_MessageFactory = message_factory


def _msg(name: str):
    descriptor = _POOL.FindMessageTypeByName(f"osmformat.{name}")
    return message_factory.GetMessageClass(descriptor)


BlobHeader = _msg("BlobHeader")
Blob = _msg("Blob")
StringTable = _msg("StringTable")
Info = _msg("Info")
Node = _msg("Node")
DenseNodes = _msg("DenseNodes")
Way = _msg("Way")
Relation = _msg("Relation")
PrimitiveGroup = _msg("PrimitiveGroup")
PrimitiveBlock = _msg("PrimitiveBlock")
HeaderBlock = _msg("HeaderBlock")


# ---------------------------------------------------------------------------
# Data models
# ---------------------------------------------------------------------------


@dataclass
class OSMElement:
    """A single OSM element (node, way, or relation) with tags."""

    elem_type: str   # "node", "way", "relation"
    elem_id: int
    version: Optional[int] = None
    timestamp: Optional[int] = None
    changeset: Optional[int] = None
    uid: Optional[int] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    tags: Dict[str, str] = field(default_factory=dict)
    refs: List[int] = field(default_factory=list)   # way node refs / relation member refs
    roles: List[str] = field(default_factory=list)  # relation member roles

    @property
    def external_id(self) -> str:
        return f"{self.elem_type}/{self.elem_id}"


@dataclass
class OSMExtractInfo:
    """Metadata about the PBF extract being processed."""

    source_url: str
    filename: str
    file_size: int
    md5: Optional[str]
    extract_timestamp: Optional[str]   # osmosis_replication_timestamp from header
    processed_at: str


# ---------------------------------------------------------------------------
# Wire-format helpers
# ---------------------------------------------------------------------------

def _read_varint(buf: bytes, pos: int) -> Tuple[int, int]:
    result = 0
    shift = 0
    while True:
        b = buf[pos]
        result |= (b & 0x7F) << shift
        pos += 1
        if not (b & 0x80):
            break
        shift += 7
    return result, pos


def _read_length_delimited(buf: bytes, pos: int) -> Tuple[bytes, int]:
    length, pos = _read_varint(buf, pos)
    return buf[pos:pos + length], pos + length


def _parse_blob_header(data: bytes) -> Tuple[Optional[str], Optional[int]]:
    """Parse a BlobHeader raw bytes. Returns (type, datasize)."""
    btype: Optional[str] = None
    datasize: Optional[int] = None
    pos = 0
    while pos < len(data):
        tag, pos = _read_varint(data, pos)
        field_num = tag >> 3
        wire_type = tag & 0x7
        if wire_type == 0:  # varint
            val, pos = _read_varint(data, pos)
            if field_num == 2:
                datasize = val
        elif wire_type == 2:  # length-delimited
            val, pos = _read_length_delimited(data, pos)
            if field_num == 1:
                btype = val.decode("utf-8")
        elif wire_type == 5:  # fixed32
            pos += 4
        else:
            break
    return btype, datasize


def _iter_blobs_varint(pbf_path: str):
    """
    Iterate Blobs from an OSM PBF file.

    The PBF file format (per wiki.openstreetmap.org/wiki/PBF_Format) is a
    repeating sequence of:
      [4-byte BE length of BlobHeader][BlobHeader bytes][datasize bytes of data]

    BlobHeader fields:
      type=1 (string): "OSMHeader" or "OSMData"
      indexdata=2 (bytes): optional
      datasize=3 (int32): size of the data payload that follows

    Yields (blob_type, blob_data_bytes) for each Blob.
    """
    import zlib

    with open(pbf_path, "rb") as fh:
        while True:
            # Read 4-byte big-endian length of BlobHeader
            length_bytes = fh.read(4)
            if not length_bytes or len(length_bytes) < 4:
                break
            header_length = int.from_bytes(length_bytes, "big")

            if header_length == 0 or header_length > 10 * 1024 * 1024:
                logger.warning("Invalid BlobHeader length: %d", header_length)
                break

            # Read BlobHeader bytes
            header_bytes = fh.read(header_length)
            if len(header_bytes) < header_length:
                logger.warning("Truncated BlobHeader at end of file")
                break

            # Parse BlobHeader
            header = BlobHeader()
            try:
                header.ParseFromString(header_bytes)
            except Exception as exc:
                logger.warning("Failed to parse BlobHeader: %s", exc)
                # Try to skip past this block anyway
                break

            btype = header.type if header.type else None
            datasize = header.datasize if header.datasize != -1 else 0

            # Read data payload
            data_bytes = fh.read(datasize) if datasize > 0 else b""
            if len(data_bytes) < datasize:
                logger.warning("Truncated data at end of file")
                break

            # Data may be zlib-compressed (common for OSMData blocks)
            if data_bytes and data_bytes[:2] in (b"\x78\x9c", b"\x78\x01",
                                                  b"\x78\xda", b"\x78\x5e"):
                try:
                    data_bytes = zlib.decompress(data_bytes)
                except Exception:
                    pass  # Use raw data if decompression fails

            yield btype, data_bytes


# ---------------------------------------------------------------------------
# PrimitiveBlock parsing
# ---------------------------------------------------------------------------

def _tags_from_sids(
    keys: List[int],
    vals: List[int],
    string_table: List[str],
) -> Dict[str, str]:
    """Build a tag dict from key/val string-table IDs."""
    tags: Dict[str, str] = {}
    for k, v in zip(keys, vals):
        if k < len(string_table) and v < len(string_table):
            tags[string_table[k]] = string_table[v]
    return tags


def _parse_info(info_msg) -> Dict[str, Optional[int]]:
    return {
        "version": info_msg.version if info_msg.version != -1 else None,
        "timestamp": info_msg.timestamp if info_msg.timestamp != -1 else None,
        "changeset": info_msg.changeset if info_msg.changeset != -1 else None,
        "uid": info_msg.uid if info_msg.uid != -1 else None,
    }


def _parse_primitive_block(
    block_bytes: bytes,
) -> List[OSMElement]:
    """Parse a PrimitiveBlock blob into OSMElement objects."""
    block = PrimitiveBlock()
    block.ParseFromString(block_bytes)

    string_table = list(block.stringtable.s)
    granularity = block.granularity if block.granularity != 0 else 100
    lat_offset = block.lat_offset
    lon_offset = block.lon_offset

    elements: List[OSMElement] = []

    for group in block.primitivegroup:
        # Regular nodes (nodes with tags are stored here)
        for node in group.nodes:
            info = _parse_info(node.info) if node.HasField("info") else {}
            tags = _tags_from_sids(list(node.keys), list(node.vals), string_table)
            elements.append(OSMElement(
                elem_type="node",
                elem_id=node.id,
                version=info.get("version"),
                timestamp=info.get("timestamp"),
                changeset=info.get("changeset"),
                uid=info.get("uid"),
                lat=None,
                lon=None,
                tags=tags,
            ))
            if node.HasField("lat"):
                elements[-1].lat = (node.lat * granularity + lat_offset) / 1e7
            if node.HasField("lon"):
                elements[-1].lon = (node.lon * granularity + lon_offset) / 1e7

        # Dense nodes - skip tag parsing (not reliably possible).
        # Dense nodes without tags are not businesses.
        # We still acknowledge them but don't add to results.

        # Ways
        for way in group.ways:
            info = _parse_info(way.info) if way.HasField("info") else {}
            tags = _tags_from_sids(list(way.keys), list(way.vals), string_table)
            elements.append(OSMElement(
                elem_type="way",
                elem_id=way.id,
                version=info.get("version"),
                timestamp=info.get("timestamp"),
                changeset=info.get("changeset"),
                uid=info.get("uid"),
                lat=None,
                lon=None,
                tags=tags,
                refs=list(way.refs),
            ))

        # Relations
        for rel in group.relations:
            info = _parse_info(rel.info) if rel.HasField("info") else {}
            tags = _tags_from_sids(list(rel.keys), list(rel.vals), string_table)
            roles = [
                string_table[sid] for sid in list(rel.roles_sids)
                if sid < len(string_table)
            ]
            elements.append(OSMElement(
                elem_type="relation",
                elem_id=rel.id,
                version=info.get("version"),
                timestamp=info.get("timestamp"),
                changeset=info.get("changeset"),
                uid=info.get("uid"),
                lat=None,
                lon=None,
                tags=tags,
                refs=list(rel.refs),
                roles=roles,
            ))

    return elements


# ---------------------------------------------------------------------------
# Main processor
# ---------------------------------------------------------------------------


class OSMProcessor:
    """Process a local OSM PBF extract and extract business elements."""

    def __init__(
        self,
        pbf_path: str,
        extract_info: OSMExtractInfo,
        category_tags: Dict[str, List[Tuple[str, str, str]]],
    ):
        self.pbf_path = pbf_path
        self.extract_info = extract_info
        self.category_tags = category_tags

    def iter_elements(
        self,
        tag_filter: Optional[Dict[str, List[str]]] = None,
    ) -> Iterator[OSMElement]:
        """
        Yield OSMElement objects from the PBF file.

        If tag_filter is provided (mapping tag_key -> list of accepted values),
        only elements with matching tags are yielded.
        """
        for btype, data in _iter_blobs_varint(self.pbf_path):
            if btype != "OSMData" or data is None:
                continue
            for elem in _parse_primitive_block(data):
                if tag_filter and not self._matches_filter(elem, tag_filter):
                    continue
                yield elem

    def _matches_filter(
        self,
        elem: OSMElement,
        tag_filter: Dict[str, List[str]],
    ) -> bool:
        for key, values in tag_filter.items():
            if key in elem.tags and elem.tags[key] in values:
                return True
        return False

    def extract_businesses(self) -> List[OSMElement]:
        """Extract all elements matching any business category tag."""
        # Build a tag filter from category tags (skip wildcards)
        tag_filter: Dict[str, List[str]] = {}
        wildcard_keys: List[str] = []

        for _cat, tags in self.category_tags.items():
            for tag_key, tag_value, _conf in tags:
                if tag_value == "*":
                    wildcard_keys.append(tag_key)
                else:
                    tag_filter.setdefault(tag_key, []).append(tag_value)

        results: List[OSMElement] = []
        for elem in self.iter_elements(tag_filter):
            # Also match wildcard keys (any element with this key at all)
            if any(k in elem.tags for k in wildcard_keys):
                if elem not in results:
                    results.append(elem)
            else:
                results.append(elem)

        logger.info("Extracted %d candidate business elements", len(results))
        return results


def build_extract_info(
    source_url: str,
    filename: str,
    file_size: int,
    md5: Optional[str],
    header_block: Optional[HeaderBlock] = None,
) -> OSMExtractInfo:
    """Build OSMExtractInfo from download metadata and optional PBF header."""
    extract_timestamp = None
    if header_block and header_block.osmosis_replication_timestamp != -1:
        extract_timestamp = str(header_block.osmosis_replication_timestamp)

    return OSMExtractInfo(
        source_url=source_url,
        filename=filename,
        file_size=file_size,
        md5=md5,
        extract_timestamp=extract_timestamp,
        processed_at=datetime.now(timezone.utc).isoformat(),
    )
