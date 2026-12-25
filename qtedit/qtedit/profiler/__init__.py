"""Komodo IDE's Code Profiler (modules/profiler): profile data from
Python's cProfile/profile (pstats files) and from the callgrind format
(Xdebug's profiler, Valgrind, pyprof2calltree and others), shown in the
Code Profiler window (window.py) as a flat list with callers, callees
and source, or as a call tree.

Profiles come from a file (Open), from Debug > Start Code Profiling
(the current script run under cProfile or Xdebug's profiler) or from a
remote DBGP connection of type "code_profiling" (Komodo's patched
Xdebug sending its profile with the profile_data command).

Komodo bugs not copied:
- pstats data was first unpickled (cPickle on a file someone sent);
  only marshal, the format pstats writes, is read;
- the callgrind parser ignored fi=/fe=/ob=/cob= lines, so a file name
  first given there (compressed as "(N) name") was unknown later; it
  read only decimal cost lines (no "+N"/"-N"/"*" relative positions, no
  hex) and assumed one position column; a cfl= stayed in force for the
  following calls of other functions;
- Xdebug 3's "Time_(10ns)" costs were read as microseconds (100 times
  too long); the time unit comes from the events: header now;
- a function's cumulative time without call costs left out its own time;
- a profile without top-level function (recursion only) or with zero
  total time failed (division by zero);
- "Called By" showed each caller's whole totals instead of its calls
  into the selected function (as the Python data does).
"""

import io
import marshal
import os
import re
import string
import zipfile

COMMAND_OPEN = "cmd_openProfiler"
COMMAND_OPEN_SAVED = "cmd_openSavedProfile"
COMMAND_PROFILE = "cmd_dbgProfile"
DESCRIPTIONS = {
    COMMAND_OPEN: "Code Profiling: Open the Profiler window",
    COMMAND_OPEN_SAVED: "Open an existing code profile data file.",
    COMMAND_PROFILE: "Code Profiling: Launch Code Profiling",
}

# Tools > Code Profiler (appended to popup_tools, after Check Spelling).
TOOLS_ANCHOR = "menu_komodospellchecker"
TOOLS_ITEM = {"type": "menuitem", "id": "menu_openProfiler", "label": "Code Profiler", "accesskey": "P",
              "command": COMMAND_OPEN, "children": []}
# Debug > Start Code Profiling, after Run Without Debugging.
DEBUG_ITEM = {"type": "menuitem", "id": "menu_dbgProfile", "label": "Start Code Profiling", "accesskey": "P",
              "command": COMMAND_PROFILE}

# The Debugger preferences' Code Profiling group (profiler-pref-overlay.xul).
REMOTE_PREF = "allow_remote_profiling"  # ko.dialogs doNotAsk name
PREFS = (f"donotask_{REMOTE_PREF}", f"donotask_action_{REMOTE_PREF}")
PREF_GROUP = {"tag": "groupbox", "attrs": {"orient": "vertical"}, "children": [
    {"tag": "caption", "attrs": {"label": "Code Profiling"}},
    {"tag": "label", "attrs": {"value": "When receiving a remote profiling request:"}},
    {"tag": "menulist", "attrs": {"id": "profilerRemoteRequests", "pref": "true", "prefattribute": "data",
                                  "prefstrings": ",".join(PREFS)},
     "children": [{"tag": "menupopup", "children": [
         {"tag": "menuitem", "attrs": {"data": "false,", "label": "Prompt for request confirmation"}},
         {"tag": "menuitem", "attrs": {"data": "true,Yes", "label": "Allow all Profiling requests"}},
         {"tag": "menuitem", "attrs": {"data": "true,No", "label": "Refuse all Profiling requests"}},
     ]}]},
]}

LANGUAGES = ("Python3", "PHP")  # what Start Code Profiling can run
MAX_REMOTE_PROFILE = 256 * 1024 * 1024  # bytes unzipped from a remote profile


class InvalidProfileData(Exception):
    pass


