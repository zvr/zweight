#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree as ET

from zweight import (
    format_chart,
    format_report,
    quality_report,
    read_measurements,
    robust_weekly_trend,
    rolling_averages,
    trend_comparison,
    validate_outputs,
    write_html,
)


class AnalyticsTests(unittest.TestCase):
    def test_warning_thresholds_duplicates_and_coverage(self):
        measurements = read_measurements([
            "2024-01-01 80",
            "2024-01-01 80",
            "2024-01-01 82",
            "2024-01-08 83",
            "2024-02-07 83",
            "2024-03-09 83",
        ])
        lines = quality_report(measurements)
        self.assertIn("Exact duplicate readings: 1 extra copies", lines)
        self.assertIn("Repeated timestamps: 2 extra readings (including exact duplicates)", lines)
        self.assertIn("Measured days: 4 / 69 (5.8% of recorded date span)", lines)
        self.assertIn("Median reading interval: 7.00 days", lines)
        self.assertIn("Longest reading interval: 31.00 days", lines)
        self.assertEqual(len([line for line in lines if line.startswith("Long gap:")]), 1)
        self.assertIn("Measurements: 6", format_report(measurements))
        boundary = quality_report(read_measurements(["2024-01-01 80", "2024-01-08 82"]))
        self.assertIn("Large daily-average change: 2024-01-01 to 2024-01-08 (+2.00 kg over 7 days)", boundary)
        for lines in [["2024-01-01 80", "2024-01-08 81.99"], ["2024-01-01 80", "2024-01-09 82"]]:
            self.assertFalse(
                any(line.startswith("Large daily-average") for line in quality_report(read_measurements(lines)))
            )
        single = quality_report(read_measurements(["2024-01-01 80"]))
        self.assertIn("Measured days: 1 / 1 (100.0% of recorded date span)", single)
        self.assertIn("Reading intervals: unavailable (need two readings)", single)
        self.assertIn("None detected with the configured rules.", single)
        with self.assertRaisesRegex(ValueError, "No measurements"):
            quality_report([])

    def test_robust_slope_resists_endpoint_spike_and_uses_elapsed_days(self):
        measurements = read_measurements([
            "2024-01-01 80",
            "2024-01-08 79",
            "2024-01-22 77",
            "2024-01-29 76",
            "2024-02-05 150",
        ])
        self.assertEqual(robust_weekly_trend(measurements), -1)
        same_day = read_measurements(["2024-01-01 78", "2024-01-01T12:00:00 82", "2024-01-08 79"])
        self.assertEqual(robust_weekly_trend(same_day), -1)
        self.assertIsNone(robust_weekly_trend([]))
        self.assertIsNone(robust_weekly_trend(same_day[:2]))
        report = format_report(measurements, robust=True)
        self.assertIn("Overall Theil-Sen trend (daily averages): -1.000 kg/week", report)
        self.assertNotIn("Theil-Sen", format_report(measurements))

    def test_recent_windows_include_exact_calendar_boundaries(self):
        measurements = read_measurements(["2023-12-31 90", "2024-01-01 80", "2024-01-02 79", "2024-01-31 75"])
        lines = trend_comparison(measurements, robust=True)
        self.assertTrue(any(line.startswith("30 days | 2 |") for line in lines))
        self.assertTrue(any(line.startswith("90 days | 4 |") for line in lines))
        self.assertTrue(any(line.startswith("365 days | 4 |") for line in lines))
        single = trend_comparison(read_measurements(["2024-01-01 80"]), robust=True)
        self.assertIn("30 days | 1 | unavailable | unavailable", single)

    def test_target_distance_matches_summary_basis(self):
        measurements = read_measurements(["2024-01-01 80", "2024-01-02 76", "2024-01-02T12:00:00 78"])
        self.assertIn(
            "Distance from target: 3.00 kg (above target; summary basis)", format_report(measurements, target=75)
        )
        self.assertIn(
            "Distance from target: 2.00 kg (above target; summary basis)",
            format_report(measurements, daily=True, target=75),
        )
        self.assertIn(
            "Distance from target: 0.00 kg (at target; summary basis)", format_report(measurements, target=78)
        )
        self.assertIn(
            "Distance from target: 2.00 kg (below target; summary basis)", format_report(measurements, target=80)
        )

    def test_chart_controls_zoom_monthly_values_and_target_bounds(self):
        measurements = read_measurements(["2024-01-01 80", "2024-01-01T12:00:00 84", "2024-01-20 78", "2024-02-01 76"])
        ns = {"svg": "http://www.w3.org/2000/svg"}
        root = ET.fromstring(format_chart(measurements, windows=(3, 14, 60), monthly=True, target=60))
        self.assertEqual(
            [item.attrib["data-window"] for item in root.findall(".//svg:polyline", ns)], ["3", "14", "60"]
        )
        months = root.findall('.//svg:circle[@r="5"]', ns)
        self.assertEqual([item.attrib["data-month"] for item in months], ["2024-01", "2024-02"])
        self.assertIn("80.00 kg (2 measured days)", months[0].find("svg:title", ns).text)
        target = root.find('.//svg:line[@data-target="60"]', ns)
        self.assertIsNotNone(target)
        self.assertGreater(float(target.attrib["y1"]), 70)
        self.assertLess(float(target.attrib["y1"]), 450)
        zoom = ET.fromstring(format_chart(measurements, chart_days=13, monthly=True))
        self.assertEqual(len(zoom.findall('.//svg:circle[@r="3"]', ns)), 2)
        self.assertEqual(len(root.findall('.//svg:circle[@r="3"]', ns)), 4)
        with self.assertRaisesRegex(ValueError, "positive"):
            format_chart(measurements, chart_days=0)
        for windows in [(), (0,), (7, 7)]:
            with self.subTest(windows=windows), self.assertRaises(ValueError):
                format_report(measurements, windows=windows)
        for target in [0, -1, float("nan"), float("inf")]:
            with self.subTest(target=target), self.assertRaises(ValueError):
                format_chart(measurements, target=target)

    def test_html_is_self_contained_escaped_and_has_unique_svg_ids(self):
        measurements = read_measurements(["2024-01-01 80", "2024-04-01 78"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.html"
            write_html(measurements, "<script>unsafe</script> & text", path, windows=(14,), target=75, recent_days=30)
            html = path.read_text(encoding="utf-8")
            self.assertIn("&lt;script&gt;unsafe&lt;/script&gt; &amp; text", html)
            self.assertNotIn("<script>", html)
            self.assertNotIn("src=", html)
            self.assertNotIn('href="http', html)
            self.assertIn('href="#history"', html)
            self.assertIn("Latest 30 days", html)
            svgs = []
            remaining = html
            while "<svg " in remaining:
                start = remaining.index("<svg ")
                end = remaining.index("</svg>", start) + len("</svg>")
                svgs.append(ET.fromstring(remaining[start:end]))
                remaining = remaining[end:]
            self.assertEqual(len(svgs), 2)
            ids = [item.attrib["id"] for svg in svgs for item in svg.iter() if "id" in item.attrib]
            self.assertEqual(len(ids), len(set(ids)))
            ns = {"svg": "http://www.w3.org/2000/svg"}
            self.assertEqual([len(svg.findall('.//svg:circle[@r="3"]', ns)) for svg in svgs], [2, 1])

    def test_cli_new_features_and_validation(self):
        script = Path(__file__).with_name("zweight.py")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "weights.txt"
            source.write_text("2024-01-01 80\n2024-01-08 79\n2024-04-01 78\n", encoding="utf-8")
            chart, html = root / "chart.svg", root / "report.html"

            def run(*options):
                return subprocess.run(
                    [sys.executable, str(script), str(source), *options], capture_output=True, text=True, check=False
                )

            result = run(
                "--html",
                str(html),
                "--chart",
                str(chart),
                "--windows",
                "3",
                "14",
                "--chart-days",
                "30",
                "--monthly-overlay",
                "--target",
                "75",
                "--robust",
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("Latest 14-day rolling average", result.stdout)
            self.assertNotIn("Latest 7-day rolling average", result.stdout)
            self.assertIn("Theil-Sen", result.stdout)
            self.assertIn("Data-quality warnings", html.read_text(encoding="utf-8"))
            self.assertIn("Target: 75.00 kg", chart.read_text(encoding="utf-8"))
            self.assertIn("HTML report written to", result.stdout)
            for options in [
                ("--windows", "0"),
                ("--windows", "7", "7"),
                ("--windows", "bad"),
                ("--chart-days", "0"),
                ("--target", "nan"),
                ("--target", "-1"),
                ("--target", "bad"),
                ("--html", str(source)),
                ("--chart", str(chart), "--html", str(chart)),
                ("--html", str(root / "missing" / "report.html")),
            ]:
                with self.subTest(options=options):
                    result = run(*options)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertEqual(result.stdout, "")
                    self.assertIn("error:", result.stderr)
                    self.assertNotIn("Traceback", result.stderr)
            self.assertTrue(source.read_text(encoding="utf-8").startswith("2024-01-01 80"))

    def test_outputs_protect_existing_aliases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "input"
            source.write_text("data", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must not overwrite"):
                validate_outputs([source], [source])
            with self.assertRaisesRegex(ValueError, "another output"):
                validate_outputs([root / "report", root / "report"], [source])
            validate_outputs([root / "chart", root / "html"], [source])

    def test_large_windows_and_earliest_valid_dates(self):
        measurements = read_measurements(["0001-01-01 80", "0001-01-08 78"])
        self.assertEqual([item.weight for item in rolling_averages(measurements, 10**20)], [80, 79])
        report = format_report(measurements, windows=(10**20,), robust=True)
        self.assertIn("Last 30 days: 2 measurements, mean 79.00 kg", report)
        self.assertIn("30 days | 2 | -2.000 | -2.000", report)
        self.assertIn('data-window="100000000000000000000"', format_chart(measurements, windows=(10**20,)))


if __name__ == "__main__":
    unittest.main()
