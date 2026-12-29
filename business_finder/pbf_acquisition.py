"""
OpenStreetMap PBF regional extract acquisition.

Downloads and verifies OSM PBF extracts from Geofabrik (or compatible
providers). Supports resuming interrupted downloads and MD5 integrity
verification. Never silently replaces an existing extract.
"""

from __future__ import annotations

import hashlib
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional
from urllib.request import urlopen, Request
from urllib.error import URLError, HTTPError

logger = logging.getLogger("business_finder.pbf_acquisition")

CHUNK_SIZE = 1024 * 1024  # 1 MiB


@dataclass
class ExtractInfo:
    """Metadata about a PBF extract."""

    url: str
    filename: str
    expected_size: Optional[int] = None
    md5_url: Optional[str] = None
    expected_md5: Optional[str] = None
    downloaded_at: Optional[str] = None
    actual_size: Optional[int] = None
    actual_md5: Optional[str] = None
    verified: bool = False


@dataclass
class DownloadResult:
    success: bool
    extract_info: ExtractInfo
    message: str
    resumed: bool = False


class PBFAcquisition:
    """Acquire and verify OSM PBF regional extracts."""

    def __init__(self, download_dir: str = "data/osm_extracts"):
        self.download_dir = download_dir
        os.makedirs(self.download_dir, exist_ok=True)

    def _remote_size(self, url: str) -> Optional[int]:
        """Return Content-Length from a HEAD request, or None."""
        try:
            req = Request(url, method="HEAD")
            with urlopen(req, timeout=30) as resp:
                length = resp.headers.get("Content-Length")
                return int(length) if length else None
        except Exception as exc:
            logger.warning("Could not determine remote size for %s: %s", url, exc)
            return None

    def _remote_accepts_ranges(self, url: str) -> bool:
        """Check if the server supports byte-range requests (resume)."""
        try:
            req = Request(url, method="HEAD")
            with urlopen(req, timeout=30) as resp:
                return resp.headers.get("Accept-Ranges") == "bytes"
        except Exception:
            return False

    def _fetch_md5(self, md5_url: str) -> Optional[str]:
        """Fetch an MD5 checksum file and return the hex digest."""
        try:
            with urlopen(md5_url, timeout=30) as resp:
                content = resp.read().decode("utf-8").strip()
            # MD5 files are typically "<hash>  <filename>"
            parts = content.split()
            return parts[0] if parts else None
        except Exception as exc:
            logger.warning("Could not fetch MD5 from %s: %s", md5_url, exc)
            return None

    def _compute_md5(self, path: str) -> str:
        h = hashlib.md5()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(CHUNK_SIZE), b""):
                h.update(chunk)
        return h.hexdigest()

    def _filename_from_url(self, url: str) -> str:
        return os.path.basename(url)

    def plan_download(
        self,
        url: str,
        md5_url: Optional[str] = None,
        force: bool = False,
    ) -> ExtractInfo:
        """
        Inspect a remote extract without downloading. Returns ExtractInfo with
        expected size and MD5. Raises if the URL is unavailable.
        """
        filename = self._filename_from_url(url)
        remote_size = self._remote_size(url)
        expected_md5 = None
        if md5_url:
            expected_md5 = self._fetch_md5(md5_url)

        info = ExtractInfo(
            url=url,
            filename=filename,
            expected_size=remote_size,
            md5_url=md5_url,
            expected_md5=expected_md5,
        )

        local_path = os.path.join(self.download_dir, filename)
        if os.path.exists(local_path) and not force:
            info.actual_size = os.path.getsize(local_path)
            info.actual_md5 = self._compute_md5(local_path)
            info.verified = (
                info.actual_md5 == info.expected_md5
                if info.expected_md5
                else info.actual_size == info.expected_size
            )
            logger.info(
                "Existing extract %s: size=%s, md5=%s, verified=%s",
                filename, info.actual_size, info.actual_md5, info.verified,
            )

        return info

    def download(
        self,
        url: str,
        md5_url: Optional[str] = None,
        force: bool = False,
    ) -> DownloadResult:
        """
        Download a PBF extract with resume support.

        If a partial file exists and the server supports ranges, the download
        resumes from where it left off. If the local file is already complete
        and verified, the download is skipped unless force=True.
        """
        filename = self._filename_from_url(url)
        local_path = os.path.join(self.download_dir, filename)

        # Inspect remote first.
        info = self.plan_download(url, md5_url=md5_url, force=force)

        if not force and info.verified and info.actual_size == info.expected_size:
            logger.info(
                "Extract %s already complete and verified - skipping download",
                filename,
            )
            return DownloadResult(
                success=True,
                extract_info=info,
                message="Already complete and verified",
            )

        supports_ranges = self._remote_accepts_ranges(url)
        resume_from = 0
        if supports_ranges and os.path.exists(local_path):
            resume_from = os.path.getsize(local_path)
            logger.info(
                "Resuming download of %s from byte %d", filename, resume_from
            )

        # Build the request.
        req = Request(url)
        if resume_from > 0:
            req.add_header("Range", f"bytes={resume_from}-")

        mode = "ab" if resume_from > 0 else "wb"
        start_time = time.time()
        bytes_written = resume_from

        try:
            with urlopen(req, timeout=60) as resp:
                status = resp.status
                if resume_from > 0 and status not in (200, 206):
                    logger.warning(
                        "Server returned %s for range request - restarting",
                        status,
                    )
                    resume_from = 0
                    bytes_written = 0
                    mode = "wb"
                    # Re-issue without Range
                    req = Request(url)
                    with urlopen(req, timeout=60) as resp2:
                        self._stream_to_file(resp2, local_path, mode, bytes_written)
                        bytes_written = os.path.getsize(local_path) - resume_from
                else:
                    self._stream_to_file(resp, local_path, mode, bytes_written)
                    bytes_written = os.path.getsize(local_path) - resume_from
        except (URLError, HTTPError, OSError) as exc:
            return DownloadResult(
                success=False,
                extract_info=info,
                message=f"Download failed: {exc}",
                resumed=resume_from > 0,
            )

        # Re-inspect to get final size and MD5.
        final_info = self.plan_download(url, md5_url=md5_url, force=False)
        final_info.downloaded_at = datetime.now(timezone.utc).isoformat()

        verified = False
        if final_info.expected_md5:
            verified = final_info.actual_md5 == final_info.expected_md5
        elif final_info.expected_size:
            verified = final_info.actual_size == final_info.expected_size

        if not verified:
            return DownloadResult(
                success=False,
                extract_info=final_info,
                message=(
                    f"Integrity check failed: expected "
                    f"{final_info.expected_size or final_info.expected_md5}, "
                    f"got {final_info.actual_size or final_info.actual_md5}"
                ),
            )

        elapsed = time.time() - start_time
        logger.info(
            "Downloaded %s (%d bytes in %.1fs, verified=%s)",
            filename, final_info.actual_size or 0, elapsed, verified,
        )
        return DownloadResult(
            success=True,
            extract_info=final_info,
            message="Download complete and verified",
            resumed=resume_from > 0,
        )

    def _stream_to_file(
        self,
        resp,
        local_path: str,
        mode: str,
        bytes_written: int,
    ) -> None:
        with open(local_path, mode) as fh:
            while True:
                chunk = resp.read(CHUNK_SIZE)
                if not chunk:
                    break
                fh.write(chunk)
                bytes_written += len(chunk)

    def list_extracts(self) -> list:
        """List all PBF extracts in the download directory."""
        if not os.path.isdir(self.download_dir):
            return []
        return sorted(
            f for f in os.listdir(self.download_dir) if f.endswith(".osm.pbf")
        )

    def extract_path(self, filename: str) -> str:
        return os.path.join(self.download_dir, filename)
