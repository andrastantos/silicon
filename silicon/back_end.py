from typing import List, Dict, Any, IO, Tuple, Optional, Sequence, Set, Union
from .module import Module
from collections import OrderedDict
from textwrap import indent
from pathlib import Path
from abc import abstractmethod
import re
from .exceptions import SyntaxErrorException
from .memory_style import MemoryStyle
from .sil_enum import is_enum
from .utils import get_numbered_name

class NetState(object):
    """
    What's known about a net in one of the modules, while the code of that module is generated
    """
    def __init__(self):
        self.rhs_expression: Optional[Tuple[str, int, int, bool]] = None # The expression that drives the net, its precedence, width and signedness
        self.assigned_name: Optional[str] = None # The name that the driver is assigned to
        self.forced_name: Optional[str] = None # A name that gets a declaration, even if the net could be part of an expression
        self.used_names: Set[str] = set()

class BackEnd(object):
    def __init__(self):
        self.language = ""

    def start_generation(self, netlist: 'Netlist', name_prefix: Optional[str] = None, top_level_prefix: Optional[str] = None) -> None:
        """
        Called before the code of a netlist is generated. Everything that's only known during generation is here, not in the netlist.

        It stays here until the next generation starts.
        """
        self._module_names = self._create_module_names(netlist, name_prefix, top_level_prefix)
        self._enum_names = self._create_enum_names(netlist)
        self._net_states: Dict[Tuple['XNet', Module], NetState] = {}
        self.modules_to_generate: Set[Module] = set() # Instances that are not inlined
        self.generated_modules: Set[Module] = set() # Instances that already have a module: their own or that of an equivalent one
        self.modules_with_net_attributes: Set[Module] = set() # Instances whose code has the attributes of all their nets
        self.modules_with_port_attributes: Set[Module] = set() # The same, but only for the ports

    def _create_enum_names(self, netlist: 'Netlist') -> Dict['NetType', str]:
        """
        Returns the names of the enums in the generated code. Different Python enums can have the same name, if they are local to a class
        or a function, but the generated definitions are global. That's also why neither the enums nor their values can have the same name
        as anything else.
        """
        used_names = self._get_names_without_enums(netlist)
        # A numbered name must not be the same as the original name of another type
        unavailable_names = used_names.union(netlist.net_types)
        ret_val = {}
        for original_name, net_types in netlist.net_types.items():
            for net_type in filter(is_enum, dict.fromkeys(net_types)):
                name = original_name if net_type is net_types[0] and original_name not in used_names else get_numbered_name(original_name, 1, unavailable_names)
                while not used_names.isdisjoint(net_type.get_value_names(name)):
                    unavailable_names.add(name)
                    name = get_numbered_name(original_name, 1, unavailable_names)
                ret_val[net_type] = name
                new_names = {name, *net_type.get_value_names(name)}
                used_names |= new_names
                unavailable_names |= new_names
        return ret_val

    def _get_names_without_enums(self, netlist: 'Netlist') -> Set[str]:
        """
        Returns the names in the generated code that enums and their values can't have: keywords, modules, instances and nets
        """
        ret_val = {*self.get_reserved_names(), *self._module_names.values()}
        ret_val.update(module._impl.get_name() for module in netlist.modules if module is not netlist.top_level)
        for xnet in netlist.xnets:
            for names in xnet.scoped_names.values():
                ret_val.update(names)
        return ret_val

    def get_enum_name(self, net_type: 'NetType') -> str:
        """
        Returns the name of an enum in the generated code
        """
        return self._enum_names[net_type]

    def _create_module_names(self, netlist: 'Netlist', name_prefix: Optional[str], top_level_prefix: Optional[str]) -> Dict[Module, str]:
        """
        Returns the names of the modules in the generated code for all instances. These have the prefixes, and are not keywords:
        elaboration doesn't know the generated language, so it can't take care of that.
        """
        reserved_names = frozenset(self.get_reserved_names())
        used_names = reserved_names.union(netlist.module_to_class_map.values())
        ret_val = {}
        for variants in netlist.module_variants.values():
            for name, instances in variants.items():
                if name in reserved_names:
                    name = get_numbered_name(name, 1, used_names)
                    used_names |= {name}
                for instance in instances:
                    prefix = top_level_prefix if instance is netlist.top_level else name_prefix
                    ret_val[instance] = name if prefix is None else f"{prefix}_{name}"
        return ret_val

    def get_module_name(self, instance: Module) -> str:
        """
        Returns the name of the module in the generated code that the instance uses
        """
        return self._module_names[instance]

    def get_net_state(self, xnet: 'XNet', scope: Module) -> NetState:
        """
        Returns what's known about the net in the module 'scope'. It can be changed.
        """
        key = (xnet, scope)
        state = self._net_states.get(key)
        if state is None:
            state = self._net_states[key] = NetState()
        return state

    def generate_order(self, netlist: 'Netlist', file_names: Optional[Union[str, Dict[type, str]]] = None) -> Dict[Any, Tuple[Sequence['Module'], Sequence['NetType']]]:
        """
        Returns a list of modules and types per output file name. Modules are going to be generated into their corresponding files in order
        """
        raise NotImplementedError()
    def generate_module(self, module: 'Module') -> str:
        """
        Creates default module body for given module. Only called if module doesn't offer up a specialized implementation.
        """
        raise NotImplementedError()

    @abstractmethod
    def indent(self, lines: str) -> str:
        pass

    @abstractmethod
    def indent_block(self, level: int = 1):
        pass

    def merge_attribute_values(self, name: str, first: Union[str, int], second: Union[str, int]) -> Optional[Union[str, int]]:
        """
        Returns the value for an attribute that's set more than once on the same net, or None if the two values contradict each other
        """
        return first if first == second else None

    # The methods below are called for the marks on a net or a module (see 'JunctionBase.mark' and 'Module.mark'). They return the
    # attributes that it needs.
    # There's nothing to do by default. The back-ends for the different synthesis tools override the ones they have attributes for.

    def mark_synchronizer(self, net: 'Junction') -> Dict[str, Union[str, int]]:
        """
        The net is a stage of a synchronizer. It must stay a register: it can't become part of a shift register in a memory or a LUT.
        """
        return {}

    def mark_memory_style(self, memory: 'Memory', style: MemoryStyle) -> Dict[str, Union[str, int]]:
        """
        The memory should be of the given kind. The attributes go on the declaration of the array.
        """
        return {}

