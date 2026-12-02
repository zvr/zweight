# zweight

A small, dependency-free Python script for summarizing weight measurements in kg.
Requires Python 3.12 or newer.

## Usage

```console
python zweight.py sample-data
python zweight.py weights-2023.txt weights-2024.txt
python zweight.py measurements extra-readings.txt --daily --chart weight.svg
python zweight.py sample-data --since 2020-01-01 --until 2020-12-31 --daily --chart weight.svg
```

Supply one or more files or directories. A directory includes all its immediate
regular files, regardless of extension, in filename order; subdirectories are not
searched. Keep directories dedicated to weight data, with charts stored outside
them. Repeated paths (including files also supplied through a directory) are read
only once. Measurements from all inputs are merged and sorted before filtering,
aggregation, comparisons, and charting; repeated readings in different files are
retained. All files must use consistent timezone conventions. Empty directories,
empty files, unreadable files, and malformed input produce errors rather than
being silently skipped. Data errors identify the file and, for invalid records,
the line number. Chart output cannot overwrite any input file.

Open the generated SVG in a browser to see individual readings and 7- and 30-day
rolling average lines. `--chart` is optional; no plotting packages are needed.
The chart always shows individual readings, even when `--daily` is selected.
Lines connect observed days, not inferred measurements on missing days.

`--since` and `--until` accept dates in `YYYY-MM-DD` format and include the entire
boundary days. Either may be omitted. All reports and charts use only the selected
readings; rolling windows do not include readings before `--since`. Dates are UTC
for timezone-aware input. Empty or reversed ranges produce an error.

Input is UTF-8 text with one ISO 8601 timestamp and one positive, finite weight
per line, separated by spaces or tabs (no header):

```text
2024-01-01T08:00:00 80.0
2024-01-08T08:00:00 79.5
2024-01-22T08:00:00 78.8
```

Dates without a time are also accepted. Blank lines and lines starting with `#`
are ignored. Measurements are sorted chronologically. Either use timezone-free
timestamps throughout or include a timezone offset on every timestamp;
offset-aware timestamps are normalized to UTC. Invalid records produce an
error with the line number rather than being silently skipped.

## Output

The report includes the measurement count, time span, first and latest weights,
minimum, maximum, mean, median, population standard deviation, and total change
(in kg and percent).

Overall and recent trends are least-squares linear slopes in kg per
week, using actual elapsed time so irregular measurement intervals are handled.
Positive slopes indicate increasing weight; negative slopes indicate decreasing
weight. The recent summary includes measurements within 30 days of the latest
measurement, including the boundary, not 30 days from today. A trend is unavailable
if there are no measurements at distinct times.

By default, each reading contributes equally to the original summary statistics.
With `--daily`, readings on each date are averaged first and the summary gives
each measured day equal weight, with timestamps represented at midnight.

Rolling averages always use daily means, giving each observed day equal weight.
The latest 7- and 30-day rolling averages appear in the report. An N-day window
includes its endpoint date and the preceding N-1 dates. Missing days are neither
filled nor counted; early windows may contain fewer than N measured days.

A monthly table shows reading count, measured-day count, daily-weighted mean,
and change from the previous calendar month's mean. The last row compares the
latest recorded month with its predecessor, rather than using today's date.
Missing predecessor months show an unavailable change. Partial months and
filtered months use only available readings, so comparisons may cover different
numbers of days; counts are included to make this visible.

All input and output weights are in kg; there is no unit option or conversion.
These are descriptive statistics, not medical advice or predictions.

## Diagnostics and recent trends

The report includes measured-day coverage over the inclusive first-to-last recorded
date span, the median interval between readings, and the longest interval. Monthly
measured-day counts are in the comparison table. Intervals include repeated readings
at the same timestamp (zero days); coverage is not a measure of health or adherence.

Data-quality warnings flag exact duplicate copies, repeated timestamps, gaps greater
than 30 days between measured dates, and changes of at least 2 kg between consecutive
daily averages no more than 7 days apart. These fixed screening rules are not medical
thresholds. Nothing is removed or corrected automatically. Diagnostics use only the
selected data, so filtering can change what is detected.

