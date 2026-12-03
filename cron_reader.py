"""Read a five-field cron schedule: plain English and upcoming run times.

Run times are wall-clock times in the timezone of the ``start`` value. The page
passes the browser's local clock, so the results stay in that timezone.
"""

import json
from dataclasses import dataclass
from datetime import datetime, timedelta

MONTHS = {
    "JAN": 1,
    "FEB": 2,
    "MAR": 3,
    "APR": 4,
    "MAY": 5,
    "JUN": 6,
    "JUL": 7,
    "AUG": 8,
    "SEP": 9,
    "OCT": 10,
    "NOV": 11,
    "DEC": 12,
}
WEEKDAYS = {
    "SUN": 0,
    "MON": 1,
    "TUE": 2,
    "WED": 3,
    "THU": 4,
    "FRI": 5,
    "SAT": 6,
}
MONTH_NAMES = (
    "",
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)
# Index 7 is Sunday, the same day as index 0.
DOW_NAMES = (
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)
FIELD_SPEC = (
    ("minute", 0, 59, 59, {}),
    ("hour", 0, 23, 23, {}),
    ("day-of-month", 1, 31, 31, {}),
    ("month", 1, 12, 12, MONTHS),
    ("day-of-week", 0, 7, 6, WEEKDAYS),
)
EMPTY = "Enter a schedule, for example */15 9-17 * * 1-5."
NEVER = "This schedule does not run in the next 8 years. Check the day and month."


class CronError(Exception):
    """A schedule that cannot be read, with a message safe to show on the page."""


@dataclass(frozen=True)
class Atom:
    kind: str
    start: int
    end: int
    step: int


@dataclass(frozen=True)
class Field:
    label: str
    raw: str
    atoms: tuple
    values: frozenset


@dataclass(frozen=True)
class Schedule:
    minute: Field
    hour: Field
    dom: Field
    month: Field
    dow: Field


def describe(expression):
    """Return a plain-English description of a five-field cron expression."""
    schedule = parse(expression)
    time = _time_phrase(schedule.minute, schedule.hour)
    day = _day_phrase(schedule.dom, schedule.dow, schedule.month)
    if not day:
        if time.startswith("At "):
            return "Every day at " + time[3:]
        return time
    if day.startswith("on ") or day.startswith("every "):
        return f"{time} {day}"
    return f"{time}, {day}"


def next_runs(expression, start, count=5):
    """Return the next ``count`` run times at or after ``start``.

    A run on the exact minute of ``start`` is included when seconds and
    microseconds are zero. Later in that minute, the search starts at the
    next minute.
    """
    schedule = parse(expression)
    total = int(count)
    if total < 1:
        return []
    if not isinstance(start, datetime):
        raise CronError("The current time could not be read.")
    cursor = _first_candidate(start)
    guard = cursor + timedelta(days=366 * 8)
    found = []
    while len(found) < total:
        match = _next_match(schedule, cursor, guard)
        if match is None:
            raise CronError(NEVER)
        found.append(match)
        cursor = match + timedelta(minutes=1)
    return found


def read_schedule(expression, year, month, day, hour, minute, second, count=5):
    """Return a JSON string the page can show without further schedule logic."""
    try:
        description = describe(expression)
        start = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
        runs = next_runs(expression, start, int(count))
    except CronError as exc:
        return json.dumps({"ok": False, "error": str(exc)})
    except (TypeError, ValueError):
        return json.dumps({"ok": False, "error": "The current time could not be read."})
    return json.dumps(
        {
            "ok": True,
            "description": description,
            "runs": [_format_run(run) for run in runs],
        }
    )