def nice_number(value):
    """profiler_item_wrapper.js _niceFloatingPoint, as JavaScript prints it."""
    if value > 1000:
        return str(int(value))
    text = f"{value:.2f}" if value > 50 else f"{value:.5f}"
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text if text not in ("", "-0") else "0"


def calls_text(value):
    """Num Calls: whole numbers (shares of calls through a parent are
    rounded)."""
    if isinstance(value, float):
        value = int(round(value))
    return str(value)


def total_time_text(seconds):
    """The window title's total time (loadProfilerInstance)."""
    return nice_number(seconds)


class ProfileItem:
    """koIProfilerItem: one function, or one function as called from
    another (then its numbers are those calls' share)."""

    name = ""
    path = ""
    line = 0
    num_calls = 0
    total_num_calls = 0
    own_cpu_time = 0.0
    cumulative_cpu_time = 0.0
    own_cpu_percentage = 0
    cumulative_cpu_percentage = 0
    has_children = False

    def children(self):
        return []

    def all_callers(self):
        return []

    def all_callees(self):
        return []

    @property
    def key(self):
        return (self.name, self.path, self.line)


def _percentage(part, total):
    return int(part / total * 100) if total else 0


# Python pstats --------------------------------------------------------------


class _RawStats:
    """What pstats.Stats(arg) loads through arg.create_stats()."""

    def __init__(self, stats):
        self.stats = stats

    def create_stats(self):
        pass


def _edge(value):
    """A callers entry: (nc, cc, tt, ct) from cProfile, a call count
    from the pure-Python profile module."""
    if isinstance(value, tuple):
        return value
    return (value, value, 0.0, 0.0)


class PythonProfileItem(ProfileItem):

    def __init__(self, profile, func, parent=None, for_callee=None):
        self.profile = profile
        self.func = func
        self.path, self.line, self.name = func
        stats = profile.prof.stats
        numcalls, totalcalls, totaltime, cumultime, callers = stats[func]
        self.call_factor = 1
        if for_callee is not None:
            # The numbers for calling into for_callee, not the function's.
            callees = profile.prof.all_callees[func]
            if for_callee.func in callees:
                numcalls, totalcalls, totaltime, cumultime = _edge(callees[for_callee.func])
        elif parent is not None:
            # Only this parent's share of the calls.
            nc = _edge(callers[parent.func])[0] if parent.func in callers else numcalls
            factor = parent.call_factor * (numcalls / nc) if nc else 1
            if factor > 1:
                numcalls /= factor
                totaltime /= factor
                cumultime /= factor
            self.call_factor = factor
        total = profile.total_cpu_time
        self.num_calls = numcalls
        self.total_num_calls = totalcalls
        self.own_cpu_time = totaltime
        self.own_cpu_percentage = _percentage(totaltime, total)
        self.cumulative_cpu_time = cumultime
        self.cumulative_cpu_percentage = _percentage(cumultime, total)
        self.callers = callers
        self.callees = profile.prof.all_callees.get(func, {})
        self.has_children = bool(self.callees)
        self._children = None
        self._all_callers = None
        self._all_callees = None

    def children(self):
        if self._children is None:
            self._children = [PythonProfileItem(self.profile, f, parent=self) for f in self.callees]
        return self._children

    def all_callers(self):
        if self._all_callers is None:
            self._all_callers = sorted((PythonProfileItem(self.profile, f, for_callee=self) for f in self.callers),
                                       key=lambda i: i.cumulative_cpu_time)
        return self._all_callers

    def all_callees(self):
        if self._all_callees is None:
            self._all_callees = sorted((PythonProfileItem(self.profile, f, parent=self) for f in self.callees),
                                       key=lambda i: i.cumulative_cpu_time)
        return self._all_callees


def _valid_stats(stats):
    if not isinstance(stats, dict) or not stats:
        return False
    for func, value in stats.items():
        if not (isinstance(func, tuple) and len(func) == 3 and isinstance(value, tuple) and len(value) == 5
                and isinstance(value[4], dict)):
            return False
    return True


