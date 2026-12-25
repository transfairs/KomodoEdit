# Copyright (c) 2003-2009 ActiveState Software Inc.
# See the file LICENSE.txt for licensing information.
# Komodo IDE's src/rxx/rxx_python.py (MPL 1.1), ported to Python 3.

"""
Evaluate an Rx Toolkit request out of process.

Reads a request packet as a JSON string from stdin and writes the
response as a JSON dict to stdout.

Request packet:
{ operation: match|matchAll|split|replace|replaceAll
  pattern: string: a Python regex
  options: a string of the letters imsxul (l for locale)
  text: string: the text to match
  replacement: string (replace and replaceAll)
}

Response packet:
{ status: ok|hybrid|error|matchError|matchFailure
  exception: the text of the exception
  operation: the request's operation
  lastGroupNames: the group names, in group order
  lastNumGroups: the number of groups in the regex
  result: a list of matches, each a list of groups
      {span: [start, end], name: string|null, value: string,
       [replacement: string]}
      (for split: a list of strings)
  substitutions, replacedText, subStatus (replace and replaceAll)
}
"""

import json
import re
import sys

_LETTER_TO_FLAG = {
    "i": re.I,
    "m": re.M,
    "s": re.S,
    "x": re.X,
    "u": re.U,
}


def _letter_options_to_numeric_options(option_string):
    flags = 0
    for letter in option_string.lower():
        # re.L only goes with bytes patterns in Python 3: a str pattern
        # is matched with Unicode rules, so "l" does nothing here.
        flags |= _LETTER_TO_FLAG.get(letter, 0)
    return flags


class Evaluator:
    def __init__(self, request_packet):
        self.requestPacket = request_packet
        self.op = request_packet["operation"]
        self.pattern = request_packet["pattern"]
        self.reFlags = _letter_options_to_numeric_options(request_packet.get("options", ""))
        self.subjectText = request_packet["text"]
        self.regex = self._compile()

    def _compile(self):
        regex = re.compile(self.pattern, self.reFlags)
        self._lastNumGroups = regex.groups
        names = sorted((num, name) for (name, num) in regex.groupindex.items())
        self._lastGroupNames = [name for (num, name) in names]
        return regex

    def _groups_from_match_obj(self, match_obj, substitution=None):
        # Group numbers to names, straight from the regex (Komodo went
        # by spans, which mixed up groups with equal spans).
        num2name = {num: name for (name, num) in self.regex.groupindex.items()}
        group = {"name": None,
                 "span": match_obj.span(0),
                 "value": match_obj.group(0)}
        if substitution is not None:
            group["replacement"] = substitution
        groups = [group]
        for i in range(1, self.regex.groups + 1):
            group = {"name": num2name.get(i),
                     "span": match_obj.span(i),
                     "value": match_obj.group(i)}
            if substitution is not None:
                group["replacement"] = ""
            groups.append(group)
        return groups

    def _iter_matches(self):
        text = self.subjectText
        start = 0
        while start <= len(text):
            match_obj = self.regex.search(text, start)
            if not match_obj:
                break
            yield match_obj
            if match_obj.end() - match_obj.start():
                start = match_obj.end()
            else:  # an empty match: advance at least one
                start = match_obj.end() + 1

    def do_match(self):
        match_obj = self.regex.search(self.subjectText)
        if not match_obj:
            return {"status": "matchFailure"}
        return {"status": "ok", "result": [self._groups_from_match_obj(match_obj)]}

    def do_matchAll(self):
        group_objs = [self._groups_from_match_obj(m) for m in self._iter_matches()]
        if group_objs:
            return {"status": "ok", "result": group_objs}
        return {"status": "matchFailure"}

    def do_split(self):
        return {"status": "ok", "result": self.regex.split(self.subjectText)}

    def _replace(self, match_objs, count):
        replacement = self.requestPacket["replacement"]
        group_objs = []
        substitutions = []
        error = None
        for match_obj in match_objs:
            try:
                substitution = match_obj.expand(replacement)
            except (re.error, IndexError, ValueError) as ex:
                # e.g. "unterminated group name", "unknown group name",
                # "invalid group reference"
                error = ex
                substitution = None
            group_objs.append(self._groups_from_match_obj(match_obj, substitution))
            if substitution is not None:
                substitutions.append(substitution)
        replaced_text = self.subjectText
        if error is None and group_objs:
            try:
                replaced_text = self.regex.sub(replacement, self.subjectText, count)
            except (re.error, IndexError, ValueError) as ex:
                error = ex
        if group_objs and error is None:
            ret = {"status": "ok", "result": group_objs}
        elif group_objs:
            ret = {"status": "hybrid", "subStatus": "replaceError", "exception": str(error)}
        else:
            ret = {"status": "hybrid", "subStatus": "matchFailure"}
        ret["replacedText"] = replaced_text
        ret["substitutions"] = substitutions
        return ret

    def do_replace(self):
        match_obj = self.regex.search(self.subjectText)
        return self._replace([match_obj] if match_obj else [], 1)

    def do_replaceAll(self):
        return self._replace(list(self._iter_matches()), 0)

    def run(self):
        res = getattr(self, "do_" + self.op)()
        res["operation"] = self.op
        res["lastGroupNames"] = self._lastGroupNames
        res["lastNumGroups"] = self._lastNumGroups
        return res


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    request = json.loads(sys.stdin.buffer.read().decode("utf-8"))
    try:
        evaluator = Evaluator(request)
    except re.error as ex:
        json.dump({"status": "matchError", "exception": str(ex)}, sys.stdout)
        return 0
    except Exception as ex:
        json.dump({"status": "error", "exception": str(ex)}, sys.stdout)
        return 0
    try:
        json.dump(evaluator.run(), sys.stdout)
    except Exception as ex:
        json.dump({"status": "error", "exception": str(ex)}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main())
