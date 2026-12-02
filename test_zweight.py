#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

import io
import subprocess
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from xml.etree import ElementTree

from zweight import (
    daily_averages,
    filter_measurements,
    format_report,
    monthly_comparison,
    parse_date,
    read_measurements,
    rolling_averages,
    weekly_trend,
    write_chart,
)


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
                [sys.executable, str(script), str(source)], capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Overall change: -1.00 kg", result.stdout)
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

    def test_daily_aggregation_and_report(self):
        measurements = read_measurements(["2024-01-02T12:00:00 70", "2024-01-01T08:00:00 80", "2024-01-01T20:00:00 84"])
        daily = daily_averages(measurements)
        self.assertEqual([item.weight for item in daily], [82, 70])
        self.assertTrue(all(item.timestamp.hour == 0 for item in daily))
        self.assertEqual(daily_averages([]), [])
        self.assertIn("Mean: 78.00 kg", format_report(measurements))
        report = format_report(measurements, daily=True)
        self.assertIn("Measurements: 2", report)
        self.assertIn("Statistics basis: daily averages (3 readings)", report)
        self.assertIn("Mean: 76.00 kg", report)
        self.assertIn("Overall change: -12.00 kg", report)

    def test_rolling_calendar_windows_and_daily_weighting(self):
        measurements = read_measurements([
            "2024-01-01 80",
            "2024-01-01T12:00:00 84",
            "2024-01-07 70",
            "2024-01-08 60",
            "2024-02-06 50",
        ])
        self.assertEqual([item.weight for item in rolling_averages(measurements, 7)], [82, 76, 65, 50])
        self.assertEqual([item.weight for item in rolling_averages(measurements, 30)], [82, 76, 212 / 3, 55])
        self.assertEqual(rolling_averages([], 7), [])
        with self.assertRaisesRegex(ValueError, "positive"):
            rolling_averages(measurements, 0)
        self.assertIn("Latest 7-day rolling average (daily-weighted): 50.00 kg", format_report(measurements))
        self.assertIn("Latest 30-day rolling average (daily-weighted): 55.00 kg", format_report(measurements))

    def test_inclusive_date_filtering_and_invalid_ranges(self):
        measurements = read_measurements([
            "2024-01-01T23:59:59 80",
            "2024-01-02T00:00:00 79",
            "2024-01-02T23:59:59 78",
            "2024-01-03 77",
        ])
        self.assertEqual(
            [item.weight for item in filter_measurements(measurements, date(2024, 1, 2), date(2024, 1, 2))], [79, 78]
        )
        self.assertEqual(len(filter_measurements(measurements, since=date(2024, 1, 2))), 3)
        self.assertEqual(len(filter_measurements(measurements, until=date(2024, 1, 2))), 3)
        self.assertEqual(filter_measurements(measurements), measurements)
        with self.assertRaisesRegex(ValueError, "on or before"):
            filter_measurements(measurements, date(2024, 2, 1), date(2024, 1, 1))
        with self.assertRaisesRegex(ValueError, "selected date range"):
            filter_measurements(measurements, since=date(2025, 1, 1))
        aware = read_measurements(["2024-01-02T01:00:00+02:00 80"])
        self.assertEqual(len(filter_measurements(aware, until=date(2024, 1, 1))), 1)
        self.assertIsNotNone(daily_averages(aware)[0].timestamp.tzinfo)
        self.assertEqual(parse_date("2024-02-29"), date(2024, 2, 29))

    def test_monthly_comparison_crosses_year_and_does_not_skip_missing_months(self):
        measurements = read_measurements([
            "2023-12-01 80",
            "2023-12-01T12:00:00 84",
            "2023-12-20 78",
            "2024-01-01 76",
            "2024-03-01 74",
        ])
        lines = monthly_comparison(measurements)
        self.assertIn("2023-12 | 3 | 2 | 80.00 | unavailable", lines)
        self.assertIn("2024-01 | 1 | 1 | 76.00 | -4.00", lines)
        self.assertIn("2024-03 | 1 | 1 | 74.00 | unavailable", lines)
        filtered = filter_measurements(measurements, since=date(2024, 1, 1))
        self.assertIn("2024-01 | 1 | 1 | 76.00 | unavailable", monthly_comparison(filtered))

    def test_svg_series_values_and_edge_cases(self):
        ns = {"svg": "http://www.w3.org/2000/svg"}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "weight.svg"
            for lines in [
                ["2024-01-01 80", "2024-01-07 70", "2024-01-08 60"],
                ["2024-01-01 80"],
                ["2024-01-01T12:00:00 80", "2024-01-01T12:00:00 80"],
                ["2024-01-01T00:00:00Z 80", "2024-01-08T00:00:00Z 80"],
            ]:
                with self.subTest(lines=lines):
                    measurements = read_measurements(lines)
                    write_chart(measurements, path)
                    root = ElementTree.parse(path).getroot()
                    self.assertIsNotNone(root.find("svg:title", ns))
                    readings = root.findall('.//svg:circle[@r="3"]', ns)
                    self.assertEqual(len(readings), len(measurements))
                    curves = root.findall(".//svg:polyline", ns)
                    self.assertEqual([curve.attrib["data-window"] for curve in curves], ["7", "30"])
                    low, high = min(item.weight for item in measurements), max(item.weight for item in measurements)
                    padding = max((high - low) * 0.1, 0.5)
                    for curve, days in zip(curves, (7, 30), strict=True):
                        points = [tuple(map(float, point.split(","))) for point in curve.attrib["points"].split()]
                        averages = rolling_averages(measurements, days)
                        self.assertEqual(len(points), len(averages))
                        for (x, y), item in zip(points, averages, strict=True):
                            self.assertGreaterEqual(x, 80)
                            self.assertLessEqual(x, 920)
                            expected_y = 70 + 380 * (high + padding - item.weight) / (high - low + 2 * padding)
                            self.assertAlmostEqual(y, expected_y, delta=0.005)
            with self.assertRaisesRegex(ValueError, "No measurements"):
                write_chart([], path)

    def test_cli_filters_daily_chart_and_errors(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "weights.txt"
            chart = Path(directory) / "weight.svg"
            source.write_text("2024-01-01 90\n2024-01-02 80\n2024-01-02T12:00:00 84\n2024-01-03 70\n", encoding="utf-8")

            def run(*options):
                return subprocess.run(
                    [sys.executable, str(script), str(source), *options], capture_output=True, text=True, check=False
                )

            result = run("--since", "2024-01-02", "--until", "2024-01-03", "--daily", "--chart", str(chart))
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Measurements: 2", result.stdout)
            self.assertIn("Mean: 76.00 kg", result.stdout)
            self.assertIn("2024-01 | 3 | 2 | 76.00 | unavailable", result.stdout)
            self.assertIn("Chart written to", result.stdout)
            self.assertEqual(
                len(ElementTree.parse(chart).getroot().findall('.//{http://www.w3.org/2000/svg}circle[@r="3"]')), 3
            )
            original = source.read_text(encoding="utf-8")
            for options, error in [
                (("--since", "2024-02-30"), "YYYY-MM-DD"),
                (("--since", "20240101"), "YYYY-MM-DD"),
                (("--since", "2024-02-01", "--until", "2024-01-01"), "on or before"),
                (("--until", "2023-12-31"), "selected date range"),
                (("--unit", "lb"), "unrecognized arguments"),
                (("--chart", str(source)), "must not overwrite"),
                (("--chart", str(Path(directory) / "missing" / "chart.svg")), "error:"),
            ]:
                with self.subTest(options=options):
                    result = run(*options)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(error, result.stderr)
                    self.assertEqual(result.stdout, "")
            self.assertEqual(source.read_text(encoding="utf-8"), original)

    def test_cli_merges_files_and_directories_before_analysis(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            inputs = root / "readings"
            inputs.mkdir()
            first = inputs / "a.txt"
            first.write_text("2024-01-02 78\n2024-01-01 80\n", encoding="utf-8")
            second = inputs / "b.data"
            second.write_text("2024-02-01 74\n2024-01-01T12:00:00 84\n", encoding="utf-8")
            nested = inputs / "nested"
            nested.mkdir()
            (nested / "ignored.txt").write_text("not weight data", encoding="utf-8")
            extra = root / "extra"
            extra.write_text("2024-02-08 72\n", encoding="utf-8")
            chart = root / "weight.svg"

            def run(*arguments):
                return subprocess.run(
                    [sys.executable, str(script), *map(str, arguments)], capture_output=True, text=True, check=False
                )

            files = run(first, second, extra)
            expanded = run(inputs, first, extra, inputs)
            self.assertEqual(files.returncode, 0, files.stderr)
            self.assertEqual(expanded.returncode, 0, expanded.stderr)
            self.assertEqual(files.stdout, expanded.stdout)
            self.assertIn("Measurements: 5", files.stdout)
            self.assertIn("First weight: 80.00 kg", files.stdout)
            self.assertIn("Latest weight: 72.00 kg", files.stdout)
            self.assertIn("2024-01 | 3 | 2 | 80.00 | unavailable", files.stdout)
            self.assertIn("2024-02 | 2 | 2 | 73.00 | -7.00", files.stdout)
            selected = run(inputs, extra, "--since", "2024-01-01", "--until", "2024-01-02", "--daily", "--chart", chart)
            self.assertEqual(selected.returncode, 0, selected.stderr)
            self.assertIn("Measurements: 2", selected.stdout)
            self.assertIn("Mean: 80.00 kg", selected.stdout)
            self.assertEqual(
                len(ElementTree.parse(chart).getroot().findall('.//{http://www.w3.org/2000/svg}circle[@r="3"]')), 3
            )
            original = first.read_text(encoding="utf-8")
            overwrite = run(inputs, "--chart", first)
            self.assertNotEqual(overwrite.returncode, 0)
            self.assertIn("must not overwrite", overwrite.stderr)
            self.assertEqual(overwrite.stdout, "")
            self.assertEqual(first.read_text(encoding="utf-8"), original)

    def test_cli_multi_input_errors_identify_source(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            good = root / "good.txt"
            good.write_text("2024-01-01 80\n", encoding="utf-8")
            bad = root / "bad.txt"
            empty_directory = root / "empty"
            empty_directory.mkdir()

            def run(*arguments):
                return subprocess.run(
                    [sys.executable, str(script), *map(str, arguments)], capture_output=True, text=True, check=False
                )

            for content, message in [
                ("2024-01-02 79\nbad data\n", "Line 2:"),
                ("# no readings\n", "No measurements found"),
                ("2024-01-02T00:00:00Z 79\n", "across input files"),
            ]:
                with self.subTest(content=content):
                    bad.write_text(content, encoding="utf-8")
                    result = run(good, bad)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(str(bad), result.stderr)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(result.stdout, "")
            bad.write_bytes(b"\xff")
            result = run(good, bad)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(str(bad), result.stderr)
            self.assertNotIn("Traceback", result.stderr)
            for path, message in [(empty_directory, "no input files"), (root / "missing", "missing")]:
                with self.subTest(path=path):
                    result = run(good, path)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(message, result.stderr)
                    self.assertEqual(result.stdout, "")
            result = run()
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("required", result.stderr)

    def test_cli_timezone_aware_files_and_duplicate_readings(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            first = root / "first"
            second = root / "second"
            first.write_text("2024-01-01T00:00:00Z 80\n", encoding="utf-8")
            second.write_text("2024-01-01T02:00:00+02:00 80\n2024-01-08T02:00:00+02:00 79\n", encoding="utf-8")
            result = subprocess.run(
                [sys.executable, str(script), str(root)], capture_output=True, text=True, check=False
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Measurements: 3", result.stdout)
            self.assertIn("Overall linear trend: -1.000 kg/week", result.stdout)


if __name__ == "__main__":
    unittest.main()
