# qtedit's Interactive Shell driver for Tcl.
#
# Reads source lines from stdin, evaluates each complete command at the
# global level and prints the prompt marker to stdout when it wants the
# next line: STX "ISHELL" US <1 when more input is needed> US <prompt>
# ETX. While a command runs, stdin belongs to the program.
fconfigure stdout -buffering none
fconfigure stderr -buffering none

namespace eval ::ishell {
    variable buffer ""
}

proc ::ishell::ready {more} {
    if {$more} {set prompt "> "} else {set prompt "% "}
    puts -nonewline stdout "\x02ISHELL\x1f$more\x1f$prompt\x03"
    flush stdout
}

proc ::ishell::run {} {
    variable buffer
    puts stderr "tclsh [info patchlevel] on $::tcl_platform(os)"
    set more 0
    while {1} {
        ready $more
        if {[gets stdin line] < 0} {
            break
        }
        append buffer $line "\n"
        if {![info complete $buffer]} {
            set more 1
            continue
        }
        set code $buffer
        set buffer ""
        set more 0
        set status [catch {uplevel #0 $code} result]
        if {$status == 1} {
            puts stderr $result
        } elseif {$result ne ""} {
            puts stdout $result
        }
    }
}

::ishell::run