class PythonProfile:
    """koPythonProfiler: a pstats file (marshal of the stats dict)."""

    type_name = "python pstats"
    language = "Python3"

    def __init__(self):
        self.name = ""
        self.rawdata = b""
        self.prof = None
        self.top_funcs = []

    def load(self, name, data):
        import pstats
        self.name = name
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.rawdata = bytes(data)
        try:
            stats = marshal.loads(self.rawdata)
        except (EOFError, ValueError, TypeError) as exc:
            raise InvalidProfileData(f"Not a Python profile: {exc}") from None
        if not _valid_stats(stats):
            raise InvalidProfileData("Not a Python profile")
        try:
            self.prof = pstats.Stats(_RawStats(stats))
            self.prof.sort_stats("cumulative")
            self.prof.calc_callees()
        except Exception as exc:  # malformed numbers inside the stats
            raise InvalidProfileData(f"Not a Python profile: {exc}") from None
        stats = self.prof.stats
        self.top_funcs = [func for func, callees in self.prof.all_callees.items()
                          if not stats[func][-1] and callees]
        if len(self.top_funcs) == 1:
            # The profiler's own entry point (exec of the script): its callees.
            func = self.top_funcs[0]
            callees = self.prof.all_callees[func]
            filename, line, fname = func
            if (filename == "~" and line == 0 and "exec" in fname) or \
                    (filename == "<string>" and line == 1 and fname == "<module>" and len(callees) == 1):
                if len(callees) == 1:
                    cfunc = next(iter(callees))
                    if cfunc[0] == "~" and cfunc[1] == 0 and "exec" in cfunc[2]:
                        callees = self.prof.all_callees[cfunc]
                self.top_funcs = list(callees)
        if not self.top_funcs:
            # Only recursion: everything has a caller; start at the costliest.
            self.top_funcs = list(self.prof.fcn_list[:1])

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.rawdata)

    @property
    def total_cpu_time(self):
        return self.prof.total_tt

    def hierarchical_items(self):
        return [PythonProfileItem(self, f) for f in self.top_funcs]

    def all_items(self):
        return sorted((PythonProfileItem(self, f) for f in self.prof.fcn_list),
                      key=lambda i: i.own_cpu_time, reverse=True)


# Callgrind ------------------------------------------------------------------


class CallgrindFunction:
    """A unique profiled function (path and name)."""

    def __init__(self, path, name):
        self.path = path
        self.name = name
        self.line = -1
        self.own_cost = 0
        self.total_calls = 0
        self.primary = False
        self.callees = {}  # cachekey -> [function, call line, calls, inclusive cost]

    @staticmethod
    def make_key(path, name):
        return name if path is None else f"{path}:{name}"

    @property
    def cachekey(self):
        return self.make_key(self.path, self.name)

    def add_own_cost(self, line, cost):
        if self.line == -1:
            self.line = line
        self.own_cost += cost

    def add_callee(self, fn, line, calls, cost):
        data = self.callees.get(fn.cachekey)
        if data is None:
            self.callees[fn.cachekey] = [fn, line, calls, cost]
        else:
            data[2] += calls
            data[3] += cost
        fn.total_calls += calls

    def inclusive_cost(self):
        return self.own_cost + sum(data[3] for data in self.callees.values()
                                   if data[0] is not self)


_UNIT_RE = re.compile(r"_\((\d*)\s*(ns|us|µs|ms|s)\)$")
_UNITS = {"ns": 1e9, "us": 1e6, "µs": 1e6, "ms": 1e3, "s": 1.0}
_REF_RE = re.compile(r"\((\d+)\)(?:\s+(.*))?$")
_CMD_LANGUAGES = ((".py", "Python3"), (".php", "PHP"), (".mod", "PHP"), (".pl", "Perl"), (".pm", "Perl"),
                  (".js", "JavaScript"), (".c", "C++"), (".cc", "C++"))


def _number(text):
    text = text.strip()
    if text.lower().startswith(("0x", "-0x", "+0x")):
        return int(text, 16)
    return int(text)