class File(object):
    """
    A trivial file object with delayed open capability
    """
    def __init__(self, filename: str, mode: str):
        self.filename = filename
        self.mode = mode
        self.stream = None
    def __enter__(self) -> IO:
        if "w" in self.mode or "a" in self.mode:
            # Create path to the filename
            Path(self.filename).parent.mkdir(parents=True, exist_ok=True)
        self.stream = open(self.filename, self.mode)
        return self.stream
    def __exit__(self, exception_type, exception_value, traceback):
        stream = self.stream
        self.stream = None
        return stream.__exit__(exception_type, exception_value, traceback)

class StrStream(object):
    """
    A trivial 'file' object that dumps into a string instead of a file
    """
    def __init__(self):
        from io import StringIO
        self.stream = StringIO()
    def __call__(self, filename: str, mode: str):
        return self
    def __enter__(self) -> IO:
        return self.stream
    def __exit__(self, exception_type, exception_value, traceback):
        pass
    def __str__(self) -> str:
        return self.stream.getvalue()

class SystemVerilog(BackEnd):
    def __init__(self, stream_class = File):
        self.language = "SystemVerilog"
        self.stream_class = stream_class
        self.support_enum = False
        self.support_always_comb = False
        self.support_always_ff = True
        self.support_unique_case = True
        self.support_cast = True
        self.support_asserts = True
        self.yosys_fix = False
        self.indent_level = 0

    def _get_names_without_enums(self, netlist: 'Netlist') -> Set[str]:
        # Without 'support_enum', the values are macros: these have nothing to do with other names
        return super()._get_names_without_enums(netlist) if self.support_enum else set()

    def _generate_file_name_for_module(self, module: 'Module', file_names: Optional[Union[Union[str, Path], Dict[type, Union[str, Path]]]] = None, out_dir: Optional[Union[str, Path]] = None) -> str:
        if file_names is not None:
            if isinstance(file_names, str) or isinstance(file_names, Path):
                return str(file_names)
            if type(module) in file_names:
                return str(file_names[type(module)])
        import os
        class_filename = module._impl.get_class_filename()
        class_filename = os.path.splitext(class_filename)[0] + ".sv" if class_filename is not None else "anonymous.sv"
        if out_dir is None:
            return class_filename
        # The path of the source file has nothing to do with 'out_dir'. It can even be an absolute one, which would replace it
        return str(Path(out_dir) / Path(class_filename).name)

    def get_unconnected_value(self) -> str:
        return f"'X"

    def generate_order(self, netlist: 'Netlist', file_names: Optional[Union[Union[str, Path], Dict[type, Union[str, Path]]]] = None, out_dir: Optional[Union[str, Path]] = None) -> Dict[Any, Tuple[Sequence['Module'], Sequence['NetType']]]:
        """
        Returns a list of modules and types per output file name. Modules are going to be generated into their corresponding files in order

        A stream can be any object, that support the following construct:

        with stream as strm:
            strm.write("xxxx")
            strm.flush()

        That is more or less any IO stream, except that __enter__ should be the one acquiring the resource, not 'open'
        """

        # For now, we simply dump everything into the top-level file
        top_file_name = self._generate_file_name_for_module(netlist.top_level, file_names, out_dir)
        top_file = self.stream_class(top_file_name, "w")
        ret_val = OrderedDict()
        ret_val[top_file] = ([], [])
        for variant in netlist.module_variants.values():
            for variant_instances in variant.values():
                variant_instance = variant_instances[0]
                ret_val[top_file][0].append(variant_instance)
        for net_types in netlist.net_types.values():
            # Enums with the same name can be different ones (see get_enum_name)
            ret_val[top_file][1].extend(net_type for net_type in dict.fromkeys(net_types) if net_type is net_types[0] or is_enum(net_type))
        return ret_val

    UNARY = True
    BINARY = False

    def generate_attributes(self, attributes: Dict[str, Union[str, int]]) -> str:
        """
        Returns the text that goes in front of a declaration to give it the attributes
        """
        def generate_attribute(name: str, value: Union[str, int]) -> str:
            if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_$]*", name) is None or name in self.get_reserved_names():
                raise SyntaxErrorException(f"'{name}' is not a valid attribute name in {self.language}")
            if value is True:
                return name
            if isinstance(value, str):
                return f"{name} = {self.generate_string(value)}"
            return f"{name} = {int(value)}"

        if len(attributes) == 0:
            return ""
        return f"(* {', '.join(generate_attribute(name, value) for name, value in attributes.items())} *) "

    def generate_string(self, value: str) -> str:
        for char, escaped in (("\\", "\\\\"), ('"', '\\"'), ("\n", "\\n")):
            value = value.replace(char, escaped)
        return f'"{value}"'

    def _hide_from_synthesis(self, code: str) -> str:
        """
        Many synthesis tools define SYNTHESIS. Quartus doesn't, but it has a macro of its own. Gowin has neither, but it ignores assertions.
        """
        return f"`ifndef SYNTHESIS\n`ifndef ALTERA_RESERVED_QIS\n{code}`endif\n`endif\n"

    def generate_clocked_assert(self, edge: 'EdgeType', clk: str, rst: Optional[str], condition: str, message: str) -> str:
        """
        Returns the code that checks 'condition' at every 'edge' of 'clk', but not during reset, or if it's unknown if we're in reset.

        This isn't an 'assert property', because neither Icarus nor Yosys supports that. Synthesis tools shouldn't see any of it. Yosys
        understands the assert if it's used for formal verification, but not the 'else'.
        """
        from .port import EdgeType
        edge_name = {EdgeType.Positive: "posedge", EdgeType.Negative: "negedge"}[edge]
        reset_test = "" if rst is None else f"if ({rst} === 1'b0) "
        message = self.generate_string(message.replace("%", "%%")) # It's a format string
        return self._hide_from_synthesis(
            f"always @({edge_name} {clk}) {reset_test}assert ({condition})\n"
            f"`ifndef FORMAL\n"
            f"\telse $fatal(1, {message})\n"
            f"`endif\n"
            f";\n"
        )

    def generate_combinational_assert(self, name: str, rst: Optional[str], condition: str, message: str) -> str:
        """
        Returns the code that checks 'condition' whenever it changes, but not during reset, or if it's unknown if we're in reset.

        If several nets change at the same time, the condition can be wrong for a moment. A simple 'assert' would already fail then. The
        assignment to 'failed' only happens when everything else is done, and only its last value counts. Deferred assertions were made for
        this, but Icarus doesn't support them.
        """
        reset_test = "" if rst is None else f"if ({rst} === 1'b0) "
        # Without a reset, everything is unknown in the beginning: that's only a failure if it was known before. 'failed' stays X until then
        failed = f"!({condition})" if rst is None else f"{rst} === 1'b0 && ({condition}) !== 1'b1"
        # The condition mustn't see our net instead of one with the same name in the module
        net_name = "failed"
        while re.search(rf"\b{net_name}\b", failed) is not None:
            net_name += "_"
        message = self.generate_string(message.replace("%", "%%")) # It's a format string
        return self._hide_from_synthesis(
            f"`ifdef FORMAL\n"
            f"always @(*) {reset_test}assert ({condition});\n"
            f"`else\n"
            f"generate if (1) begin : {name}\n" # Quartus doesn't accept it without the 'generate'
            f"\tlogic {net_name};\n"
            f"\t/* verilator lint_off COMBDLY */\n" # It's an error otherwise: this is an unusual place for a '<='
            f"\talways_comb {net_name} <= {failed};\n"
            f"\t/* verilator lint_on COMBDLY */\n"
            f"\talways @({net_name}) assert (!{net_name}) else $fatal(1, {message});\n"
            f"end endgenerate\n"
            f"`endif\n"
        )

    def signed_cast(self, expression: str) -> str:
        return f"$signed({expression})"
    def unsigned_cast(self, expression: str) -> str:
        return f"$unsigned({expression})"

    def get_member_delimiter(self) -> str:
        return "_"

    def get_operator_precedence(self, operator: str, is_unary: bool = None) -> int:
        """
        SystemVerilog operators and their precedence:

        (from IEEE Std 1800-2012 (SystemVerilog Spec 2012), table 11-2)
        """
        operators = (
            # operator                                                                Assoc.  Precedence (highest first, lowest last)
            #########################################################################################################################
            (("()", "[]", "::", "."),                                                 None,   1),
            (("+", "-", "!", "~", "&", "~&", "|", "~|", "^", "~^", "^~", "++", "--"), True,   2),
            (("**",),                                                                 None,   3),
            (("*", "/", "%"),                                                         False,  4),
            (("+", "-"),                                                              False,  5),
            (("<<", ">>", "<<<", ">>>"),                                              None,   6),
            (("<", "<=", ">", ">=", "inside", "dist"),                                None,   7),
            (("==", "!=", "===", "!==", "==?", "!=?"),                                None,   8 if not self.yosys_fix else 15),
            (("&",),                                                                  False,  9),
            (("^", "~^", "^~"),                                                       False, 10),
            (("|",),                                                                  False, 11),
            (("&&",),                                                                 None,  12),
            (("||",),                                                                 None,  13),
            (("?:",),                                                                 None,  14),
            (("->", "<->"),                                                           None,  16),
            (("=", "+=", "-=", "*=", "/=", "%=", "&=", "^=", "|=",
              "<<=", ">>=", "<<<=", ">>>=", ":=", ":/", "<="),                        None,  17),
            (("{}", "{{}}"),                                                          None,  18)
        )
        for ops, unary, precedence in operators:
            if operator in ops and (unary is None or unary == is_unary):
                return precedence
        assert False, f"Unknown operator: {operator}"

    def cast_precedence(self) -> int:
        """
        The precedence of a size or type cast (8'(x), type_t'(x)), for wrap_expression.

        A cast is a primary in the grammar, but Quartus (25.1 Lite) rejects one right after a unary operator ('~ 8'(x)'), while it
        accepts '~ (8'(x))'. With the precedence of the unary operators, those put the cast in parentheses, and nothing else does:
        every binary operator binds more loosely.
        """
        return self.get_operator_precedence("~", self.UNARY)

    def wrap_expression(self, expression: str, expression_precedence: int, outer_op_precedence: Optional[int]) -> Tuple[str, int]:
        """
        Wraps the expression in parenthesis if needed, based on precedence
        """
        if outer_op_precedence is not None and expression_precedence > outer_op_precedence:
            expression = "(" + expression + ")"
            expression_precedence = self.get_operator_precedence("()")
        return expression, expression_precedence

    def indent(self, lines: str) -> str:
        return indent(lines, "\t" * self.indent_level)

    def indent_block(self, level: int = 1):
        class IndentBlock(object):
            def __init__(self, parent, level):
                self.parent = parent
                self.level = int(level)

            def __enter__(self):
                self.parent.indent_level += self.level
            def __exit__(self, exception_type, exception_value, traceback):
                assert self.parent.indent_level >= self.level
                self.parent.indent_level -= self.level

        return IndentBlock(self, level)

    @staticmethod
    def get_reserved_names() -> Sequence[str]:
        # All the keywords of IEEE Std 1800-2017, Annex B
        return (
            "accept_on",
            "alias",
            "always",
            "always_comb",
            "always_ff",
            "always_latch",
            "and",
            "assert",
            "assign",
            "assume",
            "automatic",
            "before",
            "begin",
            "bind",
            "bins",
            "binsof",
            "bit",
            "break",
            "buf",
            "bufif0",
            "bufif1",
            "byte",
            "case",
            "casex",
            "casez",
            "cell",
            "chandle",
            "checker",
            "class",
            "clocking",
            "cmos",
            "config",
            "const",
            "constraint",
            "context",
            "continue",
            "cover",
            "covergroup",
            "coverpoint",
            "cross",
            "deassign",
            "default",
            "defparam",
            "design",
            "disable",
            "dist",
            "do",
            "edge",
            "else",
            "end",
            "endcase",
            "endchecker",
            "endclass",
            "endclocking",
            "endconfig",
            "endfunction",
            "endgenerate",
            "endgroup",
            "endinterface",
            "endmodule",
            "endpackage",
            "endprimitive",
            "endprogram",
            "endproperty",
            "endspecify",
            "endsequence",
            "endtable",
            "endtask",
            "enum",
            "event",
            "eventually",
            "expect",
            "export",
            "extends",
            "extern",
            "final",
            "first_match",
            "for",
            "force",
            "foreach",
            "forever",
            "fork",
            "forkjoin",
            "function",
            "generate",
            "genvar",
            "global",
            "highz0",
            "highz1",
            "if",
            "iff",
            "ifnone",
            "ignore_bins",
            "illegal_bins",
            "implements",
            "implies",
            "import",
            "incdir",
            "include",
            "initial",
            "inout",
            "input",
            "inside",
            "instance",
            "int",
            "integer",
            "interconnect",
            "interface",
            "intersect",
            "join",
            "join_any",
            "join_none",
            "large",
            "let",
            "liblist",
            "library",
            "local",
            "localparam",
            "logic",
            "longint",
            "macromodule",
            "matches",
            "medium",
            "modport",
            "module",
            "nand",
            "negedge",
            "nettype",
            "new",
            "nexttime",
            "nmos",
            "nor",
            "noshowcancelled",
            "not",
            "notif0",
            "notif1",
            "null",
            "or",
            "output",
            "package",
            "packed",
            "parameter",
            "pmos",
            "posedge",
            "primitive",
            "priority",
            "program",
            "property",
            "protected",
            "pull0",
            "pull1",
            "pulldown",
            "pullup",
            "pulsestyle_ondetect",
            "pulsestyle_onevent",
            "pure",
            "rand",
            "randc",
            "randcase",
            "randsequence",
            "rcmos",
            "real",
            "realtime",
            "ref",
            "reg",
            "reject_on",
            "release",
            "repeat",
            "restrict",
            "return",
            "rnmos",
            "rpmos",
            "rtran",
            "rtranif0",
            "rtranif1",
            "s_always",
            "s_eventually",
            "s_nexttime",
            "s_until",
            "s_until_with",
            "scalared",
            "sequence",
            "shortint",
            "shortreal",
            "showcancelled",
            "signed",
            "small",
            "soft",
            "solve",
            "specify",
            "specparam",
            "static",
            "string",
            "strong",
            "strong0",
            "strong1",
            "struct",
            "super",
            "supply0",
            "supply1",
            "sync_accept_on",
            "sync_reject_on",
            "table",
            "tagged",
            "task",
            "this",
            "throughout",
            "time",
            "timeprecision",
            "timeunit",
            "tran",
            "tranif0",
            "tranif1",
            "tri",
            "tri0",
            "tri1",
            "triand",
            "trior",
            "trireg",
            "type",
            "typedef",
            "union",
            "unique",
            "unique0",
            "unsigned",
            "until",
            "until_with",
            "untyped",
            "use",
            "uwire",
            "var",
            "vectored",
            "virtual",
            "void",
            "wait",
            "wait_order",
            "wand",
            "weak",
            "weak0",
            "weak1",
            "while",
            "wildcard",
            "wire",
            "with",
            "within",
            "wor",
            "xnor",
            "xor",
        )

