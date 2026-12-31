from .module import GenericModule, InlineBlock, InlineComposite, InlineExpression, Module
from .port import Input, Output, Junction
from .utils import adapt
from itertools import chain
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
        def create_inline_expression(target: Junction, source: Junction) -> InlineExpression:
            return InlineExpression(target, *source.get_rhs_expression(back_end, target_namespace, target.get_net_type()))

        if self.is_trivial and self.output_port.is_composite():
            connections = chain(
                zip(self.output_port.get_leaf_member_junctions(reversed=False), self.input_port.get_leaf_member_junctions(reversed=False)),
                # Reversed members go in the opposite direction
                zip(self.input_port.get_leaf_member_junctions(reversed=True), self.output_port.get_leaf_member_junctions(reversed=True))
            )
            yield InlineComposite(self.output_port, tuple(create_inline_expression(target, source) for target, source in connections))
        elif self.is_trivial:
            yield create_inline_expression(self.output_port, self.input_port)
        else:
            yield from self.adaptor.get_inline_block(back_end, target_namespace)
    def is_combinational(self) -> bool:
        return True