def _time_event(events):
    """(index of the time cost, units per second) from the events: names."""
    index = 0
    for i, event in enumerate(events):
        if event.lower().startswith(("time", "ticks")):
            index = i
            break
    per_second = 1e6  # Xdebug 2's Time: microseconds
    if events:
        match = _UNIT_RE.search(events[index])
        if match:
            per_second = _UNITS[match.group(2)] / (int(match.group(1)) if match.group(1) else 1)
    return index, per_second


class CallgrindProfileItem(ProfileItem):

    def __init__(self, profile, fn, num_calls, inclusive=None, own=None):
        self.profile = profile
        self.fn = fn
        self.name = fn.name
        self.path = fn.path or ""
        self.line = max(fn.line, 0)
        self.num_calls = num_calls
        self.total_num_calls = max(num_calls, fn.total_calls)
        if own is None:
            own = fn.own_cost
            if fn.total_calls > 1:
                own = own * num_calls / fn.total_calls
        if inclusive is None:
            inclusive = fn.inclusive_cost()
            if fn.total_calls > 1:
                inclusive = inclusive * num_calls / fn.total_calls
        per_second = profile.per_second
        total = profile.total_cost
        self.own_cpu_time = own / per_second
        self.cumulative_cpu_time = inclusive / per_second
        self.own_cpu_percentage = _percentage(own, total)
        self.cumulative_cpu_percentage = _percentage(inclusive, total)
        self.has_children = bool(fn.callees)
        self._children = None
        self._all_callers = None

    def children(self):
        if self._children is None:
            self._children = [_edge_item(self.profile, callee, calls, cost)
                              for callee, _line, calls, cost in self.fn.callees.values()]
        return self._children

    def all_callers(self):
        if self._all_callers is None:
            items = []
            for caller in self.profile.all_callers.get(self.fn.cachekey, []):
                _callee, _line, calls, cost = caller.callees[self.fn.cachekey]
                items.append(_edge_item(self.profile, caller, calls, cost, share_of=self.fn))
            self._all_callers = sorted(items, key=lambda i: i.cumulative_cpu_time, reverse=True)
        return self._all_callers

    def all_callees(self):
        return self.children()


def _edge_item(profile, fn, calls, cost, share_of=None):
    """A call edge: `calls` calls costing `cost` in all. For a caller
    (share_of: the called function) the own time is the called
    function's own time in those calls."""
    owner = share_of or fn
    own = owner.own_cost
    if owner.total_calls > 1:
        own = own * calls / owner.total_calls
    return CallgrindProfileItem(profile, fn, calls, inclusive=cost, own=own)


