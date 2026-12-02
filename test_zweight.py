#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

import io
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from zweight import format_report, read_measurements, weekly_trend


class WeightTests(unittest.TestCase):
    def test_reads_sorts_and_ignores_blank_lines_and_comments(self):
        measurements = read_measurements(io.StringIO("# weights\n\n2024-01-08T12:00:00\t79\n2024-01-01T12:00:00 80\n"))
        self.assertEqual([item.weight for item in measurements], [80, 79])
        self.assertEqual(weekly_trend(measurements), -1)

    def test_summary_statistics(self):
        measurements = read_measurements(["2024-01-01 80", "2024-01-08 78", "2024-01-15 76"])
        report = format_report(measurements)
        for expected in [
            "Measurements: 3",
            "Elapsed time: 14.00 days",
            "First weight: 80.00 kg",
            "Latest weight: 76.00 kg",
            "Minimum: 76.00 kg",
            "Maximum: 80.00 kg",
            "Mean: 78.00 kg",
            "Median: 78.00 kg",
            "Standard deviation (population): 1.63 kg",
            "Overall change: -4.00 kg (-5.00%)",
            "Overall linear trend: -2.000 kg/week",
        ]:
            with self.subTest(expected=expected):
                self.assertIn(expected, report)

    def test_trend_uses_elapsed_time_not_measurement_number(self):
        measurements = read_measurements(["2024-01-01 80", "2024-01-08 79", "2024-01-29 76"])
        self.assertAlmostEqual(weekly_trend(measurements), -1)

    def test_recent_window_is_relative_to_latest_measurement(self):
        measurements = read_measurements(["2023-12-01 90", "2024-01-01 80", "2024-01-24 77", "2024-01-31 76"])
        report = format_report(measurements)
        self.assertIn("Last 30 days: 3 measurements, mean 77.67 kg", report)
        self.assertIn("Last 30 days linear trend:", report)

    def test_single_measurement_and_duplicate_times(self):
        for lines in [["2024-01-01 80"], ["2024-01-01 80", "2024-01-01 82"]]:
            with self.subTest(lines=lines):
                measurements = read_measurements(lines)
                self.assertIsNone(weekly_trend(measurements))
                self.assertIn("unavailable", format_report(measurements))
        self.assertIsNone(weekly_trend([]))
        with self.assertRaisesRegex(ValueError, "No measurements"):
            format_report([])

    def test_constant_and_increasing_trends(self):
        for end_weight, slope in [(80, 0), (82, 2)]:
            with self.subTest(end_weight=end_weight):
                measurements = read_measurements(["2024-01-01 80", f"2024-01-08 {end_weight}"])
                self.assertEqual(weekly_trend(measurements), slope)

    def test_invalid_input_has_line_number(self):
        for invalid in [
            "bad 80",
            "2024-01-01 bad",
            "2024-01-01 0",
            "2024-01-01 -1",
            "2024-01-01 nan",
            "2024-01-01 inf",
            "2024-01-01",
            "2024-01-01 80 extra",
            "2024-01-02T00:00:00Z 80",
        ]:
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "Line 2:"):
                read_measurements(["2024-01-01 80", invalid])
        with self.assertRaisesRegex(ValueError, "No measurements"):
            read_measurements(["", "# comment"])

    def test_timezone_offsets_are_normalized(self):
        measurements = read_measurements(["2024-01-08T02:00:00+02:00 79", "2024-01-01T00:00:00Z 80"])
        self.assertEqual(weekly_trend(measurements), -1)
        self.assertEqual(measurements[-1].timestamp.hour, 0)

    def test_cli_success_and_failure(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "weights.txt"
            source.write_text("2024-01-01 180\n2024-01-08 179\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), str(source), "--unit", "lb"], capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Overall change: -1.00 lb", result.stdout)
            source.write_text("2024-01-01 nan\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), str(source)], capture_output=True, text=True, check=False
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Line 1: weight must be finite and positive", result.stderr)
            self.assertEqual(result.stdout, "")
            result = subprocess.run(
                [sys.executable, str(script), str(Path(directory) / "missing.txt")],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("error:", result.stderr)


if __name__ == "__main__":
    unittest.main()
