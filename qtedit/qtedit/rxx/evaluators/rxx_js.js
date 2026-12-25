// Copyright (c) 2003-2009 ActiveState Software Inc.
// See the file LICENSE.txt for licensing information.
//
// Komodo IDE's src/rxx/rxx_js.js (MPL 1.1), for Node.js in place of the
// SpiderMonkey shell: group spans come from the "d" flag (Komodo looked
// the group values up in the text), named groups have their names, and
// replacements list their substitutions.
//
// See comment at top of rxx_python.py for a description of the Rx protocol

"use strict";

function Evaluator(requestPacket) {
    this.op = requestPacket.operation;
    this.pattern = requestPacket.pattern;
    this.options = requestPacket.options || "";
    this.subjectText = requestPacket.text;
    this.requestPacket = requestPacket;
}

Evaluator.prototype = {
    init: function() {
        this.regex = new RegExp(this.pattern, this.options + "dg");
        // The number of groups: match the empty alternative.
        this.numGroups = new RegExp(this.pattern + "|", this.options).exec("").length - 1;
        this.groupNames = [];
        var names = {};
        var probe = new RegExp(this.pattern + "|", this.options + "d").exec("");
        if (probe.indices && probe.indices.groups) {
            names = probe.indices.groups;
        }
        this.groupNames = Object.keys(names);
        this.nameOfGroup = this._nameOfGroup(this.groupNames);
    },

    _nameOfGroup: function(groupNames) {
        // Group numbers to names, from the order of "(?<name>" in the
        // pattern among all capturing groups.
        var result = {};
        if (!groupNames.length) return result;
        var re = /\\.|\[(?:\\.|[^\]\\])*\]|\((\?<([A-Za-z_$][\w$]*)>|\?)?/g;
        var m, num = 0;
        while ((m = re.exec(this.pattern)) !== null) {
            if (m[0][0] !== "(") continue;
            if (m[1] === undefined) {
                num += 1;
            } else if (m[2] !== undefined) {
                num += 1;
                result[num] = m[2];
            }
        }
        return result;
    },

    _groups_from_match_obj: function(m, substitution) {
        var groups = [];
        for (var i = 0; i < m.length; i++) {
            var group;
            if (m[i] === undefined) {
                group = {name: null, value: null, span: [-1, -1]};
            } else {
                group = {name: i ? (this.nameOfGroup[i] || null) : null,
                         value: m[i],
                         span: m.indices[i]};
            }
            if (substitution !== undefined) {
                group.replacement = i ? "" : substitution;
            }
            groups.push(group);
        }
        return groups;
    },

    _matches: function(all) {
        var result = [];
        this.regex.lastIndex = 0;
        var m;
        while ((m = this.regex.exec(this.subjectText)) !== null) {
            result.push(m);
            if (!all) break;
            if (m[0].length === 0) {
                this.regex.lastIndex += 1;
            }
        }
        return result;
    },

    // ECMAScript's GetSubstitution: $$, $&, $`, $', $n, $nn, $<name>.
    _substitution: function(m, replacement) {
        var text = this.subjectText;
        var numGroups = m.length - 1;
        return replacement.replace(/\$(\$|&|`|'|\d{1,2}|<([^>]*)>)/g, function(all, what, name) {
            if (what === "$") return "$";
            if (what === "&") return m[0];
            if (what === "`") return text.slice(0, m.index);
            if (what === "'") return text.slice(m.index + m[0].length);
            if (name !== undefined) {
                if (!m.groups) return all;
                var value = m.groups[name];
                return value === undefined ? "" : value;
            }
            var num = parseInt(what, 10);
            if (what.length === 2 && num > numGroups) {
                // "$12" with one group: "$1" then "2".
                var single = parseInt(what[0], 10);
                if (single >= 1 && single <= numGroups) {
                    return (m[single] === undefined ? "" : m[single]) + what[1];
                }
                return all;
            }
            if (num >= 1 && num <= numGroups) {
                return m[num] === undefined ? "" : m[num];
            }
            return all;
        });
    },

    _result: function(matches, substitutions) {
        var self = this;
        return matches.map(function(m, i) {
            return self._groups_from_match_obj(m, substitutions ? substitutions[i] : undefined);
        });
    },

    do_match: function() {
        var matches = this._matches(false);
        if (!matches.length) return {status: "matchFailure"};
        return {status: "ok", result: this._result(matches)};
    },

    do_matchAll: function() {
        var matches = this._matches(true);
        if (!matches.length) return {status: "matchFailure"};
        return {status: "ok", result: this._result(matches)};
    },

    do_split: function() {
        var re = new RegExp(this.pattern, this.options);
        return {status: "ok", result: this.subjectText.split(re)};
    },

    _replace: function(all) {
        var matches = this._matches(all);
        var replacement = this.requestPacket.replacement || "";
        if (!matches.length) {
            return {status: "hybrid", subStatus: "matchFailure",
                    replacedText: this.subjectText, substitutions: []};
        }
        var self = this;
        var substitutions = matches.map(function(m) {
            return self._substitution(m, replacement);
        });
        var re = new RegExp(this.pattern, this.options + (all ? "g" : ""));
        return {status: "ok",
                result: this._result(matches, substitutions),
                substitutions: substitutions,
                replacedText: this.subjectText.replace(re, replacement)};
    },

    do_replace: function() {
        return this._replace(false);
    },

    do_replaceAll: function() {
        return this._replace(true);
    },

    run: function() {
        var res = this["do_" + this.op]();
        res.operation = this.op;
        res.lastGroupNames = this.groupNames;
        res.lastNumGroups = this.numGroups;
        return res;
    }
};

function main(requestString) {
    var requestPacket = JSON.parse(requestString);
    var evaluator;
    try {
        evaluator = new Evaluator(requestPacket);
        evaluator.init();
    } catch (ex) {
        return {status: "matchError",
                exception: ex.message.replace(/^Invalid regular expression: \/[\s\S]*\/[a-z]*: /, "")};
    }
    try {
        return evaluator.run();
    } catch (ex) {
        return {status: "error", exception: ex.message};
    }
}

var input = require("fs").readFileSync(0, "utf8");
process.stdout.write(JSON.stringify(main(input)));
