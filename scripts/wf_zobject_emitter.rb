# frozen_string_literal: true

# Emit canonical ZObject JSON from the same spec-tree format that
# WfCompositionBuilder walks to drive the UI. This is the API-mode
# equivalent of clicking — given a node tree and the function's
# argument metadata, produce a server-ready ZObject.
#
# Node types:
#   {"call": "Z##", "args": {"Z##K#": <node>, ...}}  -> Z7 function call
#   {"ref": "arg name"}                              -> Z18 argument reference
#   {"literal": "val", "type": "Z##"}                -> typed literal
#
# Z18 refs resolve against `function_zid`'s arguments — the top-level
# function the composition / tester belongs to. This matches the UI's
# behavior (see WfBrowser#select_arg_ref).

module WfZObjectEmitter
  # Z16659 (Sign) values. See CLAUDE.md.
  SIGN_POS = 'Z16660'
  SIGN_ZERO = 'Z16661'
  SIGN_NEG = 'Z16662'

  module_function

  def emit(node, function_zid:, api_info:)
    unless node.is_a?(Hash)
      raise "wf_zobject_emitter: node must be a Hash, got #{node.class}: #{node.inspect}"
    end

    if node['call']
      emit_call(node, function_zid: function_zid, api_info: api_info)
    elsif node['ref']
      emit_ref(node, function_zid: function_zid, api_info: api_info)
    elsif node.key?('list')
      emit_list(node, function_zid: function_zid, api_info: api_info)
    elsif node.key?('literal')
      emit_literal(node)
    elsif node['lambda']
      raise 'wf_zobject_emitter: {"lambda": ...} nodes are prototype-only ' \
            '(composition_run.py / composition_debug.py). Create the helper ' \
            'function on-wiki and reference it with {"call": ...} or a Z9 literal.'
    else
      raise "wf_zobject_emitter: node has no call/ref/literal/list key: #{node.inspect}"
    end
  end

  # Emit a typed list literal in canonical (Benjamin-array) form:
  # {"list": ["a", "b"], "type": "Z6"}  ->  ["Z6", "a", "b"].
  # Elements may be raw scalars (emitted per the list's element type) or
  # full nodes (call/ref/literal/list), which are emitted recursively.
  def emit_list(node, function_zid:, api_info:)
    type = node['type']
    raise "emit_list: node has no type: #{node.inspect}" unless type

    elements = node['list'] || []
    [type] + elements.map do |el|
      if el.is_a?(Hash)
        emit(el, function_zid: function_zid, api_info: api_info)
      else
        emit_scalar_element(el, type)
      end
    end
  end

  # A bare scalar inside a list literal, emitted per the element type.
  # Z6/Z9 use canonical shorthand (bare string); others reuse emit_literal.
  def emit_scalar_element(value, type)
    case type
    when 'Z6', 'Z9' then value.to_s
    else emit_literal('literal' => value, 'type' => type)
    end
  end

  def emit_call(node, function_zid:, api_info:)
    zid = node['call']
    args = node['args'] || {}
    result = { 'Z1K1' => 'Z7', 'Z7K1' => zid }
    args.each do |arg_key, arg_node|
      result[arg_key] = emit(arg_node, function_zid: function_zid, api_info: api_info)
    end
    result
  end

  def emit_ref(node, function_zid:, api_info:)
    ref_name = node['ref']
    args = api_info.dig(function_zid, :args) || {}
    arg_key = args.find { |_k, v| v.to_s.downcase == ref_name.to_s.downcase }&.first
    unless arg_key
      raise "wf_zobject_emitter: no argument '#{ref_name}' on #{function_zid} " \
            "(available: #{args.values.inspect})"
    end

    { 'Z1K1' => 'Z18', 'Z18K1' => arg_key }
  end

  def emit_literal(node)
    value = node['literal']
    type = node['type']
    raise "emit_literal: node has no type: #{node.inspect}" unless type

    case type
    when 'Z6'
      { 'Z1K1' => 'Z6', 'Z6K1' => value.to_s }
    when 'Z9'
      # Canonical form stores Z9 references as bare strings (this is what
      # we observe in the ?action=raw body).
      value.to_s
    when 'Z6091', 'Z6092', 'Z6095', 'Z6096', 'Z40'
      # Wikidata item / property / lexeme / lexeme-sense references and
      # Boolean all share the {Z1K1: T, TK1: value} shape (Z40K1 is the
      # Z41 / Z42 reference).
      { 'Z1K1' => type, "#{type}K1" => value.to_s }
    when 'Z13518'
      { 'Z1K1' => 'Z13518', 'Z13518K1' => value.to_s }
    when 'Z16683'
      emit_integer_literal(value)
    when 'Z20838'
      emit_float_literal(value)
    else
      raise "emit_literal: unsupported literal type #{type.inspect}"
    end
  end

  # Build a fresh Z2 persistent-object wrapper around `content`. Used
  # by API create paths. Z2K1 uses the Z0 placeholder; the server
  # assigns the real ZID on save.
  def new_persistent(content, label: nil)
    z2 = {
      'Z1K1' => 'Z2',
      'Z2K1' => { 'Z1K1' => 'Z6', 'Z6K1' => 'Z0' },
      'Z2K2' => content,
      'Z2K3' => { 'Z1K1' => 'Z12', 'Z12K1' => ['Z11'] },
      'Z2K4' => { 'Z1K1' => 'Z32', 'Z32K1' => ['Z31'] },
      'Z2K5' => { 'Z1K1' => 'Z12', 'Z12K1' => ['Z11'] }
    }
    set_en_label!(z2['Z2K3'], label) if label
    z2
  end

  # Update or append the English monolingual entry in a Z12 multilingual
  # string. Mutates `z12` in place; also returns it. The list-head type
  # marker at index 0 ("Z11") is preserved.
  def set_en_label!(z12, label)
    z12['Z1K1'] ||= 'Z12'
    entries = z12['Z12K1'] ||= ['Z11']
    en_entry = entries[1..].find { |e| e.is_a?(Hash) && e['Z11K1'] == 'Z1002' }
    if en_entry
      en_entry['Z11K2'] = label
    else
      entries << { 'Z1K1' => 'Z11', 'Z11K1' => 'Z1002', 'Z11K2' => label }
    end
    z12
  end

  # A number as a Float64: its sign, exponent and fraction, taken from the
  # 64 bits themselves. The wiki shows it as the number.
  def emit_float_literal(value)
    n = Float(value.to_s, exception: false)
    raise "emit_float_literal: #{value.inspect} is not a finite number" unless n&.finite?

    bits = [n].pack('G').unpack1('Q>')
    exponent = ((bits >> 52) & 0x7FF) - 1023
    negative = bits >> 63 == 1
    kind = if n.zero?
             negative ? 'Z20831' : 'Z20829'
           else
             'Z20837'
           end
    {
      'Z1K1' => 'Z20838',
      'Z20838K1' => { 'Z1K1' => 'Z16659', 'Z16659K1' => negative ? SIGN_NEG : SIGN_POS },
      'Z20838K2' => emit_integer_literal(exponent),
      'Z20838K3' => { 'Z1K1' => 'Z13518', 'Z13518K1' => (bits & ((1 << 52) - 1)).to_s },
      'Z20838K4' => { 'Z1K1' => 'Z20825', 'Z20825K1' => kind }
    }
  end

  def emit_integer_literal(value)
    s = value.to_s.strip
    unless s.match?(/\A[+-]?\d+\z/)
      raise "emit_integer_literal: #{value.inspect} is not a valid integer"
    end

    n = s.to_i
    sign = if n.positive?
             SIGN_POS
           elsif n.negative?
             SIGN_NEG
           else
             SIGN_ZERO
           end

    {
      'Z1K1' => 'Z16683',
      'Z16683K1' => { 'Z1K1' => 'Z16659', 'Z16659K1' => sign },
      'Z16683K2' => { 'Z1K1' => 'Z13518', 'Z13518K1' => n.abs.to_s }
    }
  end
end
