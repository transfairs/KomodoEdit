# qtedit's Interactive Shell driver for Ruby.
#
# Reads source lines from stdin, evaluates each complete chunk in one
# binding (locals stay) and prints the prompt marker to stdout when it
# wants the next line: STX "ISHELL" US <1 when more input is needed>
# US <prompt> ETX. While a chunk runs, $stdin belongs to the program.
$stdout.sync = true
$stderr.sync = true

module ISHELL
  INCOMPLETE = /unexpected end-of-input|unexpected \$end|unterminated .* meets end of file|end-of-input|expected an `end`|unexpected end of file/

  def self.ready(more)
    $stdout.write("\x02ISHELL\x1f#{more ? 1 : 0}\x1f#{more ? '?> ' : '>> '}\x03")
  end

  def self.incomplete?(code)
    RubyVM::InstructionSequence.compile(code)
    false
  rescue SyntaxError => e
    INCOMPLETE.match?(e.message)
  end

  def self.report(error)
    lines = (error.backtrace || []).take_while { |frame| !frame.include?(__FILE__) }
    $stderr.puts("#{error.class}: #{error.message}")
    lines.each { |frame| $stderr.puts("\tfrom #{frame}") }
  end

  def self.run
    context = TOPLEVEL_BINDING
    buffer = +""
    lineno = 1
    more = false
    $stderr.puts("ruby #{RUBY_VERSION} on #{RUBY_PLATFORM}")
    loop do
      ready(more)
      begin
        line = $stdin.gets
      rescue Interrupt
        $stderr.puts("\nInterrupt")
        buffer = +""
        more = false
        next
      end
      break if line.nil?
      buffer << line
      if incomplete?(buffer)
        more = true
        next
      end
      code = buffer
      buffer = +""
      more = false
      begin
        result = context.eval(code, "(ishell)", lineno)
        $stdout.puts("=> #{result.inspect}")
      rescue SystemExit
        raise
      rescue Exception => e
        report(e)
      end
      lineno += code.count("\n")
    end
  end
end

ISHELL.run
