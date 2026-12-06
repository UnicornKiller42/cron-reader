# Cron reader

A one-page tool that turns a five-field cron schedule into plain English and lists the next five times it runs, in your own timezone.

Use it at <https://unicornkiller42.github.io/cron-reader/>.

## Use the page

Below the next five runs, a heat strip shows the next seven days hour by hour. Darker squares are busier hours, and hovering a square tells you how many runs fall in it.

The schedule box starts as `*/15 9-17 * * 1-5`. Change it, or click an example. The address updates as you type, so you can bookmark or share a schedule, and Copy link copies that address. Opening a link with a schedule in the hash loads it. The five fields are:

```text
minute  hour  day-of-month  month  day-of-week
```

You can type `*`, numbers (`9`), ranges (`9-17`), lists (`1,15`), steps (`*/15`), and month or weekday names (`JAN`, `MON`).

If both the day of the month and the day of the week are filled in, the schedule runs when either one matches. That is the usual cron rule.

The schedule logic lives in `cron_reader.py`. The page runs that file in the browser with [Pyodide](https://pyodide.org/), loaded from the Pyodide CDN. Nothing you type is sent anywhere.

To try the page on your machine, from this folder:

```bash
python3 -m http.server
```

Then open the address it prints. Opening `index.html` as a file will not work, because the page has to fetch `cron_reader.py`.

## Tests

```bash
python -m unittest test_cron_reader.py
```

If pytest is installed, `python -m pytest` runs the same tests.