class YosysSystemVerilog(SystemVerilog):
    """
    SystemVerilog with the attributes for Yosys
    """
    def mark_synchronizer(self, net: 'Junction') -> Dict[str, Union[str, int]]:
        return {"keep": True}

    def mark_memory_style(self, memory: 'Memory', style: MemoryStyle) -> Dict[str, Union[str, int]]:
        if style == MemoryStyle.auto:
            return {}
        if not memory.is_rom():
            return {"ram_style": style.name}
        # LUTs are logic for Yosys: it refuses distributed ROMs
        return {"rom_style": "block" if style == MemoryStyle.block else "logic"}

class VivadoSystemVerilog(SystemVerilog):
    """
    SystemVerilog with the attributes for AMD (Xilinx) Vivado
    """
    def mark_synchronizer(self, net: 'Junction') -> Dict[str, Union[str, int]]:
        # This also places the stages close to each other
        return {"ASYNC_REG": "TRUE"}

    def mark_memory_style(self, memory: 'Memory', style: MemoryStyle) -> Dict[str, Union[str, int]]:
        if style == MemoryStyle.auto:
            return {}
        if not memory.is_rom():
            return {"ram_style": style.name}
        if style == MemoryStyle.registers:
            return {} # There's no such ROM
        return {"rom_style": style.name}