def week_heat(expression, start, days=7):
    """Count runs per hour for ``days`` calendar days, starting with the day of ``start``.

    Each day lists 24 hourly run counts and a 0 to 4 level for shading. Hours
    that have already passed on the first day count nothing, and the current
    hour only counts runs from ``start`` onward.
    """
    schedule = parse(expression)
    if not isinstance(start, datetime):
        raise CronError("The current time could not be read.")
    begin = _first_candidate(start)
    first_day = begin.replace(hour=0, minute=0)
    minutes = sorted(schedule.minute.values)
    rows = []
    biggest = 0
    total = 0
    for offset in range(int(days)):
        day = first_day + timedelta(days=offset)
        counts = [0] * 24
        if day.month in schedule.month.values and _day_matches(schedule, day):
            for hour in schedule.hour.values:
                counts[hour] = sum(
                    1 for minute in minutes if day.replace(hour=hour, minute=minute) >= begin
                )
        biggest = max([biggest] + counts)
        total += sum(counts)
        rows.append((day, counts))
    return {
        "days": [
            {
                "label": f"{DOW_NAMES[_cron_weekday(day)][:3]} {MONTH_NAMES[day.month][:3]} {day.day}",
                "counts": counts,
                "levels": [_heat_level(count, biggest) for count in counts],
            }
            for day, counts in rows
        ],
        "total": total,
        "busiest": biggest,
        "summary": _heat_summary(total, biggest, int(days)),
    }


