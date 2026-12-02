#!/usr/bin/env python3

# Copyright (C) 2025 Alexios Zavras
# SPDX-License-Identifier: GPL-3.0-or-later

import io
import math
import re
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from zweight import (
    ROBUST_PAIR_LIMIT,
    Measurement,
    chart_series,
    filter_measurements,
    finite_result,
    format_chart,
    format_report,
    input_files,
    main,
    read_input_files,
    read_measurements,
    robust_method,
    robust_weekly_trend,
    seasonal_comparison,
    trend_comparison,
    trend_standard_error,
    validate_outputs,
    write_chart,
    write_html,
)


class HtmlInspection(HTMLParser):
    def __init__(self):
        super().__init__()
        self.elements = []

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))


class ImprovementTests(unittest.TestCase):
    def test_zoom_preserves_exact_rolling_values_and_includes_them_in_bounds(self):
        measurements = read_measurements(["2024-01-01 100", "2024-01-07 80", "2024-01-08 70"])
        ns = {"svg": "http://www.w3.org/2000/svg"}
        full = ET.fromstring(format_chart(measurements, windows=(7, 30)))
        zoom = ET.fromstring(format_chart(measurements, windows=(7, 30), chart_days=2))
        full_values = {
            (item.attrib["data-date"], item.attrib["data-window"]): item.attrib["data-average"]
            for item in full.findall('.//svg:circle[@r="2"]', ns)
        }
        points = zoom.findall('.//svg:circle[@r="2"]', ns)
        self.assertEqual(len(points), 4)
        for item in points:
            key = (item.attrib["data-date"], item.attrib["data-window"])
            self.assertEqual(item.attrib["data-average"], full_values[key])
            self.assertGreaterEqual(float(item.attrib["cy"]), 70)
            self.assertLessEqual(float(item.attrib["cy"]), 450)
        self.assertEqual(full_values["2024-01-07", "7"], "90.0")
        self.assertEqual(full_values["2024-01-08", "7"], "75.0")
        self.assertEqual(full_values["2024-01-08", "30"], str(250 / 3))
        filtered = filter_measurements(measurements, since=date(2024, 1, 7))
        self.assertEqual(chart_series(filtered, (30,), filtered[0].timestamp)[30][0].weight, 80)

    def test_html_recent_view_uses_history_smoothing(self):
        measurements = read_measurements(["2024-01-01 100", "2024-01-07 80", "2024-01-08 70"])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "report.html"
            write_html(measurements, format_report(measurements), path, recent_days=2)
            html = path.read_text(encoding="utf-8")
            document = HtmlInspection()
            document.feed(html)
            ns = {"svg": "http://www.w3.org/2000/svg"}
            charts = [ET.fromstring(svg) for svg in re.findall(r"<svg .*?</svg>", html, re.DOTALL)]
            self.assertEqual(len(charts), 2)
            for chart in charts:
                point = chart.find('.//svg:circle[@data-date="2024-01-07"][@data-window="7"]', ns)
                self.assertEqual(point.attrib["data-average"], "90.0")
            tags = [tag for tag, _ in document.elements]
            self.assertIn("table", tags)
            self.assertIn("thead", tags)
            self.assertIn("th", tags)
            self.assertNotIn("pre", tags)
            ids = [attrs["id"] for _, attrs in document.elements if "id" in attrs]
            self.assertEqual(len(ids), len(set(ids)))
            for tag, attrs in document.elements:
                if tag == "a":
                    self.assertTrue(attrs["href"].startswith("#"))
                    self.assertIn(attrs["href"][1:], ids)
            self.assertIn("@media print", html)
            self.assertIn("table-header-group", html)

    def test_standard_error_matches_independent_calculation(self):
        measurements = read_measurements(["2024-01-01 80", "2024-01-08 82", "2024-01-15 81"])
        self.assertAlmostEqual(trend_standard_error(measurements), math.sqrt(0.75))
        perfect = read_measurements(["2024-01-01 80", "2024-01-08 79", "2024-01-15 78"])
        self.assertEqual(trend_standard_error(perfect), 0)
        self.assertIsNone(trend_standard_error(perfect[:2]))
        self.assertIsNone(trend_standard_error([]))
        duplicate_times = read_measurements(["2024-01-01 80"] * 3)
        self.assertIsNone(trend_standard_error(duplicate_times))

    def test_support_thresholds_actual_span_and_sparse_windows(self):
        measurements = read_measurements([
            f"2024-01-{day:02d} {80 - index}" for index, day in enumerate((1, 4, 8, 12, 15))
        ])
        supported = trend_comparison(measurements)
        self.assertIn("30 days | 5 | 14 | +0.062 | descriptive only", supported)
        limited = trend_comparison(measurements[1:])
        self.assertTrue(any("30 days | 4 | 11 |" in line and "limited:" in line for line in limited))
        short = read_measurements([f"2024-01-{day:02d} 80" for day in range(1, 6)])
        self.assertTrue(any("30 days | 5 | 4 |" in line and "limited:" in line for line in trend_comparison(short)))
        single = trend_comparison(measurements[:1], robust=True)
        self.assertTrue(any("30 days | 1 | 0 | unavailable | limited:" in line for line in single))

    def test_robust_sampling_is_bounded_reproducible_and_labelled(self):
        origin = datetime(2020, 1, 1, tzinfo=UTC)
        measurements = [Measurement(origin + timedelta(days=index), 100 + index / 4) for index in range(2000)]
        with patch("zweight.finite_result", wraps=finite_result) as checked:
            slope = robust_weekly_trend(measurements)
            self.assertEqual(checked.call_count, ROBUST_PAIR_LIMIT)
        self.assertEqual(slope, 1.75)
        self.assertEqual(robust_weekly_trend(measurements), slope)
        self.assertIn("sampled approximation", robust_method(2000))
        self.assertEqual(robust_method(200), "exact: 19900 pairs")
        self.assertIn("sampled approximation", "\n".join(trend_comparison(measurements, robust=True)))
        with patch("zweight.finite_result", wraps=finite_result) as checked:
            self.assertEqual(robust_weekly_trend(measurements[:200]), 1.75)
            self.assertEqual(checked.call_count, 19900)

    def test_sampled_slope_agrees_with_exact_noisy_reference(self):
        origin = datetime(2020, 1, 1, tzinfo=UTC)
        measurements = [
            Measurement(origin + timedelta(days=index), 80 + index * 0.02 + (index % 3 - 1) * 0.2)
            for index in range(300)
        ]
        sampled = robust_weekly_trend(measurements)
        with patch("zweight.ROBUST_PAIR_LIMIT", 100_000):
            exact = robust_weekly_trend(measurements)
        self.assertAlmostEqual(sampled, exact, delta=0.001)

    def test_seasonal_daily_weighting_leap_years_and_missing_predecessors(self):
        measurements = read_measurements([
            "2023-02-01 80",
            "2023-02-01T12:00:00 84",
            "2023-02-28 78",
            "2024-02-01 76",
            "2024-02-29 74",
            "2026-02-01 73",
        ])
        lines = seasonal_comparison(measurements)
        self.assertIn("2023 | 2 | 365 | 0.5% | 1 | 80.00 | unavailable", lines)
        self.assertIn("2024 | 2 | 366 | 0.5% | 1 | 75.00 | -5.00", lines)
        self.assertIn("2023-02 | 2 | 28 | 7.1% | 80.00 | unavailable", lines)
        self.assertIn("2024-02 | 2 | 29 | 6.9% | 75.00 | -5.00", lines)
        self.assertIn("2026-02 | 1 | 28 | 3.6% | 73.00 | unavailable", lines)
        filtered = filter_measurements(measurements, since=date(2024, 2, 29), until=date(2024, 2, 29))
        self.assertIn("2024-02 | 1 | 29 | 3.4% | 74.00 | unavailable", seasonal_comparison(filtered))
        self.assertIn("Same-month comparison", format_report(measurements))

    def test_hardlink_inputs_are_read_once_and_outputs_cannot_alias_inputs(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source, alias = root / "input.txt", root / "alias.txt"
            source.write_text("2024-01-01 80\n", encoding="utf-8")
            alias.hardlink_to(source)
            files = input_files([source, alias, root])
            self.assertEqual(len(files), 1)
            self.assertEqual(len(read_input_files(files)), 1)
            with self.assertRaisesRegex(ValueError, "must not overwrite"):
                validate_outputs([alias], [source])
            with self.assertRaisesRegex(ValueError, "another output"):
                validate_outputs([source, alias], [])

    def test_permission_and_output_failures_are_explicit_without_success(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.txt"
            source.write_text("2024-01-01 80\n", encoding="utf-8")
            output = Path(directory) / "report.html"
            output.write_text("existing report", encoding="utf-8")
            for method, options, filename in [
                ("open", [], source),
                ("write_text", ["--html", str(output)], output),
                ("write_text", ["--chart", str(output)], output),
            ]:
                with self.subTest(method=method, options=options):
                    stdout, stderr = io.StringIO(), io.StringIO()
                    error = PermissionError(13, "Permission denied", str(filename))
                    with (
                        patch("sys.argv", ["zweight.py", str(source), *options]),
                        patch.object(Path, method, side_effect=error),
                        redirect_stdout(stdout),
                        redirect_stderr(stderr),
                        self.assertRaises(SystemExit) as raised,
                    ):
                        main()
                    self.assertEqual(raised.exception.code, 2)
                    self.assertEqual(stdout.getvalue(), "")
                    self.assertIn(repr(str(filename)), stderr.getvalue())
                    self.assertIn("Permission denied", stderr.getvalue())
            self.assertEqual(output.read_text(encoding="utf-8"), "existing report")
            self.assertEqual(source.read_text(encoding="utf-8"), "2024-01-01 80\n")

    def test_extreme_values_fail_cleanly_or_produce_finite_charts(self):
        huge_constant = read_measurements(["2024-01-01 1e308", "2024-01-08 1e308"])
        chart = format_chart(huge_constant)
        self.assertNotIn("nan", chart.lower())
        self.assertNotIn("inf", chart.lower())
        ET.fromstring(chart)
        tiny = read_measurements(["2024-01-01 5e-324", "2024-01-08 5e-324"])
        self.assertIn("Overall change: +0.00 kg (+0.00%)", format_report(tiny))
        with self.assertRaisesRegex(ValueError, "numeric range"):
            format_report(read_measurements(["2024-01-01 5e-324", "2024-01-08 1e308"]))
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "chart.svg"
            output.write_text("existing", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "numeric range"):
                write_chart(read_measurements(["2024-01-01 1.7976931348623157e308"]), output)
            self.assertEqual(output.read_text(encoding="utf-8"), "existing")

    def test_numeric_cli_error_has_no_traceback_or_success_output(self):
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "input.txt"
            source.write_text("2024-01-01 5e-324\n2024-01-08 1e308\n", encoding="utf-8")
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                patch("sys.argv", ["zweight.py", str(source)]),
                redirect_stdout(stdout),
                redirect_stderr(stderr),
                self.assertRaises(SystemExit),
            ):
                main()
            self.assertEqual(stdout.getvalue(), "")
            self.assertIn("numeric range", stderr.getvalue())
            self.assertNotIn("Traceback", stderr.getvalue())


if __name__ == "__main__":
    unittest.main()