A recent-trend table compares daily-weighted linear slopes for the latest 30, 90,
and 365 calendar days, including the endpoint and preceding N-1 dates. Counts show
how much data each window contains. This differs from the original elapsed-time
30-day summary, whose exact boundary remains inclusive for compatibility.

Add `--robust` for Theil-Sen slopes alongside linear regression, plus an overall
robust slope. It takes the median of all pairwise slopes between measured daily
means, making it less sensitive to isolated spikes. Fewer than two measured days
produce an unavailable trend. Up to 20,000 pairs are computed exactly; larger
histories use 20,000 uniform pair draws with replacement and a fixed seed (0).
Every robust result is labelled exact or sampled approximation, including its
pair count. Sampling bounds pair-computation memory and work, but adds estimation
error and is not identical to exact Theil-Sen. No trend is a reliable forecast.

The support table gives each recent trend's actual recorded span and measured-day
count. Fewer than 5 measured days or a span under 14 days triggers a limited-support
warning; these are screening rules, not guarantees of statistical adequacy. OLS
slope standard errors require at least 3 measured days and assume a linear model
with independent, equal-variance errors. Weight readings can be autocorrelated,
so these model-based errors may understate uncertainty. They are neither confidence
intervals nor forecast bounds. A perfect fitted line can have zero model error
without implying certainty about future weight.

Yearly and same-month-across-years tables compare daily-weighted averages with
measured-day counts, observed months, and full calendar-period coverage, including
leap years. Changes compare only the immediately preceding year, not the last
available year. Partial, sparse, and filtered periods may cover different dates;
these summaries do not establish a seasonal effect.

## Chart controls, goals, and HTML

```console
python zweight.py sample-data --windows 7 30 90 --monthly-overlay --target 105 --robust --html report.html
python zweight.py sample-data --chart recent.svg --chart-days 90 --windows 14 60
```

- `--windows`: distinct positive rolling-window lengths, default `7 30`. Changes
  rolling averages in the report and charts, not the fixed recent-trend windows.
  Place inputs before this variable-length option, or separate them using `--`.
- `--monthly-overlay`: add monthly daily-weighted mean points at the first measured
  date in each month, with mean and measured-day count tooltips.
- `--chart-days N`: show only the latest N calendar days in SVG; also choose the
  HTML recent-view length (default 90). The text report and HTML history chart
  still cover the entire selected input. Rolling averages are calculated from the
  entire selected history before cropping, so the same date has the same smoothed
  value in both views. `--since` still excludes earlier readings from calculations.
  Monthly overlays use visible readings and can therefore describe partial months.
- `--target KG`: show distance above, below, or at the target using the summary's
  latest weight (`--daily` uses the latest daily average), and draw a target line.
  Targets must be finite and positive. No completion date is predicted.
- `--html FILE`: produce an offline, self-contained browser report with history
  and recent charts, statistics, monthly comparisons, and diagnostics. It needs
  no scripts, network access, or external assets. It includes semantic tables,
  internal section navigation, responsive scrolling, and print styles with repeated
  table headers. Keep output outside input directories; neither SVG nor HTML can
  overwrite an input or each other.

Repeated paths, symbolic links, and hard links to the same input are read once.
Unreadable inputs and output-write failures are explicit errors, with no success
report printed. Values whose calculations exceed floating-point range also produce
an explicit numeric-range error instead of infinite or invalid chart output.

## Tests and automated checks

```console
python -m unittest -v
python -m ruff check .
python -m ruff format --check .
```

Ruff is a development-only tool; the script has no runtime dependencies. Linting
selects `ALL` with the original exclusions for framework-specific, annotation,
docstring, and trailing-comma rules. Narrow, documented exceptions retain unittest
assertions, subprocesses that run our CLI, XML parsing of generated test output,
CLI printing, and the existing keyword-based chart writer APIs. Other strict
checks remain enabled, including complexity and exception handling.
GitHub Actions runs tests on Windows and Linux with Python 3.12 and 3.15, plus
lint and formatting checks. The workflow installs a pinned Ruff version for
reproducible checks.
