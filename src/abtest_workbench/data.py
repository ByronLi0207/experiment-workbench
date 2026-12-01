"""Load the public Hillstrom experiment and verify its local cache."""

from __future__ import annotations

import csv
import hashlib
import math
import time
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser

import numpy as np
from numpy.typing import NDArray


HILLSTROM_HOME = "https://blog.minethatdata.com/2008/03/minethatdata-e-mail-analytics-and-data.html"
HILLSTROM_URL = (
    "http://www.minethatdata.com/"
    "Kevin_Hillstrom_MineThatData_E-MailAnalytics_DataMiningChallenge_2008.03.20.csv"
)
HILLSTROM_FILENAME = "hillstrom.csv"
HILLSTROM_BYTES = 3_964_977
HILLSTROM_SHA256 = "0e5893329d8b93cefecc571777672028290ab69865718020c78c7284f291aece"
HILLSTROM_SOURCE_ROWS = 64_000
_HILLSTROM_ROBOTS = "http://www.minethatdata.com/robots.txt"
_HILLSTROM_COLUMNS = (
    "recency", "history_segment", "history", "mens", "womens", "zip_code", "newbie",
    "channel", "segment", "visit", "conversion", "spend",
)
_USER_AGENT = "ExperimentWorkbench"


class DatasetError(ValueError):
    """The required source could not be fetched or validated."""


@dataclass(frozen=True)
class ExperimentData:
    """One row per randomized unit after selection of an A/B contrast."""

    unit_id: NDArray[np.str_]
    treatment: NDArray[np.int64]
    outcome: NDArray[np.float64]
    covariate: NDArray[np.float64]
    segment: NDArray[np.str_]
    label: str
    control_label: str
    treatment_label: str
    expected_treatment_share: float
    has_chronology: bool = False


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # The downloader sends only explicit, paced requests to the original host.
        return None


def _read_url(url: str, maximum: int) -> bytes:
    request = Request(url, headers={"User-Agent": _USER_AGENT})
    with build_opener(_NoRedirects()).open(request, timeout=25) as response:
        payload = response.read(maximum + 1)
    if len(payload) > maximum:
        raise DatasetError("Publisher response exceeded the expected size.")
    return payload


def _download_hillstrom() -> bytes:
    robots = RobotFileParser(_HILLSTROM_ROBOTS)
    try:
        instructions = _read_url(_HILLSTROM_ROBOTS, 512_000)
    except HTTPError as error:
        if error.code not in (404, 410):
            raise DatasetError(f"Could not check publisher robots.txt (HTTP {error.code}).") from error
        instructions = b""
    except (URLError, OSError) as error:
        raise DatasetError("Could not check publisher robots.txt. Retry or use a verified cache.") from error
    robots.parse(instructions.decode("utf-8", errors="replace").splitlines())
    if not robots.can_fetch(_USER_AGENT, HILLSTROM_URL):
        raise DatasetError("The publisher's robots.txt disallows downloading the Hillstrom CSV.")

    rate = robots.request_rate(_USER_AGENT)
    rate_delay = rate.seconds / rate.requests if rate and rate.requests > 0 else 0.0
    time.sleep(max(0.6, robots.crawl_delay(_USER_AGENT) or 0.0, rate_delay))
    try:
        return _read_url(HILLSTROM_URL, HILLSTROM_BYTES)
    except (URLError, OSError) as error:
        raise DatasetError("Could not download the publisher's Hillstrom CSV. Retry or use a verified cache.") from error


def _matches_pin(payload: bytes) -> bool:
    return len(payload) == HILLSTROM_BYTES and hashlib.sha256(payload).hexdigest() == HILLSTROM_SHA256


def fetch_hillstrom(cache_dir: Path, *, download: bool = True) -> Path:
    """Return the original CSV after checking its size and SHA-256 digest."""
    cache = Path(cache_dir) / HILLSTROM_FILENAME
    invalid_cache = False
    try:
        with cache.open("rb") as existing:
            invalid_cache = not _matches_pin(existing.read(HILLSTROM_BYTES + 1))
        if not invalid_cache:
            return cache
    except FileNotFoundError:
        pass
    if not download:
        status = "invalid" if invalid_cache else "missing"
        raise DatasetError(f"The Hillstrom cache is {status}. Enable download or supply the original file.")

    payload = _download_hillstrom()
    if not _matches_pin(payload):
        raise DatasetError("Publisher CSV does not match the expected size and SHA-256. Cache was not changed.")
    cache.parent.mkdir(parents=True, exist_ok=True)
    staged = NamedTemporaryFile(dir=cache.parent, prefix=".hillstrom-", delete=False)
    temporary = Path(staged.name)
    try:
        with staged:
            staged.write(payload)
        temporary.replace(cache)
    finally:
        temporary.unlink(missing_ok=True)
    return cache


def load_hillstrom(cache_dir: Path, *, download: bool = True) -> ExperimentData:
    """Read two original assignment arms and their two-week visit outcome."""
    source = fetch_hillstrom(cache_dir, download=download)
    units, assignments, outcomes, histories, channels = [], [], [], [], []
    arm_codes = {"No E-Mail": 0, "Mens E-Mail": 1, "Womens E-Mail": 2}
    row_number = 0
    with source.open(encoding="utf-8", newline="") as handle:
        rows = csv.DictReader(handle)
        if tuple(rows.fieldnames or ()) != _HILLSTROM_COLUMNS:
            raise DatasetError("Hillstrom CSV columns do not match the publisher's schema.")
        for row_number, row in enumerate(rows, start=1):
            try:
                assignment = arm_codes[row["segment"]]
                visit = int(row["visit"])
                spend_history = float(row["history"])
            except (KeyError, TypeError, ValueError) as error:
                raise DatasetError(f"Invalid values in Hillstrom source row {row_number}.") from error
            channel = row["channel"]
            if (
                visit not in (0, 1)
                or not math.isfinite(spend_history)
                or spend_history < 0
                or channel not in {"Phone", "Web", "Multichannel"}
            ):
                raise DatasetError(f"Invalid values in Hillstrom source row {row_number}.")
            if assignment < 2:
                units.append(str(row_number))
                assignments.append(assignment)
                outcomes.append(visit)
                histories.append(spend_history)
                channels.append(channel)
    if row_number != HILLSTROM_SOURCE_ROWS or set(assignments) != {0, 1}:
        raise DatasetError("Hillstrom CSV does not contain the expected rows and assignment arms.")

    return ExperimentData(
        unit_id=np.asarray(units, dtype=str),
        treatment=np.asarray(assignments, dtype=np.int64),
        outcome=np.asarray(outcomes, dtype=float),
        covariate=np.asarray(histories, dtype=float),
        segment=np.asarray(channels, dtype=str),
        label="MineThatData email experiment",
        control_label="No email",
        treatment_label="Men's merchandise email",
        expected_treatment_share=0.5,
    )
