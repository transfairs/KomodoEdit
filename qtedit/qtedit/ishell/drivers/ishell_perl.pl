# qtedit's Interactive Shell driver for Perl.
#
# Reads source lines from stdin, evaluates each complete chunk in package
# main and prints the prompt marker to stdout when it wants the next
# line: STX "ISHELL" US <1 when more input is needed> US <prompt> ETX.
# While a chunk runs, STDIN belongs to the program.
use strict;
use warnings;

$| = 1;
{ my $old = select(STDERR); $| = 1; select($old); }

my $ishell_buf = '';

sub ishell_ready {
    my ($more) = @_;
    print STDOUT "\x02ISHELL\x1f" . ($more ? 1 : 0) . "\x1f" . ($more ? '> ' : '% ') . "\x03";
}

# The chunk compiles only up to its end: more lines may finish it.
sub ishell_incomplete {
    my ($code) = @_;
    my $error = do {
        local $@;
        local $SIG{__WARN__} = sub {};
        eval "return; sub {\n" . $code . "\n}";
        $@;
    };
    return 0 unless $error;
    return $error =~ /Missing right curly|Can't find string terminator|at EOF|Unmatched right curly/ ? 1 : 0;
}

sub ishell_eval {
    package main;
    no strict;
    no warnings;
    return eval $_[0];
}

$SIG{INT} = sub { die "Interrupted\n" };
print STDERR "Perl $^V on $^O\n";
my $more = 0;
while (1) {
    ishell_ready($more);
    my $line = eval { scalar <STDIN> };
    if ($@) {
        print STDERR "\n$@";
        $ishell_buf = '';
        $more = 0;
        next;
    }
    last unless defined $line;
    $ishell_buf .= $line;
    if (ishell_incomplete($ishell_buf)) {
        $more = 1;
        next;
    }
    my $code = $ishell_buf;
    $ishell_buf = '';
    $more = 0;
    ishell_eval($code);
    print STDERR $@ if $@;
}
