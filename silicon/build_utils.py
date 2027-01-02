from .exceptions import IVerilogException
from .back_end import SystemVerilog, File, BackEnd
from .netlist import Netlist
from .utils import ScopedAttr
from typing import Callable, IO, Optional, Union, Dict, Literal
from pathlib import Path
import os

class Build:
    _file_list = []

    _skip_iverilog = False

    class RegisteredFile(File):
        """
        Register the file in a global list
        """
        def __enter__(self) -> IO:
            Build._file_list.append(self)
            return super().__enter__()

    @staticmethod
    def generate_rtl(
        top_class: Callable,
        file_names: Optional[Union[Union[str, 'Path'], Dict[type, Union[str, 'Path']]]] = None,
        *,
        out_dir: Optional[Union[str, 'Path']] = None,
        back_end: Optional[BackEnd] = None,
        name_prefix: Optional[str] = None,
        top_level_prefix: Optional[str] = None,
    ) -> Netlist:
        Build.clear()
        with Netlist().elaborate() as netlist:
            top = top_class()

        if back_end is None:
            back_end = SystemVerilog(stream_class = Build.RegisteredFile)
        else:
            back_end.stream_class = Build.RegisteredFile

        netlist.generate(back_end, file_names=file_names, out_dir=out_dir, name_prefix=name_prefix, top_level_prefix=top_level_prefix)
        if not Build._skip_iverilog:
            from shutil import which
            iverilog_path = which("iverilog", mode=os.X_OK)
            if iverilog_path is not None:
                from subprocess import run
                from tempfile import TemporaryDirectory
                top = back_end.get_module_name(netlist.top_level)
                # We only need to know if it compiles, so the output goes into a temporary directory. Every call gets its
                # own, with a unique name, so this can run in several processes at once. A null device might not work everywhere
                with TemporaryDirectory() as temp_dir:
                    output = os.path.join(temp_dir, "a.out")
                    cmd = (iverilog_path, "-g2005-sv", "-o", output, f"-s{top}") + tuple(f.filename for f in Build._file_list)
                    result = run(cmd)
                if result.returncode != 0:
                    raise IVerilogException(f"IVerilog failed with error code {result.returncode}")
        return netlist

    @staticmethod
    def simulation(top_class: Callable, vcd_filename: Union[str, Path, None, Literal[False]] = None, *, add_unnamed_scopes: bool = False, compiled: bool = True, max_deltas: Optional[int] = 10000):
        """
        Elaborates and simulates 'top_class'.

        The waveform is saved into 'vcd_filename'. The default is the lower-case name of the class. If it's False, no waveform is saved,
        which makes the simulation faster. See 'Netlist.simulate' for the other parameters.
        """
        if vcd_filename is None:
            vcd_filename = top_class.__name__.lower()
        Build.clear()
        with Netlist().elaborate() as netlist:
            top = top_class()
        netlist.simulate(vcd_filename, add_unnamed_scopes=add_unnamed_scopes, compiled=compiled, max_deltas=max_deltas)

    @staticmethod
    def clear():
        Build._file_list.clear()


# A simple decorator to skip iVerilog on tests that are known to fail on it due to iVerilog limitations
def skip_iverilog(func):
    def wrapper(*args, **kwargs):
        with ScopedAttr(Build, "_skip_iverilog", True):
            return func(*args, **kwargs)

    return wrapper