class CallgrindProfile:
    """koCallgrindProfiler: the callgrind format
    (https://valgrind.org/docs/manual/cl-format.html)."""

    type_name = "callgrind"

    def __init__(self):
        self.name = ""
        self.rawdata = b""
        self.language = ""
        self.headers = []
        self.events = []
        self.functions = {}
        self.top_funcs = []
        self.all_callers = {}
        self.total_cost = 0
        self.per_second = 1e6
        self._time_index = 0

    def load(self, name, data):
        self.name = name
        if isinstance(data, str):
            data = data.encode("utf-8")
        self.rawdata = bytes(data)
        text = self.rawdata.decode("utf-8", errors="replace")
        lines = text.splitlines()
        index = self._parse_headers(lines)
        self._parse_data(lines, index)
        self._summarize()

    def _guess_language_from_cmd(self, cmd):
        parts = cmd.lower().split()
        for ext, language in _CMD_LANGUAGES:
            if any(p.endswith(ext) for p in parts):
                self.language = language
                return

    def _parse_headers(self, lines):
        found_events = False
        self.positions = ["line"]
        index = 0
        while index < len(lines):
            line = lines[index].strip()
            if not line or line.startswith("#"):
                index += 1
                continue
            key, sep, value = line.partition(":")
            if not sep or "=" in key:
                break
            value = value.strip()
            self.headers.append((key, value))
            if key == "events":
                found_events = True
                self.events = value.split()
            elif key == "positions":
                self.positions = value.split() or ["line"]
            elif key == "cmd":
                self._guess_language_from_cmd(value)
            index += 1
        if not found_events:
            raise InvalidProfileData("Could not locate an 'events:' section")
        self._time_index, self.per_second = _time_event(self.events)
        return index

    def _function(self, path, name):
        key = CallgrindFunction.make_key(path, name)
        fn = self.functions.get(key)
        if fn is None:
            fn = self.functions[key] = CallgrindFunction(path, name)
        return fn

    @staticmethod
    def _reference(table, value):
        """The compressed "(N) name" / "(N)" forms."""
        match = _REF_RE.match(value)
        if not match:
            return value
        if match.group(2) is not None:
            table[match.group(1)] = match.group(2)
            return match.group(2)
        return table.get(match.group(1), value)

    def _cost_line(self, line, last):
        """(positions, costs) of a cost line, with relative positions."""
        parts = line.split()
        npos = len(self.positions)
        positions = []
        for i in range(npos):
            part = parts[i] if i < len(parts) else "*"
            previous = last[i] if i < len(last) else 0
            if part == "*":
                positions.append(previous)
            elif part[0] in "+-":
                positions.append(previous + _number(part))
            else:
                positions.append(_number(part))
        costs = [_number(p) for p in parts[npos:]]
        return positions, costs

    def _parse_data(self, lines, index):
        files, functions, objects = {}, {}, {}
        current_file = None
        current_fn_name = None
        current_fn = None
        callee_file = None
        callee_name = None
        call_count = None
        last_positions = [0] * len(self.positions)
        line_index = self.positions.index("line") if "line" in self.positions else 0
        guesses = 0
        while index < len(lines):
            line = lines[index].strip()
            index += 1
            if not line or line.startswith("#"):
                continue
            first = line[0]
            if first in string.digits or first in "+-*" and (len(line) == 1 or line[1] in string.digits + " \t"):
                try:
                    positions, costs = self._cost_line(line, last_positions)
                except ValueError:
                    continue
                last_positions = positions
                cost = costs[self._time_index] if self._time_index < len(costs) else 0
                where = positions[line_index] if line_index < len(positions) else 0
                if current_fn is None:
                    current_fn = self._function(current_file, current_fn_name)
                    current_fn.primary = True
                if call_count is not None:
                    callee = self._function(callee_file or current_file, callee_name)
                    current_fn.add_callee(callee, where, call_count, cost)
                    call_count = None
                    callee_file = None
                else:
                    current_fn.add_own_cost(where, cost)
                continue
            key, sep, value = line.partition("=")
            if not sep:
                key, sep, value = line.partition(":")
                if sep:
                    self.headers.append((key.strip(), value.strip()))  # summary:/totals: footers
                continue
            key, value = key.strip(), value.strip()
            if key == "fl":
                current_file = self._reference(files, value)
                current_fn = None
                if current_file and not self.language and guesses < 10:
                    guesses += 1
                    self.language = _language_for_path(current_file)
            elif key in ("fi", "fe"):
                self._reference(files, value)  # inlined code: costs stay with the function
            elif key == "fn":
                current_fn_name = self._reference(functions, value)
                current_fn = self._function(current_file, current_fn_name)
                current_fn.primary = True
                call_count = None
            elif key in ("cfl", "cfi"):
                callee_file = self._reference(files, value)
            elif key == "cfn":
                callee_name = self._reference(functions, value)
            elif key in ("ob", "cob"):
                self._reference(objects, value)
            elif key == "calls":
                try:
                    call_count = _number(value.split()[0])
                except (ValueError, IndexError):
                    call_count = None
            # jump=, jcnd= and others: not used.

    def _summarize(self):
        callers = {}
        for fn in self.functions.values():
            for callee, _line, _calls, _cost in fn.callees.values():
                callers.setdefault(callee.cachekey, []).append(fn)
        self.all_callers = callers
        self.top_funcs = [fn for key, fn in self.functions.items() if not callers.get(key)]
        total = None
        for key, value in self.headers:
            if key in ("summary", "totals"):
                try:
                    total = _number(value.split()[self._time_index])
                except (ValueError, IndexError):
                    total = None
                break
        if not total:
            total = sum(fn.own_cost for fn in self.functions.values())
        self.total_cost = total
        if not self.top_funcs and self.functions:
            self.top_funcs = [max(self.functions.values(), key=lambda fn: fn.inclusive_cost())]

    def save(self, path):
        with open(path, "wb") as f:
            f.write(self.rawdata)

    @property
    def total_cpu_time(self):
        return self.total_cost / self.per_second

    def hierarchical_items(self):
        return [CallgrindProfileItem(self, fn, 1) for fn in self.top_funcs]

    def all_items(self):
        items = [CallgrindProfileItem(self, fn, fn.total_calls) for fn in self.functions.values()]
        return sorted(items, key=lambda i: i.own_cpu_time, reverse=True)