class GowinSystemVerilog(SystemVerilog):
    """
    SystemVerilog with the attributes for GowinSynthesis
    """
    def __init__(self, stream_class = File):
        super().__init__(stream_class)
        # Gowin would ignore them, with a warning for each
        self.support_asserts = False

    def mark_synchronizer(self, net: 'Junction') -> Dict[str, Union[str, int]]:
        return {"syn_preserve": 1}

    def mark_memory_style(self, memory: 'Memory', style: MemoryStyle) -> Dict[str, Union[str, int]]:
        if style == MemoryStyle.auto:
            return {}
        if memory.is_rom():
            names = {MemoryStyle.block: "block_rom", MemoryStyle.distributed: "distributed_rom", MemoryStyle.registers: "logic"}
            return {"syn_romstyle": names[style]}
        names = {MemoryStyle.block: "block_ram", MemoryStyle.distributed: "distributed_ram", MemoryStyle.registers: "registers"}
        return {"syn_ramstyle": names[style]}

class QuartusSystemVerilog(SystemVerilog):
    """
    SystemVerilog with the attributes for Intel (Altera) Quartus

    The name of the memory blocks depends on the device family. 'block_ram' is that name, such as "M10K" for Cyclone V.
    """
    def __init__(self, stream_class = File, *, block_ram: Optional[str] = None):
        super().__init__(stream_class)
        self.block_ram = block_ram
        # This code is only for Quartus, which wouldn't see them anyway
        self.support_asserts = False

    def mark_memory_style(self, memory: 'Memory', style: MemoryStyle) -> Dict[str, Union[str, int]]:
        name = "romstyle" if memory.is_rom() else "ramstyle"
        if style == MemoryStyle.block:
            if self.block_ram is None:
                print(f"WARNING: {memory} should be a block RAM, but QuartusSystemVerilog needs its 'block_ram' argument for that")
                return {}
            if memory.is_rom() and not memory.has_registered_outputs():
                print(f"WARNING: {memory} should be a block ROM, but Quartus uses logic if the outputs are not registered")
            return {name: self.block_ram}
        if style == MemoryStyle.distributed:
            if not memory.is_rom() and not memory.has_registered_outputs():
                print(f"WARNING: {memory} should be a distributed RAM, but Quartus uses registers if the outputs are not registered")
            return {name: "MLAB"}
        if style == MemoryStyle.registers:
            return {name: "logic"}
        return {}

    def mark_synchronizer(self, net: 'Junction') -> Dict[str, Union[str, int]]:
        # The same settings as in Altera's own altera_std_synchronizer
        return {"altera_attribute":
            "-name ADV_NETLIST_OPT_ALLOWED NEVER_ALLOW; "
            "-name SYNCHRONIZER_IDENTIFICATION FORCED_IF_ASYNCHRONOUS; "
            "-name DONT_MERGE_REGISTER ON; "
            "-name PRESERVE_REGISTER ON"
        }

    def merge_attribute_values(self, name: str, first: Union[str, int], second: Union[str, int]) -> Optional[Union[str, int]]:
        """
        'altera_attribute' can contain any number of settings. Only different values for the same setting are a contradiction.
        """
        if name != "altera_attribute" or not isinstance(first, str) or not isinstance(second, str):
            return super().merge_attribute_values(name, first, second)
        assignments = []
        values = {}
        for assignment in re.findall(r'(?:[^;"]|"[^"]*")+', f"{first};{second}"): # Quoted strings can contain a ';'
            assignment = " ".join(assignment.split())
            if assignment == "" or assignment in assignments:
                continue
            setting, _, value = assignment.removeprefix("-name ").partition(" ")
            # There can be any number of timing constraints
            if setting != "SDC_STATEMENT" and values.setdefault(setting, value) != value:
                return None
            assignments.append(assignment)
        return "; ".join(assignments)

