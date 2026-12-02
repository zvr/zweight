#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

"""Summarize timestamped weight measurements using only the standard library."""

import argparse
import math
import statistics
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path


@dataclass(frozen=True)
class Measurement:
    timestamp: datetime
    weight: float


def read_measurements(lines: Iterable[str]) -> list[Measurement]:
    """Read whitespace-separated ISO timestamps and positive weights."""
    measurements = []
    timezone_aware = None
    for line_number, line in enumerate(lines, start=1):
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        fields = line.split()
        if len(fields) != 2:
            raise ValueError(f"Line {line_number}: expected a timestamp and a weight")
        try:
            timestamp = datetime.fromisoformat(fields[0])
        except ValueError as error:
            raise ValueError(f"Line {line_number}: invalid ISO timestamp {fields[0]!r}") from error
        try:
            weight = float(fields[1])
        except ValueError as error:
            raise ValueError(f"Line {line_number}: invalid weight {fields[1]!r}") from error
        if not math.isfinite(weight) or weight <= 0:
            raise ValueError(f"Line {line_number}: weight must be finite and positive")
        aware = timestamp.utcoffset() is not None
        if timezone_aware is not None and timezone_aware != aware:
            raise ValueError(f"Line {line_number}: cannot mix timestamps with and without timezones")
        timezone_aware = aware
        if aware:
            timestamp = timestamp.astimezone(UTC)
        measurements.append(Measurement(timestamp, weight))
    if not measurements:
        raise ValueError("No measurements found")
    return sorted(measurements, key=lambda measurement: measurement.timestamp)


def weekly_trend(measurements: list[Measurement]) -> float | None:
    """Return the least-squares slope per week, or None without a time span."""
    if not measurements:
        return None
    origin = measurements[0].timestamp
    weeks = [(item.timestamp - origin).total_seconds() / (7 * 86400) for item in measurements]
    mean_time = statistics.mean(weeks)
    mean_weight = statistics.mean(item.weight for item in measurements)
    variance = sum((week - mean_time) ** 2 for week in weeks)
    if variance == 0:
        return None
    return sum((week - mean_time) * (item.weight - mean_weight) for week, item in zip(weeks, measurements)) / variance


def format_report(measurements: list[Measurement], unit: str = "kg") -> str:
    if not measurements:
        raise ValueError("No measurements found")
    measurements = sorted(measurements, key=lambda item: item.timestamp)
    first, last = measurements[0], measurements[-1]
    weights = [item.weight for item in measurements]
    change = last.weight - first.weight
    elapsed_days = (last.timestamp - first.timestamp).total_seconds() / 86400
    recent = [item for item in measurements if item.timestamp >= last.timestamp - timedelta(days=30)]

    def trend_text(items: list[Measurement]) -> str:
        slope = weekly_trend(items)
        if slope is None:
            return "unavailable (need measurements at different times)"
        return f"{slope:+.3f} {unit}/week"

    return "\n".join([
        f"Measurements: {len(measurements)}",
        f"Period: {first.timestamp.isoformat()} to {last.timestamp.isoformat()}",
        f"Elapsed time: {elapsed_days:.2f} days",
        f"First weight: {first.weight:.2f} {unit}",
        f"Latest weight: {last.weight:.2f} {unit}",
        f"Minimum: {min(weights):.2f} {unit}",
        f"Maximum: {max(weights):.2f} {unit}",
        f"Mean: {statistics.mean(weights):.2f} {unit}",
        f"Median: {statistics.median(weights):.2f} {unit}",
        f"Standard deviation (population): {statistics.pstdev(weights):.2f} {unit}",
        f"Overall change: {change:+.2f} {unit} ({change / first.weight * 100:+.2f}%)",
        f"Overall linear trend: {trend_text(measurements)}",
        f"Last 30 days: {len(recent)} measurements, mean {statistics.mean(item.weight for item in recent):.2f} {unit}",
        f"Last 30 days linear trend: {trend_text(recent)}",
    ])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path, help="file containing ISO timestamp / weight pairs")
    parser.add_argument("--unit", default="kg", help="weight unit label (default: kg; no conversion)")
    args = parser.parse_args()
    try:
        with args.file.open(encoding="utf-8") as source:
            measurements = read_measurements(source)
        report = format_report(measurements, args.unit)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    print(report)


if __name__ == "__main__":
    main()
