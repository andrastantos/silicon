////////////////////////////////////////////////////////////////////////////////
// top
////////////////////////////////////////////////////////////////////////////////
module top (
	input logic clk_a,
	input logic rst_a,
	input logic clk_b,
	input logic rst_b,
	input logic up,
	input logic down,
	output logic [3:0] count_a,
	output logic [3:0] count_b
);

	logic [3:0] counter_next_input_count;

	CdcCounter counter (
		.increment(up),
		.decrement(down),
		.input_count(count_a),
		.next_input_count(counter_next_input_count),
		.output_count(count_b),
		.input_clock_port(clk_a),
		.input_reset_port(rst_a),
		.output_clock_port(clk_b),
		.output_reset_port(rst_b)
	);

endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcCounter
////////////////////////////////////////////////////////////////////////////////
module CdcCounter (
	input logic increment,
	input logic decrement,
	output logic [3:0] input_count,
	output logic [3:0] next_input_count,
	output logic [3:0] output_count,
	input logic input_clock_port,
	input logic input_reset_port,
	input logic output_clock_port,
	input logic output_reset_port
);

	logic signed [4:0] u_output_port;
	logic [4:0] u2_output_port;
	logic [3:0] changed_count;
	logic [3:0] next_count;
	logic [3:0] count;
	logic [3:0] input_gray;
	logic [3:0] output_gray;

	assign changed_count = increment ? u2_output_port[3:0] : u_output_port[3:0];
	assign next_count = (increment ^ decrement) ? changed_count : count;
	always_ff @(posedge input_clock_port) count <= input_reset_port ? 4'h0 : next_count;
	always_ff @(posedge input_clock_port) input_gray <= input_reset_port ? 4'h0 : next_count ^ {next_count >> 1'h1};
	assign output_count = {output_gray[3], output_gray[3] ^ output_gray[2], output_gray[3] ^ output_gray[2] ^ output_gray[1], output_gray[3] ^ output_gray[2] ^ output_gray[1] ^ output_gray[0]};

	CdcReg sync (
		.input_port(input_gray),
		.output_port(output_gray),
		.clock_port(output_clock_port),
		.reset_port(output_reset_port)
	);

	assign u_output_port = $signed({1'b0, count}) - $signed({1'b0, 1'h1}) + 5'sb0;
	assign u2_output_port = count + 1'h1 + 5'b0;
	assign next_input_count = next_count;
	assign input_count = count;
endmodule


////////////////////////////////////////////////////////////////////////////////
// CdcReg
////////////////////////////////////////////////////////////////////////////////
module CdcReg (
	input logic [3:0] input_port,
	output logic [3:0] output_port,
	input logic clock_port,
	input logic reset_port
);

	logic [3:0] stage_1;
	logic [3:0] stage_2;
	logic [3:0] stage_3;

	always_ff @(posedge clock_port) stage_1 <= reset_port ? 4'h0 : input_port;
	always_ff @(posedge clock_port) stage_2 <= reset_port ? 4'h0 : stage_1;
	always_ff @(posedge clock_port) stage_3 <= reset_port ? 4'h0 : stage_2;

	assign output_port = stage_3;
endmodule