class VHDL(BackEnd):
    @staticmethod
    def get_reserved_names() -> Sequence[str]:
        return (
            "abs",
            "access",
            "after",
            "alias",
            "all",
            "and",
            "architecture",
            "array",
            "assert",
            "attribute",
            "begin",
            "block",
            "body",
            "buffer",
            "bus",
            "case",
            "component",
            "configuration",
            "constant",
            "disconnect",
            "downto",
            "else",
            "elsif",
            "end",
            "entity",
            "exit",
            "file",
            "for",
            "function",
            "generate",
            "generic",
            "group",
            "guarded",
            "if",
            "impure",
            "in",
            "inertial",
            "inout",
            "is",
            "label",
            "library",
            "linkage",
            "literal",
            "loop",
            "map",
            "mod",
            "nand",
            "new",
            "next",
            "nor",
            "not",
            "null",
            "of",
            "on",
            "open",
            "or",
            "others",
            "out",
            "package",
            "port",
            "postponed",
            "procedure",
            "process",
            "pure",
            "range",
            "record",
            "register",
            "reject",
            "return",
            "rol",
            "ror",
            "select",
            "severity",
            "signal",
            "shared",
            "sla",
            "sli",
            "sra",
            "srl",
            "subtype",
            "then",
            "to",
            "transport",
            "type",
            "unaffected",
            "units",
            "until",
            "use",
            "variable",
            "wait",
            "when",
            "while",
            "with",
            "xnor",
            "xor",
        )

system_verilog = SystemVerilog()

def get_reserved_names() -> Sequence[str]:
    return SystemVerilog.get_reserved_names() + VHDL.get_reserved_names()

def str_to_id(name: Any) -> str:
    """
    Transforms name into something that's a safe identifier in all back-ends.
    """
    name = str(name)
    if name in get_reserved_names():
        return "_"+name
    return name.lower().replace(".", "_")