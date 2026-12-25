# Copyright (c) 2003-2009 ActiveState Software Inc.
# See the file LICENSE.txt for licensing information.
#
# Komodo IDE's src/rxx/rxx_tcl.tcl (MPL 1.1), rewritten without tcllib's
# json package and without eval: the request comes as lines (operation,
# options, then base64 of the UTF-8 pattern, text and replacement), the
# JSON response is written here. regsub runs with its arguments as they
# are, and replacements list their substitutions.
#
# See comment at top of rxx_python.py for a description of the Rx protocol

proc json_string {value} {
    set map [list "\\" "\\\\" "\"" "\\\""]
    for {set i 0} {$i < 32} {incr i} {
        lappend map [format %c $i] [format "\\u%04x" $i]
    }
    return "\"[string map $map $value]\""
}

proc json_array {items} {
    return "\[[join $items ,]\]"
}

proc json_object {pairs} {
    set parts [list]
    foreach {key value} $pairs {
        lappend parts "[json_string $key]:$value"
    }
    return "\{[join $parts ,]\}"
}

proc decode_field {line} {
    return [encoding convertfrom utf-8 [binary decode base64 $line]]
}

# The groups of one match, from regexp -indices -inline.
proc groups_json {subject indices {substitution ""} {withReplacement 0}} {
    set groups [list]
    set i 0
    foreach range $indices {
        lassign $range start end
        if {$start < 0} {
            set pairs [list name null span [json_array {-1 -1}] value null]
        } else {
            set pairs [list name null \
                           span [json_array [list $start [expr {$end + 1}]]] \
                           value [json_string [string range $subject $start $end]]]
        }
        if {$withReplacement} {
            if {$i == 0} {
                lappend pairs replacement [json_string $substitution]
            } else {
                lappend pairs replacement [json_string ""]
            }
        }
        lappend groups [json_object $pairs]
        incr i
    }
    return [json_array $groups]
}

# All matches (or the first): a list of index lists.
proc find_matches {ptn subject options all} {
    set matches [list]
    set start 0
    set length [string length $subject]
    while {$start <= $length} {
        set indices [regexp -inline -indices -start $start {*}$options -- $ptn $subject]
        if {![llength $indices]} {
            break
        }
        lappend matches $indices
        if {!$all} {
            break
        }
        lassign [lindex $indices 0] matchStart matchEnd
        if {$matchEnd < $matchStart} {
            # An empty match: advance at least one.
            set start [expr {$matchStart + 1}]
        } else {
            set start [expr {$matchEnd + 1}]
        }
    }
    return $matches
}

proc substitution {ptn subject options replacement indices} {
    lassign [lindex $indices 0] matchStart matchEnd
    set replaced [regsub -start $matchStart {*}$options -- $ptn $subject $replacement]
    set diff [expr {[string length $replaced] - [string length $subject]}]
    return [string range $replaced $matchStart [expr {$matchEnd + $diff}]]
}

proc main {} {
    fconfigure stdin -translation binary
    set lines [split [read stdin] "\n"]
    set op [lindex $lines 0]
    set options [lindex $lines 1]
    set ptn [decode_field [lindex $lines 2]]
    set subject [decode_field [lindex $lines 3]]
    set replacement [decode_field [lindex $lines 4]]

    set aOptions [list]
    if {[string first i $options] != -1} {lappend aOptions -nocase}
    if {[string first s $options] == -1} {lappend aOptions -line}
    if {[string first m $options] != -1} {lappend aOptions -lineanchor}
    if {[string first x $options] != -1} {lappend aOptions -expanded}

    if {[catch {regexp -about {*}$aOptions -- $ptn} about]} {
        return [json_object [list status [json_string matchError] \
                                 exception [json_string $about] \
                                 operation [json_string $op]]]
    }
    set numGroups [lindex $about 0]
    set common [list operation [json_string $op] \
                    lastGroupNames [json_array {}] \
                    lastNumGroups $numGroups]

    if {$op eq "split"} {
        # Tcl's split: on any of the characters (Komodo's "split string
        # ?splitChars?").
        set parts [list]
        foreach part [split $subject $ptn] {
            lappend parts [json_string $part]
        }
        return [json_object [concat [list status [json_string ok] \
                                         result [json_array $parts]] $common]]
    }

    set all [expr {$op eq "matchAll" || $op eq "replaceAll"}]
    if {[catch {find_matches $ptn $subject $aOptions $all} matches]} {
        return [json_object [list status [json_string matchError] \
                                 exception [json_string $matches] \
                                 operation [json_string $op]]]
    }
    set replacing [expr {$op eq "replace" || $op eq "replaceAll"}]
    if {![llength $matches]} {
        if {$replacing} {
            return [json_object [concat [list status [json_string hybrid] \
                                             subStatus [json_string matchFailure] \
                                             replacedText [json_string $subject] \
                                             substitutions [json_array {}]] $common]]
        }
        return [json_object [concat [list status [json_string matchFailure]] $common]]
    }

    set result [list]
    if {!$replacing} {
        foreach indices $matches {
            lappend result [groups_json $subject $indices]
        }
        return [json_object [concat [list status [json_string ok] \
                                         result [json_array $result]] $common]]
    }

    set regsubOptions $aOptions
    if {$all} {
        lappend regsubOptions -all
    }
    if {[catch {regsub {*}$regsubOptions -- $ptn $subject $replacement} replaced]} {
        return [json_object [concat [list status [json_string hybrid] \
                                         subStatus [json_string replaceError] \
                                         exception [json_string $replaced] \
                                         replacedText [json_string $subject] \
                                         substitutions [json_array {}]] $common]]
    }
    set substitutions [list]
    foreach indices $matches {
        set sub [substitution $ptn $subject $aOptions $replacement $indices]
        lappend substitutions [json_string $sub]
        lappend result [groups_json $subject $indices $sub 1]
    }
    return [json_object [concat [list status [json_string ok] \
                                     result [json_array $result] \
                                     substitutions [json_array $substitutions] \
                                     replacedText [json_string $replaced]] $common]]
}

fconfigure stdout -encoding utf-8 -translation lf
puts -nonewline stdout [main]