def _heat_level(count, biggest):
    if count <= 0 or biggest <= 0:
        return 0
    return max(1, -(-4 * count // biggest))


def _heat_summary(total, biggest, days):
    span = "today" if days == 1 else f"in the next {days} days"
    if total == 0:
        return f"No runs {span}."
    noun = "run" if total == 1 else "runs"
    text = f"{total:,} {noun} {span}"
    if biggest > 1:
        text += f", up to {biggest:,} in a single hour"
    return text + "."


def read_week(expression, year, month, day, hour, minute, second, days=7):
    """Return a JSON string with the week heat strip for the page."""
    try:
        start = datetime(int(year), int(month), int(day), int(hour), int(minute), int(second))
        heat = week_heat(expression, start, int(days))
    except CronError as exc:
        return json.dumps({"ok": False, "error": str(exc)})
    except (TypeError, ValueError):
        return json.dumps({"ok": False, "error": "The current time could not be read."})
    heat["ok"] = True
    return json.dumps(heat)


def parse(expression):
    text = _clean(expression)
    parts = text.split()
    if len(parts) != 5:
        raise CronError(
            "Use five fields: minute, hour, day of the month, month, and day of the week. "
            f"This has {len(parts)}."
        )
    fields = []
    for part, spec in zip(parts, FIELD_SPEC):
        label, low, high, star_high, names = spec
        fields.append(_parse_field(part, label, low, high, star_high, names))
    return Schedule(*fields)


def _clean(expression):
    text = "" if expression is None else str(expression).strip()
    if not text:
        raise CronError(EMPTY)
    return text


def _parse_field(raw, label, low, high, star_high, names):
    if raw == "":
        raise CronError(f"The {label} field is empty.")
    atoms = []
    values = set()
    for piece in raw.split(","):
        if piece == "":
            raise CronError(f'The {label} field "{raw}" has an empty item in the list.')
        atom, numbers = _parse_atom(piece, label, low, high, star_high, names, raw)
        atoms.append(atom)
        values.update(numbers)
    if label == "day-of-week" and 7 in values:
        values.add(0)
        values.discard(7)
    return Field(label, raw, tuple(atoms), frozenset(values))


def _parse_atom(piece, label, low, high, star_high, names, raw):
    step = 1
    base = piece
    if "/" in piece:
        if piece.count("/") != 1:
            raise CronError(_bad_piece(label, piece))
        base, step_text = piece.split("/", 1)
        if not step_text.isdigit():
            raise CronError(_bad_piece(label, piece))
        step = int(step_text)
        if step == 0:
            raise CronError(
                f'The {label} field "{raw}" has a step of 0. Use a step of 1 or more.'
            )
        if base == "":
            raise CronError(_bad_piece(label, piece))

    if base == "*":
        kind = "all" if piece == "*" else "step"
        start, end = low, star_high
    elif "-" in base:
        if base.count("-") != 1:
            raise CronError(_bad_piece(label, piece))
        left, right = base.split("-", 1)
        if left == "" or right == "":
            raise CronError(_bad_piece(label, piece))
        start = _resolve(left, label, low, high, names)
        end = _resolve(right, label, low, high, names)
        if start > end:
            raise CronError(_backwards(label, piece))
        kind = "range" if step == 1 else "range_step"
    else:
        start = _resolve(base, label, low, high, names)
        if step == 1:
            end = start
            kind = "value"
        else:
            end = star_high
            if start > end:
                raise CronError(_backwards(label, piece))
            kind = "range_step"

    numbers = list(range(start, end + 1, step))
    if not numbers:
        raise CronError(_bad_piece(label, piece))
    return Atom(kind, start, end, step), numbers


def _resolve(token, label, low, high, names):
    if token.isdigit():
        value = int(token)
        if value < low or value > high:
            raise CronError(f'The {label} field "{token}" is outside {low} to {high}.')
        return value
    if names:
        found = names.get(token.upper())
        if found is not None:
            return found
        if label == "month":
            raise CronError(
                f'The month field "{token}" is not a month. Use 1 to 12 or a name like JAN.'
            )
        raise CronError(
            f'The day-of-week field "{token}" is not a weekday. Use 0 to 7 or a name like MON.'
        )
    raise CronError(_bad_piece(label, token))


def _bad_piece(label, piece):
    return f'The {label} field "{piece}" is not a number, *, a range, a list, or a step.'


def _backwards(label, piece):
    if label == "day-of-week":
        hint = "Put the earlier day first."
    elif label == "month":
        hint = "Put the earlier month first."
    else:
        hint = "Put the smaller number first."
    return f'The {label} field "{piece}" is backwards. {hint}'


def _only(field):
    if len(field.atoms) == 1:
        return field.atoms[0]
    return None


def _single_value(field):
    atom = _only(field)
    if atom is not None and atom.kind == "value":
        return atom.start
    return None


def _plain_range(field):
    atom = _only(field)
    if atom is not None and atom.kind == "range":
        return atom.start, atom.end
    return None


def _star_step(field):
    atom = _only(field)
    if atom is not None and atom.kind == "step":
        return atom.step
    return None


def _value_list(field):
    if len(field.atoms) > 1 and all(atom.kind == "value" for atom in field.atoms):
        return tuple(atom.start for atom in field.atoms)
    return None


def _unique(items):
    seen = []
    for item in items:
        if item not in seen:
            seen.append(item)
    return seen


def _padded(values):
    return [f"{value:02d}" for value in sorted(values)]


def _hhmm(hour, minute):
    return f"{hour:02d}:{minute:02d}"


def human_list(items):
    values = list(items)
    if not values:
        return ""
    if len(values) == 1:
        return values[0]
    if len(values) == 2:
        return f"{values[0]} and {values[1]}"
    return ", ".join(values[:-1]) + ", and " + values[-1]


def ordinal(number):
    if 11 <= number % 100 <= 13:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(number % 10, "th")
    return f"{number}{suffix}"


def _time_phrase(minute, hour):
    minute_star = minute.raw == "*"
    hour_star = hour.raw == "*"
    minute_value = _single_value(minute)
    hour_value = _single_value(hour)
    minute_step = _star_step(minute)
    hour_step = _star_step(hour)
    hour_range = _plain_range(hour)
    minute_range = _plain_range(minute)
    minute_list = _value_list(minute)
    hour_list = _value_list(hour)
    minute_atom = _only(minute)

    if minute_star and hour_star:
        return "Every minute"

    if minute_step is not None and hour_star:
        if minute_step == 1:
            return "Every minute"
        if 60 % minute_step == 0:
            return f"Every {minute_step} minutes"
        return f"At minutes {human_list(_padded(minute.values))} past every hour"

    if minute_value == 0 and hour_star:
        return "Every hour, on the hour"
    if minute_value is not None and hour_star:
        return f"Every hour, at minute {minute_value:02d}"
    if minute_value is not None and hour_value is not None:
        return f"At {_hhmm(hour_value, minute_value)}"

    if minute_step is not None and hour_range is not None and (
        minute_step == 1 or 60 % minute_step == 0
    ):
        every = "Every minute" if minute_step == 1 else f"Every {minute_step} minutes"
        start, end = hour_range
        return f"{every}, from {_hhmm(start, 0)} to {_hhmm(end, 59)}"

    if minute_star and hour_range is not None:
        start, end = hour_range
        return f"Every minute from {_hhmm(start, 0)} to {_hhmm(end, 59)}"

    if minute_value is not None and hour_step is not None:
        divides = hour_step == 1 or 24 % hour_step == 0
        if divides and hour_step == 1 and minute_value == 0:
            return "Every hour, on the hour"
        if divides and hour_step == 1:
            return f"Every hour, at minute {minute_value:02d}"
        if divides and minute_value == 0:
            return f"Every {hour_step} hours, on the hour"
        if divides:
            return f"Every {hour_step} hours, at minute {minute_value:02d}"
        listed = human_list(_padded(hour.values))
        if minute_value == 0:
            return f"At minute 00 of hours {listed}"
        return f"At minute {minute_value:02d} of hours {listed}"

    if minute_list is not None and hour_value is not None:
        times = [_hhmm(hour_value, value) for value in _unique(minute_list)]
        return f"At {human_list(times)}"
    if minute_value is not None and hour_list is not None:
        times = [_hhmm(value, minute_value) for value in _unique(hour_list)]
        return f"At {human_list(times)}"

    if minute_range is not None and hour_star:
        start, end = minute_range
        return f"Minutes {start:02d} through {end:02d} past every hour"
    if minute_value == 0 and hour_range is not None:
        start, end = hour_range
        return f"Every hour from {_hhmm(start, 0)} to {_hhmm(end, 0)}"
    if minute_value is not None and hour_range is not None:
        start, end = hour_range
        return (
            f"At minute {minute_value:02d} past every hour from "
            f"{_hhmm(start, 0)} to {_hhmm(end, 0)}"
        )

    if minute_atom is not None and minute_atom.kind == "range_step" and hour_star:
        return (
            f"Every {minute_atom.step} minutes from "
            f"{minute_atom.start:02d} through {minute_atom.end:02d}"
        )
    if minute_star and hour_value is not None:
        return f"Every minute from {_hhmm(hour_value, 0)} to {_hhmm(hour_value, 59)}"
    return _generic_time(minute, hour)


def _generic_time(minute, hour):
    minutes = human_list(_padded(minute.values))
    hours = human_list(_padded(hour.values))
    if hour.raw == "*":
        return f"At minutes {minutes} past every hour"
    if minute.raw == "*":
        return f"Every minute of hours {hours}"
    return f"At minutes {minutes} of hours {hours}"


def _day_phrase(dom, dow, month):
    if dom.raw == "*" and dow.raw == "*":
        if month.raw == "*":
            return ""
        month_in = _month_phrase(month)
        if _star_step(month) is not None:
            return f"every day, {month_in}"
        return f"every day {month_in}"

    if dom.raw == "*" and dow.raw != "*":
        core = _dow_clause(dow)
        if month.raw == "*":
            return core
        return f"{core} {_month_phrase(month)}"

    if dom.raw != "*" and dow.raw == "*":
        bit = _dom_bit(dom)
        if month.raw == "*":
            return f"on {bit} of every month"
        single = _single_value(month)
        if single is not None:
            return f"on {bit} of {MONTH_NAMES[single]}"
        return f"on {bit} of the month {_month_phrase(month)}"

    bit = _dom_bit(dom)
    right = _dow_clause(dow)
    if month.raw == "*":
        return f"on {bit} of the month, or {right}"
    single = _single_value(month)
    if single is not None:
        name = MONTH_NAMES[single]
        return f"on {bit} of {name}, or {right} in {name}"
    return f"on {bit} of the month, or {right}, {_month_phrase(month)}"


def _dow_clause(field):
    bit = _dow_bit(field)
    if _plain_range(field) is None:
        return f"on {bit}"
    return bit


def _dow_bit(field):
    single = _single_value(field)
    if single is not None:
        return DOW_NAMES[single]
    span = _plain_range(field)
    if span is not None:
        return f"{DOW_NAMES[span[0]]} to {DOW_NAMES[span[1]]}"
    listed = _value_list(field)
    if listed is not None:
        names = [DOW_NAMES[number] for number in _dow_numbers(listed)]
        return human_list(names)
    return human_list(DOW_NAMES[number] for number in sorted(field.values))


def _dow_numbers(items):
    seen = []
    for item in items:
        number = 0 if item == 7 else item
        if number not in seen:
            seen.append(number)
    return seen


def _dom_bit(field):
    single = _single_value(field)
    if single is not None:
        return f"the {ordinal(single)}"
    span = _plain_range(field)
    if span is not None:
        return f"the {ordinal(span[0])} through the {ordinal(span[1])}"
    listed = _value_list(field)
    if listed is not None:
        return "the " + human_list(ordinal(number) for number in _unique(listed))
    step = _star_step(field)
    if step == 1:
        return "every day"
    if step is not None:
        return f"every {step} days starting on the 1st"
    return human_list(f"the {ordinal(number)}" for number in sorted(field.values))


def _month_phrase(field):
    if field.raw == "*":
        return ""
    single = _single_value(field)
    if single is not None:
        return f"in {MONTH_NAMES[single]}"
    span = _plain_range(field)
    if span is not None:
        return f"from {MONTH_NAMES[span[0]]} to {MONTH_NAMES[span[1]]}"
    listed = _value_list(field)
    if listed is not None:
        names = [MONTH_NAMES[number] for number in _unique(listed)]
        return "in " + human_list(names)
    step = _star_step(field)
    if step is not None:
        return f"every {step} months, starting in January"
    names = [MONTH_NAMES[number] for number in sorted(field.values)]
    return "in " + human_list(names)


def _cron_weekday(moment):
    return (moment.weekday() + 1) % 7


def _day_matches(schedule, moment):
    dom_ok = moment.day in schedule.dom.values
    dow_ok = _cron_weekday(moment) in schedule.dow.values
    dom_open = schedule.dom.raw == "*"
    dow_open = schedule.dow.raw == "*"
    if dom_open and dow_open:
        return True
    if dom_open:
        return dow_ok
    if dow_open:
        return dom_ok
    # When both day fields are restricted, cron runs if either one matches.
    return dom_ok or dow_ok


def _first_candidate(start):
    if start.tzinfo is not None:
        start = start.replace(tzinfo=None)
    candidate = start.replace(second=0, microsecond=0)
    if start.second or start.microsecond:
        return candidate + timedelta(minutes=1)
    return candidate


def _advance_day(moment):
    return moment.replace(hour=0, minute=0) + timedelta(days=1)


def _first_of_later_month(moment, months):
    year = moment.year
    month = moment.month
    for _ in range(14 * 12):
        month += 1
        if month > 12:
            month = 1
            year += 1
        if month in months:
            return datetime(year, month, 1)
    return datetime(year + 1, 1, 1)


def _next_match(schedule, cursor, guard):
    moment = cursor
    for _ in range(100000):
        if moment > guard:
            return None
        if moment.month not in schedule.month.values:
            moment = _first_of_later_month(moment, schedule.month.values)
            continue
        if not _day_matches(schedule, moment):
            moment = _advance_day(moment)
            continue
        if moment.hour not in schedule.hour.values:
            later = [hour for hour in sorted(schedule.hour.values) if hour > moment.hour]
            if not later:
                moment = _advance_day(moment)
            else:
                moment = moment.replace(hour=later[0], minute=0)
            continue
        if moment.minute not in schedule.minute.values:
            later = [minute for minute in sorted(schedule.minute.values) if minute > moment.minute]
            if not later:
                moment = moment.replace(minute=0) + timedelta(hours=1)
            else:
                moment = moment.replace(minute=later[0])
            continue
        return moment
    return None


def _format_run(moment):
    weekday = DOW_NAMES[_cron_weekday(moment)]
    month = MONTH_NAMES[moment.month]
    return (
        f"{weekday}, {month} {moment.day}, {moment.year} "
        f"at {moment.hour:02d}:{moment.minute:02d}"
    )
