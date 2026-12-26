////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic [2:0] in1,
	output logic out_port_element_0_valid,
	output logic [2:0] out_port_element_0_value,
	output logic out_port_element_1_valid,
	output logic [2:0] out_port_element_1_value
);

	inner u (
		.in1(in1),
		.out_port_element_0_valid(out_port_element_0_valid),
		.out_port_element_0_value(out_port_element_0_value),
		.out_port_element_1_valid(out_port_element_1_valid),
		.out_port_element_1_value(out_port_element_1_value)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// inner
////////////////////////////////////////////////////////////////////////////////
module inner (
	input logic [2:0] in1,
	output logic out_port_element_0_valid,
	output logic [2:0] out_port_element_0_value,
	output logic out_port_element_1_valid,
	output logic [2:0] out_port_element_1_value
);

	assign out_port_element_0_valid = in1[0];
	assign out_port_element_0_value = in1 ^ 1'h0;
	assign out_port_element_1_valid = in1[1];
	assign out_port_element_1_value = in1 ^ 1'h1;

endmodule


