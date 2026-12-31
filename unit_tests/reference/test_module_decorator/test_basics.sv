////////////////////////////////////////////////////////////////////////////////
// Top
////////////////////////////////////////////////////////////////////////////////
module Top (
	output logic signed [4:0] out_a,
	output logic signed [4:0] out_b,
	output logic signed [4:0] out_c,
	output logic signed [4:0] out_d,
	output logic signed [4:0] out_e,
	output logic signed [4:0] out_f,
	input logic signed in_a,
	input logic signed in_b
);

	logic signed [1:0] u_output_port;
	logic signed [1:0] u1_output_port;
	logic signed [1:0] u2_output_port;
	logic u3_output_port;
	logic [1:0] u4_output_port;
	logic [1:0] u5_output_port;

	assign out_a = u_output_port;
	assign out_b = u1_output_port;
	assign out_c = u2_output_port;
	assign out_d = $signed({1'b0, u3_output_port});
	assign out_e = $signed({1'b0, u4_output_port});
	assign out_f = $signed({1'b0, u5_output_port});

	function_as_module u (
		.output_port(u_output_port),
		.a(in_a),
		.b(in_b)
	);

	function_as_module u1 (
		.output_port(u1_output_port),
		.a(in_a),
		.b(in_b)
	);

	function_as_module u2 (
		.output_port(u2_output_port),
		.a(in_a),
		.b(in_b)
	);

	function_as_module_2 u3 (
		.output_port(u3_output_port),
		.b(in_b)
	);

	function_as_module_3 u4 (
		.output_port(u4_output_port),
		.a(in_a)
	);

	function_as_module_4 u5 (
		.output_port(u5_output_port)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// function_as_module_4
////////////////////////////////////////////////////////////////////////////////
module function_as_module_4 (
	output logic [1:0] output_port
);

	assign output_port = 2'h3;

endmodule


////////////////////////////////////////////////////////////////////////////////
// function_as_module_3
////////////////////////////////////////////////////////////////////////////////
module function_as_module_3 (
	output logic [1:0] output_port,
	input logic signed a
);

	assign output_port = a + $signed({1'b0, 2'h2});

endmodule


////////////////////////////////////////////////////////////////////////////////
// function_as_module_2
////////////////////////////////////////////////////////////////////////////////
module function_as_module_2 (
	output logic output_port,
	input logic signed b
);

	assign output_port = $signed({1'b0, 1'h1}) + b;

endmodule


////////////////////////////////////////////////////////////////////////////////
// function_as_module
////////////////////////////////////////////////////////////////////////////////
module function_as_module (
	output logic signed [1:0] output_port,
	input logic signed a,
	input logic signed b
);

	assign output_port = a + b;

endmodule


