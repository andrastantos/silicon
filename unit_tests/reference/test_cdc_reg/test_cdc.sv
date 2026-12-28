////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic clk_a,
	input logic clk_b,
	input logic rst_b,
	input logic bit_in,
	input logic [3:0] gray_in,
	output logic bit_out,
	output logic [3:0] gray_out
);

	logic u_reset_port;
	logic u1_output_port;
	logic [3:0] u2_output_port;

	always_ff @(posedge clk_a) u1_output_port <= bit_in;
	always_ff @(posedge clk_a) u2_output_port <= gray_in;

	CdcReg u (
		.input_port(u1_output_port),
		.output_port(bit_out),
		.clock_port(clk_b)
	);

	CdcReg_2 sync_gray (
		.input_port(u2_output_port),
		.output_port(gray_out),
		.clock_port(clk_b),
		.reset_port(rst_b),
		.reset_value_port(4'h8)
	);

	assign u_reset_port = u_reset_port;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg_2
////////////////////////////////////////////////////////////////////////////////
module CdcReg_2 (
	input logic [3:0] input_port,
	output logic [3:0] output_port,
	input logic clock_port,
	input logic reset_port,
	input logic [3:0] reset_value_port
);

	logic [3:0] stage_1;
	logic [3:0] stage_2;
	logic [3:0] stage_3;

	always @(posedge clock_port) stage_1 <= reset_port ? reset_value_port : input_port;
	initial stage_1 <= reset_value_port;
	always @(posedge clock_port) stage_2 <= reset_port ? reset_value_port : stage_1;
	initial stage_2 <= reset_value_port;
	always @(posedge clock_port) stage_3 <= reset_port ? reset_value_port : stage_2;
	initial stage_3 <= reset_value_port;

	assign output_port = stage_3;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg
////////////////////////////////////////////////////////////////////////////////
module CdcReg (
	input logic input_port,
	output logic output_port,
	input logic clock_port
);

	logic stage_1;
	logic stage_2;

	always_ff @(posedge clock_port) stage_1 <= input_port;
	always_ff @(posedge clock_port) stage_2 <= stage_1;

	assign output_port = stage_2;
endmodule


