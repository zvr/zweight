# zweight

A small, dependency-free Python script for summarizing weight measurements.
Requires Python 3.10 or newer.

## Usage

```console
python zweight.py sample-data
python zweight.py my-weights.txt --unit lb
```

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
(in weight units and percent).

Overall and recent trends are least-squares linear slopes in weight units per
week, using actual elapsed time so irregular measurement intervals are handled.
Positive slopes indicate increasing weight; negative slopes indicate decreasing
weight. The recent summary includes measurements within 30 days of the latest
measurement, including the boundary, not 30 days from today. A trend is unavailable
if there are no measurements at distinct times.

Each measurement contributes equally, including multiple measurements on the
same day; averages are not time-weighted. All weights must use the same unit.
`--unit` changes only the displayed label (default: `kg`), not the values.
These are descriptive statistics, not medical advice or predictions.

## Tests

```console
python -m unittest -v
```
