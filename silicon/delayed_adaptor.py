from .module import GenericModule, InlineBlock, InlineExpression, Module
from .port import Input, Output
from .utils import adapt
from typing import Generator

class DelayedAdaptor(GenericModule):
    """
    Allows for adaption of types that are unknown at the time of the call for adapt
    """
    input_port = Input()
    output_port = Output()

    def construct(self, output_type: 'NetType', implicit: bool, force: bool):
        self.implicit = implicit
        self.force = force
        self.output_port.set_net_type(output_type)
        self.is_trivial = False
    def body(self):
        adapted = adapt(self.input_port, self.output_port.get_net_type(), self.implicit, self.force, allow_memberwise_adapt=False)
        self.is_trivial = adapted is self.input_port
        self.adaptor = adapted.get_parent_module()
        self.output_port <<= adapted
    def get_inline_block(self, back_end: 'BackEnd', target_namespace: 'Module') -> Generator['InlineBlock', None, None]:
        # Delegate inlining (if possible) to the adapter
        if self.is_trivial:
            yield InlineExpression(
                self.output_port,
                *self.input_port.get_rhs_expression(back_end, target_namespace, self.output_port.get_net_type())
            )
        else:
            yield from self.adaptor.get_inline_block(back_end, target_namespace)
    def is_combinational(self) -> bool:
        return True
