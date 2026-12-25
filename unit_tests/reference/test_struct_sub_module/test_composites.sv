////////////////////////////////////////////////////////////////////////////////
// Top
////////////////////////////////////////////////////////////////////////////////
module Top (
	input logic [7:0] in1_r,
	input logic [7:0] in1_g,
	input logic [7:0] in1_b,

	output logic [7:0] outp_r,
	output logic [7:0] outp_g,
	output logic [7:0] outp_b
);

	logic [7:0] u1_output_port;
	logic [7:0] u2_output_port;
	logic [7:0] u3_output_port;

	Sub u (
		.in1_r(in1_r),
		.in1_g(in1_g),
		.in1_b(in1_b),

		.in2_r(u1_output_port),
		.in2_g(u2_output_port),
		.in2_b(u3_output_port),

		.outp_r(outp_r),
		.outp_g(outp_g),
		.outp_b(outp_b)
	);

	assign u1_output_port = in1_r;
	assign u2_output_port = in1_g;
	assign u3_output_port = in1_b;
endmodule


////////////////////////////////////////////////////////////////////////////////
// Sub
////////////////////////////////////////////////////////////////////////////////
module Sub (
	input logic [7:0] in1_r,
	input logic [7:0] in1_g,
	input logic [7:0] in1_b,

	input logic [7:0] in2_r,
	input logic [7:0] in2_g,
	input logic [7:0] in2_b,

	output logic [7:0] outp_r,
	output logic [7:0] outp_g,
	output logic [7:0] outp_b
);

	assign outp_r = 1'h1 ? in2_r : in1_r;
	assign outp_g = 1'h1 ? in2_g : in1_g;
	assign outp_b = 1'h1 ? in2_b : in1_b;

endmodule