def _language_for_path(path):
    try:
        from qtedit import file_associations
        return file_associations.suggest_language_for_file(path) or ""
    except Exception:  # no language tables (tests without the skin)
        return ""


# Loading --------------------------------------------------------------------


def looks_like_callgrind(data):
    """koProfilerService.loadFromString's format test."""
    head = data[:20].strip()
    block = data[:2000].strip()
    return (b":" in head and head[:1].lower() in string.ascii_lowercase.encode()) or b"version:" in block


def _gunzip(data):
    """Xdebug 3.1's compressed profiles (xdebug.use_compression)."""
    import gzip
    import zlib
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(data)) as f:
            result = f.read(MAX_REMOTE_PROFILE + 1)
    except (OSError, EOFError, zlib.error) as exc:
        raise InvalidProfileData(f"Bad compressed profile: {exc}") from None
    if len(result) > MAX_REMOTE_PROFILE:
        raise InvalidProfileData("Profile data too large")
    return result


def load_from_bytes(name, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    if data[:2] == b"\x1f\x8b":
        data = _gunzip(data)
    profile = CallgrindProfile() if looks_like_callgrind(data) else PythonProfile()
    profile.load(name, data)
    return profile


def load_from_file(path):
    with open(path, "rb") as f:
        data = f.read()
    return load_from_bytes(os.path.basename(path), data)


def decode_remote_data(text, datatype=None, base64format=True):
    """A profile_data response's text: base64, of a zip archive holding
    xdebug_profile.out when datatype is "zip"."""
    import base64
    import binascii
    data = text.encode("ascii", errors="ignore") if isinstance(text, str) else text
    if base64format:
        try:
            data = base64.b64decode(data)
        except (binascii.Error, ValueError) as exc:
            raise InvalidProfileData(f"Bad profile data: {exc}") from None
    if datatype == "zip":
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                names = archive.namelist()
                if not names:
                    raise InvalidProfileData("Empty profile archive")
                member = "xdebug_profile.out" if "xdebug_profile.out" in names else names[0]
                if archive.getinfo(member).file_size > MAX_REMOTE_PROFILE:
                    raise InvalidProfileData("Profile data too large")
                with archive.open(member) as f:
                    data = f.read(MAX_REMOTE_PROFILE + 1)
                if len(data) > MAX_REMOTE_PROFILE:
                    raise InvalidProfileData("Profile data too large")
        except zipfile.BadZipFile as exc:
            raise InvalidProfileData(f"Bad profile archive: {exc}") from None
    return data


# Menus and preferences ------------------------------------------------------


def insert_menu(nodes):
    """menus.json's menubar nodes with Tools > Code Profiler."""
    def walk(children):
        result = []
        for child in children:
            if child.get("children"):
                child = dict(child, children=walk(child["children"]))
            result.append(child)
            if child.get("id") == TOOLS_ANCHOR:
                result.append(dict(TOOLS_ITEM))
        return result
    return walk(nodes)


_registered = False


def ensure_registered():
    global _registered
    if _registered:
        return
    _registered = True
    from qtedit import keybindings
    for command, description in DESCRIPTIONS.items():
        keybindings.register_description(command, description)
