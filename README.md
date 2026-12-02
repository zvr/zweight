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

## Tests

```console
python -m unittest -v
```
